# -*- coding: utf-8 -*-
"""综合排名分（v1.6）：资料 40 / 榜单 25 / 覆盖 20 / 完整度 15

口径固定（写在代码里，前端只展示不重算）：
- 资料 40：四至 1.0（A/B）、清单估算 0.7（C）、无资料 0.3（D）、待核 0.2（无几何）
- 榜单 25：有榜单名次 n → 25 × (1 − (n−1)/10)；第 1 名 25、第 10 名 2.5，无榜单 0
- 覆盖 20：该校 2km 内已收录住宅数 ÷ 全城最大值 × 20
- 完整度 15：有校点坐标 +5、有出处（url 或 local_path）+5、有 2026 年份 +5

分数写入 school.rank_score / school.rank_reason（JSON），接口读库排序，
排序同分按校名（MySQL utf8mb4_0900_ai_ci 不可靠，Python 里二次排序）。
"""
from __future__ import annotations

import json
import math

from .. import db
from ..config import YEAR
from .blocks import LEVEL_BY_KIND

LEVEL_MAX = 40.0
LIST_MAX = 25.0
COVER_MAX = 20.0
COMPLETE_MAX = 15.0
COVER_RADIUS_M = 2000

LEVEL_FACTOR = {"A": 1.0, "B": 1.0, "C": 0.7, "D": 0.3, None: 0.2}

CITY_LIST_KEY_PREFIX = {"郑州": "zz_"}

FILTER_LEVELS = {
    "all": None,
    "official": {"A", "B"},
    "estimate": {"C"},
    "none": {"D"},
    "pending": {None},
    "A": {"A"}, "B": {"B"}, "C": {"C"}, "D": {"D"},
}

_GEOM_KINDS = ("official_four_side", "official_trace", "official",
               "units_estimate", "circle_estimate")


def _level_of(kind: str | None) -> str | None:
    lv, _ = LEVEL_BY_KIND.get((kind or "").strip(), (None, None))
    return lv or None


def _haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def _round1(x: float) -> float:
    return round(float(x) + 1e-9, 1)


