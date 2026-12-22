# -*- coding: utf-8 -*-
"""学校目录服务（左栏选校器 / 按区浏览 / 右栏榜单）

口径：
- 只做小学（school.level='primary'）
- 等级取当年 catchment.geom_kind 映射（与 blocks.LEVEL_BY_KIND 同一套）
- 没有 catchment 的学校 level=None（列表标"待核"），但仍出现在目录里（不许空着）
"""
from __future__ import annotations

from typing import Any

from .. import db
from ..config import YEAR
from .blocks import LEVEL_BY_KIND

DISTRICT_ORDER = ["金水区", "中原区", "二七区", "管城回族区", "惠济区", "郑东新区"]

# ranking.list_key 的城市前缀（表里没有 city_id，用前缀认领；新城市按同规则加）
CITY_LIST_KEY_PREFIX = {"郑州": "zz_"}

# 左栏筛选键 → 允许的等级集合；all = 不限
# official 四至(A/B) / estimate 清单估算(C) / none 无资料(D 估算圆) / pending 待核(无几何)
LEVEL_FILTERS = {
    "all": None,
    "official": {"A", "B"},
    "estimate": {"C"},
    "none": {"D"},
    "pending": {None},
}


def _level_of(kind: str | None) -> str | None:
    lv, _detail = LEVEL_BY_KIND.get((kind or "").strip(), (None, None))
    return lv or None


def _school_rows(city_name: str) -> list[dict]:
    """一校一行（多 catchment 时按 A>B>C>D 取一条，避免同校重复出现）。"""
    rows = db.query(
        """SELECT s.id, s.name, s.short_name, s.district, s.lng, s.lat,
                  s.geocode_status, c.geom_kind, c.est_radius_m, c.note
           FROM school s
           JOIN city ci ON ci.id = s.city_id
           LEFT JOIN catchment c ON c.school_id = s.id AND c.year = :y
                AND c.geom_kind IN ('official_four_side','official_trace','official',
                                    'units_estimate','circle_estimate')
           WHERE s.level = 'primary' AND ci.name = :city
           ORDER BY s.district, s.name""",
        {"city": city_name, "y": YEAR})

    rank = {"A": 0, "B": 1, "C": 2, "D": 3, None: 9}
    best: dict[int, dict] = {}
    for r in rows:
        sid = int(r["id"])
        lv = _level_of(r["geom_kind"])
        cur = best.get(sid)
        if cur is None or rank[lv] < rank[cur["level"]]:
            best[sid] = {
                "id": sid,
                "name": r["name"],
                "short_name": r["short_name"] or r["name"],
                "district": r["district"] or "",
                "level": lv,
                "level_kind": (r["geom_kind"] or "").strip() or None,
                "radius_m": float(r["est_radius_m"]) if r["est_radius_m"] is not None else None,
                "lng": float(r["lng"]) if r["lng"] is not None else None,
                "lat": float(r["lat"]) if r["lat"] is not None else None,
                "has_geom": lv is not None,
                "geocode_status": r["geocode_status"] or "missing",
                "pending": lv is None,
                "note": r["note"] or "",
            }
    return [best[k] for k in sorted(best)]


def catalog(city_name: str) -> dict:
    """六区目录计数（按区浏览面板的头行）。"""
    items = _school_rows(city_name)
    by: dict[str, dict[str, Any]] = {}
    for s in items:
        d = s["district"] or "未分区"
        c = by.setdefault(d, {"name": d, "total": 0, "A": 0, "B": 0, "C": 0, "D": 0, "none": 0})
        c["total"] += 1
        c[(s["level"] or "none")] += 1
    ordered = [by.pop(d) for d in DISTRICT_ORDER if d in by] + \
              [by[k] for k in sorted(by)]
    return {
        "city_name": city_name,
        "total": len(items),
        "districts": ordered,
        "with_geom": sum(1 for s in items if s["has_geom"]),
        "levels": {
            lv: sum(1 for s in items if s["level"] == lv) for lv in ("A", "B", "C", "D")
        },
        "none": sum(1 for s in items if s["level"] is None),
    }