def compute(city_name: str) -> dict:
    """算出该城全部小学的分数构成，不写库。"""
    city = db.one("SELECT id, name FROM city WHERE name=:n", {"n": city_name})
    if not city:
        return {"city_name": city_name, "city_id": None, "items": [], "max_cover": 0}
    city_id = int(city["id"])

    rows = db.query(
        """SELECT s.id, s.name, s.short_name, s.district, s.lng, s.lat,
                  s.geocode_status, c.geom_kind, c.geometry_json
           FROM school s
           LEFT JOIN catchment c ON c.school_id = s.id AND c.year = :y
                AND c.geom_kind IN ('official_four_side','official_trace','official',
                                    'units_estimate','circle_estimate')
           WHERE s.city_id = :c AND s.level = 'primary'
           ORDER BY s.id""",
        {"c": city_id, "y": YEAR})

    rank_order = {"A": 0, "B": 1, "C": 2, "D": 3, None: 9}
    schools: dict[int, dict] = {}
    for r in rows:
        sid = int(r["id"])
        lv = _level_of(r["geom_kind"])
        cur = schools.get(sid)
        if cur is None:
            schools[sid] = {
                "id": sid, "name": r["name"], "short_name": r["short_name"] or r["name"],
                "district": r["district"] or "", "level": lv,
                "lng": float(r["lng"]) if r["lng"] is not None else None,
                "lat": float(r["lat"]) if r["lat"] is not None else None,
                "geom_kind": (r["geom_kind"] or "").strip() or None,
            }
        elif rank_order[lv] < rank_order[cur["level"]]:
            cur["level"] = lv
            cur["geom_kind"] = (r["geom_kind"] or "").strip() or None

    # 出处 / 2026 年份
    src_rows = db.query(
        """SELECT c.school_id, c.year, c.source_year,
                  src.url, src.local_path, src.title
           FROM catchment c JOIN source src ON src.id = c.source_id
           WHERE c.school_id IN (SELECT id FROM school WHERE city_id=:c AND level='primary')
           ORDER BY c.year DESC""",
        {"c": city_id})
    srcs: dict[int, dict] = {}
    for r in src_rows:
        sid = int(r["school_id"])
        if sid in srcs:
            continue
        srcs[sid] = {
            "has_source": bool((r["url"] or "").strip() or (r["local_path"] or "").strip()),
            "has_year": int(r["year"] or 0) == YEAR,
            "title": r["title"] or "",
            "year": int(r["year"] or 0),
        }

    # 榜单名次（小学族，按 list_key 前缀认领城市）
    ranks: dict[int, int] = {}
    prefix = CITY_LIST_KEY_PREFIX.get(city_name)
    if prefix:
        for r in db.query(
                """SELECT school_id, MIN(rank_no) AS n FROM ranking
                   WHERE level='primary' AND school_id IS NOT NULL AND list_key LIKE :p
                   GROUP BY school_id""", {"p": f"{prefix}%"}):
            ranks[int(r["school_id"])] = int(r["n"])

    # 住宅坐标（覆盖分）
    res = db.query(
        "SELECT lng, lat FROM residence WHERE city_id=:c AND lng IS NOT NULL AND lat IS NOT NULL",
        {"c": city_id})
    res_pts = [(float(r["lng"]), float(r["lat"])) for r in res]

    items: list[dict] = []
    for sid, s in schools.items():
        cover_n = 0
        if s["lng"] is not None and s["lat"] is not None:
            for lng, lat in res_pts:
                if _haversine_m(s["lng"], s["lat"], lng, lat) <= COVER_RADIUS_M:
                    cover_n += 1
        s["cover_n"] = cover_n
        items.append(s)

    max_cover = max([s["cover_n"] for s in items] or [0])
    out: list[dict] = []
    for s in items:
        lv = s["level"]
        level_score = LEVEL_MAX * LEVEL_FACTOR.get(lv, 0.2)
        n = ranks.get(s["id"])
        list_score = LIST_MAX * (1 - (n - 1) / 10.0) if n else 0.0
        cover_score = (s["cover_n"] / max_cover * COVER_MAX) if max_cover else 0.0
        meta = srcs.get(s["id"], {})
        comp = 0.0
        comp_bits = []
        if s["lng"] is not None and s["lat"] is not None:
            comp += 5
            comp_bits.append("坐标 +5")
        else:
            comp_bits.append("坐标 0")
        if meta.get("has_source"):
            comp += 5
            comp_bits.append("出处 +5")
        else:
            comp_bits.append("出处 0")
        if meta.get("has_year"):
            comp += 5
            comp_bits.append("2026年 +5")
        else:
            comp_bits.append("2026年 0")

        if lv == "A":
            level_basis = "2026 公示四至 +40"
        elif lv == "B":
            level_basis = "公示示意图描点 +40"
        elif lv == "C":
            level_basis = "小区清单估算 +28（0.7×40）"
        elif lv == "D":
            level_basis = "无资料·同区推算 +12（0.3×40）"
        else:
            level_basis = "待核（无几何）+8（0.2×40）"
        list_basis = f"榜单第 {n} 名 +{_round1(list_score)}" if n else "未入榜 +0"
        cover_basis = (f"2km 内住宅 {s['cover_n']} 个（全城最多 {max_cover}）+{_round1(cover_score)}"
                       if (s["lng"] is not None and max_cover) else "缺坐标或无住宅 +0")

        parts = [
            {"key": "level", "label": "资料", "score": _round1(level_score),
             "max": LEVEL_MAX, "basis": level_basis},
            {"key": "list", "label": "榜单", "score": _round1(list_score),
             "max": LIST_MAX, "basis": list_basis},
            {"key": "cover", "label": "覆盖", "score": _round1(cover_score),
             "max": COVER_MAX, "basis": cover_basis},
            {"key": "complete", "label": "完整度", "score": _round1(comp),
             "max": COMPLETE_MAX, "basis": " / ".join(comp_bits)},
        ]
        total = _round1(sum(p["score"] for p in parts))
        out.append({
            "id": s["id"], "name": s["name"], "short_name": s["short_name"],
            "district": s["district"], "level": lv, "geom_kind": s["geom_kind"],
            "lng": s["lng"], "lat": s["lat"], "has_geom": lv is not None,
            "cover_2km": s["cover_n"], "list_rank": n,
            "score": total, "parts": parts,
            "rank_reason": {"total": total, "parts": parts},
            "source_title": meta.get("title", ""),
        })

    out.sort(key=lambda x: (-x["score"], x["name"]))
    for i, e in enumerate(out, 1):
        e["rank"] = i
    return {"city_name": city_name, "city_id": city_id, "items": out, "max_cover": max_cover}


def _cached_items(city_name: str) -> list[dict] | None:
    """从 school.rank_score / rank_reason 读回（build_rank_score.py 写过库才可用）。"""
    city = db.one("SELECT id FROM city WHERE name=:n", {"n": city_name})
    if not city:
        return None
    city_id = int(city["id"])
    rows = db.query(
        """SELECT id, name, short_name, district, lng, lat, rank_score, rank_reason
           FROM school WHERE city_id=:c AND level='primary'""",
        {"c": city_id})
    if not rows or all(r["rank_score"] is None for r in rows):
        return None

    lv_rows = db.query(
        """SELECT s.id, c.geom_kind FROM school s
           JOIN catchment c ON c.school_id=s.id AND c.year=:y
                AND c.geom_kind IN ('official_four_side','official_trace','official',
                                    'units_estimate','circle_estimate')
           WHERE s.city_id=:c AND s.level='primary'""",
        {"c": city_id, "y": YEAR})
    order = {"A": 0, "B": 1, "C": 2, "D": 3, None: 9}
    lv_map: dict[int, str | None] = {}
    for r in lv_rows:
        sid = int(r["id"])
        lv = _level_of(r["geom_kind"])
        if sid not in lv_map or order[lv] < order[lv_map[sid]]:
            lv_map[sid] = lv

    items: list[dict] = []
    for r in rows:
        sid = int(r["id"])
        reason = {}
        if r["rank_reason"]:
            try:
                reason = json.loads(r["rank_reason"])
            except (TypeError, ValueError):
                reason = {}
        parts = reason.get("parts") or []
        items.append({
            "id": sid, "name": r["name"], "short_name": r["short_name"] or r["name"],
            "district": r["district"] or "", "level": lv_map.get(sid),
            "lng": float(r["lng"]) if r["lng"] is not None else None,
            "lat": float(r["lat"]) if r["lat"] is not None else None,
            "score": float(r["rank_score"] or 0), "parts": parts,
            "rank_reason": reason,
        })
    return items


def list_schools(city_name: str, sort: str = "score", level: str = "all",
                 q: str | None = None, limit: int = 500, offset: int = 0) -> dict:
    """右栏全量名单：按综合分或校名排序，支持等级过滤与分页。

    优先读库（rank_score 已持久化），未写库时现场计算（慢但一致）。
    """
    cached = _cached_items(city_name)
    if cached is not None:
        items = cached
        max_cover = None
    else:
        data = compute(city_name)
        items = data["items"]
        max_cover = data["max_cover"]

    allow = FILTER_LEVELS.get(level, None)
    if allow is not None:
        items = [s for s in items if s["level"] in allow]
    if q:
        kw = q.strip()
        items = [s for s in items if kw in (s["name"] or "") or kw in (s["short_name"] or "")]
    if sort == "name":
        items = sorted(items, key=lambda x: (x["district"], x["name"]))
    else:
        items = sorted(items, key=lambda x: (-x["score"], x["name"]))
    for i, e in enumerate(items, 1):
        e["rank"] = i

    total = len(items)
    lim = min(max(int(limit or 500), 1), 1000)
    off = max(int(offset or 0), 0)
    page = items[off:off + lim]
    return {
        "city_name": city_name,
        "sort": "name" if sort == "name" else "score",
        "level": level,
        "q": q or "",
        "total": total,
        "limit": lim,
        "offset": off,
        "has_more": off + lim < total,
        "max_cover": max_cover,
        "stats": {
            lv: sum(1 for s in items if s["level"] == lv) for lv in ("A", "B", "C", "D")
        },
        "items": page,
    }


def persist(city_name: str) -> dict:
    """把分数写回 school.rank_score / school.rank_reason。"""
    data = compute(city_name)
    if not data["city_id"]:
        return {"city_name": city_name, "updated": 0}
    for e in data["items"]:
        db.execute(
            "UPDATE school SET rank_score=:s, rank_reason=:r WHERE id=:i",
            {"s": e["score"], "r": json.dumps(e["rank_reason"], ensure_ascii=False), "i": e["id"]})
    return {"city_name": city_name, "updated": len(data["items"]),
            "max_cover": data["max_cover"], "items": data["items"]}