def directory(city_name: str, district: str | None = None, level: str = "all",
              q: str | None = None, limit: int = 500, offset: int = 0) -> dict:
    """左栏选校器 / 按区浏览列表。

    level: all | official（A/B 四至+描点） | estimate（C/D 估算） | none（无几何，待核）
    q: 校名/简称包含匹配（前端检索用；也可由后端一次给全量在本地过滤）
    """
    allow = LEVEL_FILTERS.get(level, None)
    items = _school_rows(city_name)
    if district:
        items = [s for s in items if s["district"] == district]
    if allow is not None:
        items = [s for s in items if s["level"] in allow]
    if q:
        kw = q.strip()
        items = [s for s in items if kw in (s["name"] or "") or kw in (s["short_name"] or "")]

    total = len(items)
    lim = min(max(int(limit or 500), 1), 1000)
    off = max(int(offset or 0), 0)
    page = items[off:off + lim]
    return {
        "city_name": city_name,
        "district": district,
        "level": level,
        "q": q or "",
        "total": total,
        "limit": lim,
        "offset": off,
        "items": page,
    }


# ---------------------------------------------------------------- 右栏榜单

def primary_ranking(city_name: str, limit: int = 20, offset: int = 0) -> dict:
    """小学族榜单（ranking 表 level=primary），带学校等级与几何态，供右栏默认列表。

    返回结构对前端稳定：没有榜单数据时 ok=True + items=[] + notice 说明，不报错。
    """
    # ranking 表没存 city_id（v1.2 建表时的简化），按 list_key 前缀认领城市；
    # 目前只有郑州一城的榜单，未收录城市返回空 + notice，不报错、不乱攀。
    prefix = CITY_LIST_KEY_PREFIX.get(city_name)
    where, params = "r.level = 'primary'", {}
    if prefix:
        where += " AND r.list_key LIKE :p"
        params["p"] = f"{prefix}%"
    head = db.one(
        f"""SELECT r.list_key, r.list_title, r.year, r.caliber,
                  s.id AS source_id, s.publisher, s.url, s.kind, s.credibility, s.publish_year
           FROM ranking r
           JOIN source s ON s.id = r.source_id
           WHERE {where}
           ORDER BY r.year DESC, r.rank_no LIMIT 1""",
        params)
    if not head:
        return {"city_name": city_name, "list_key": None, "list_title": None,
                "total": 0, "items": [],
                "notice": "该城市暂无小学榜单（可先看按区浏览）"}

    rows = db.query(
        """SELECT r.rank_no, r.school_name, r.school_id,
                  s.name AS matched_name, s.district, s.lng, s.lat, s.geocode_status,
                  c.geom_kind
           FROM ranking r
           LEFT JOIN school s ON s.id = r.school_id
           LEFT JOIN catchment c ON c.school_id = s.id AND c.year = :y
                AND c.geom_kind IN ('official_four_side','official_trace','official',
                                    'units_estimate','circle_estimate')
           WHERE r.list_key = :k
           ORDER BY r.rank_no""",
        {"k": head["list_key"], "y": YEAR})

    # 一校一行：同一名次重复 catchment 时取等级最高的
    rank = {"A": 0, "B": 1, "C": 2, "D": 3, None: 9}
    merged: dict[int, dict] = {}
    for r in rows:
        no = int(r["rank_no"])
        lv = _level_of(r["geom_kind"])
        cur = merged.get(no)
        if cur is None or rank[lv] < rank[cur["level"]]:
            merged[no] = {
                "rank": no,
                "school_name": r["school_name"],
                "matched_name": r["matched_name"],
                "school_id": r["school_id"],
                "district": r["district"],
                "lng": float(r["lng"]) if r["lng"] is not None else None,
                "lat": float(r["lat"]) if r["lat"] is not None else None,
                "geocode_status": r["geocode_status"] or "missing",
                "level": lv,
                "has_geom": lv is not None,
                "selectable": bool(r["school_id"]),
            }
    items = [merged[k] for k in sorted(merged)]

    total = len(items)
    lim = min(max(int(limit or 20), 1), 100)
    off = max(int(offset or 0), 0)
    notice = ("流传榜单，非官方排名，仅供参考。"
              if head["kind"] == "ranking" else
              "该名单来自官方招生计划，按计划班数排列，不是排名。")
    return {
        "city_name": city_name,
        "list_key": head["list_key"],
        "list_title": head["list_title"],
        "year": head["year"],
        "caliber": head["caliber"],
        "publisher": head["publisher"],
        "source_url": head["url"],
        "source_kind": head["kind"],
        "credibility": head["credibility"],
        "notice": notice,
        "total": total,
        "limit": lim,
        "offset": off,
        "has_more": off + lim < total,
        "items": items[off:off + lim],
    }
