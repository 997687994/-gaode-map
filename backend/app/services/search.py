# -*- coding: utf-8 -*-
"""核心命中算法（唯一实现，前端不得重算）

口径见 memory/01_数据字典.md 计算口径 & 02_接口契约.md 附录 A
"""
from __future__ import annotations

import time
import uuid
from typing import Any, Iterable

from .. import config, db
from .geo import haversine_m

VALID_RADII = (500, 1000, 2000, 3000)


class SearchInputError(ValueError):
    pass


def _load_schools(city_id: int, ids: list[int]) -> list[dict]:
    if not ids:
        return []
    placeholders = ",".join(f":i{n}" for n in range(len(ids)))
    rows = db.query(
        f"""SELECT id,name,short_name,level,district,lng,lat,geocode_status
            FROM school WHERE city_id=:c AND id IN ({placeholders})""",
        {"c": city_id, **{f"i{n}": v for n, v in enumerate(ids)}},
    )
    order = {sid: n for n, sid in enumerate(ids)}
    return sorted(rows, key=lambda r: order.get(r["id"], 99))


def _clues_for(res_ids: Iterable[int], school_ids: set[int]) -> dict[int, list[dict]]:
    res_ids = list(res_ids)
    if not res_ids or not school_ids:
        return {}
    ph = ",".join(f":r{n}" for n in range(len(res_ids)))
    sh = ",".join(f":s{n}" for n in range(len(school_ids)))
    rows = db.query(
        f"""SELECT c.residence_id, c.school_id, c.clue_type, c.year, c.evidence,
                   c.confidence, c.is_exception, c.exception_desc, c.source_id,
                   s.title AS source_title, s.url AS source_url, s.publisher,
                   sc.name AS school_name, sc.level AS school_level
            FROM link_clue c
            JOIN source s ON s.id = c.source_id
            JOIN school sc ON sc.id = c.school_id
            WHERE c.residence_id IN ({ph}) AND c.school_id IN ({sh})
            ORDER BY FIELD(c.confidence,'high','medium','low'), c.year DESC""",
        {**{f"r{n}": v for n, v in enumerate(res_ids)},
         **{f"s{n}": v for n, v in enumerate(school_ids)}},
    )
    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(r["residence_id"], []).append(r)
    return out


def search(payload: dict) -> dict:
    t0 = time.perf_counter()
    city_id = int(payload.get("city_id") or 0)
    if not city_id:
        raise SearchInputError("缺少 city_id")

    levels = [lv for lv in (payload.get("levels") or ["primary", "junior"]) if lv in ("primary", "junior")]
    if not levels:
        raise SearchInputError("至少选择一个学段（小学/初中）")

    items = payload.get("items") or []
    if not items:
        raise SearchInputError("至少添加一个学校条件")

    global_radius = int(payload.get("global_radius_m") or 2000)
    if global_radius not in VALID_RADII:
        raise SearchInputError(f"距离只支持 {VALID_RADII}")

    mode = payload.get("mode") if payload.get("mode") in ("any", "both") else "any"
    has_clue = bool(payload.get("has_clue"))
    limit = max(1, min(int(payload.get("limit") or 200), 500))
    warnings: list[str] = []

    # ---- 条件归一化：每校各自半径
    want: dict[int, int] = {}
    for it in items:
        sid = int(it.get("school_id") or 0)
        if not sid:
            continue
        r = int(it.get("radius_m") or global_radius)
        if r not in VALID_RADII:
            r = global_radius
        want[sid] = r

    schools = _load_schools(city_id, list(want.keys()))
    if not schools:
        raise SearchInputError("所选学校不属于当前城市，请切换城市后重新检索")

    schools = [s for s in schools if s["level"] in levels]
    if not schools:
        raise SearchInputError("所选学校与勾选的学段不一致")

    located = [s for s in schools if s["lng"] is not None and s["lat"] is not None]
    for s in schools:
        if s["lng"] is None or s["lat"] is None:
            warnings.append(f"「{s['name']}」缺坐标，未参与距离计算（待核）")

    prim = [s for s in located if s["level"] == "primary"]
    juni = [s for s in located if s["level"] == "junior"]
    if mode == "both" and not (prim and juni):
        mode = "any"
        warnings.append("双校模式需要同时选中并定位到小学与初中，已自动降为“靠近任一”")

    if not located:
        return _empty_result(city_id, payload, schools, warnings, t0,
                             "所选学校均缺坐标，无法进行距离计算")

    # ---- 遍历住宅
    res_rows = db.query(
        """SELECT id,name,district,lng,lat,geocode_status,build_year
           FROM residence WHERE city_id=:c""", {"c": city_id})
    pending = [r for r in res_rows if r["lng"] is None or r["lat"] is None]
    if pending:
        warnings.append(f"{len(pending)} 个住宅缺坐标，已排除命中计算（标待核）")

    hits: list[dict] = []
    for r in res_rows:
        if r["lng"] is None or r["lat"] is None:
            continue
        dists = {}
        for s in located:
            d = haversine_m(r["lng"], r["lat"], s["lng"], s["lat"])
            if d >= 0 and d <= want[s["id"]]:
                dists[s["id"]] = d
        if not dists:
            continue
        hit_prim = [sid for sid in dists if sid in {s["id"] for s in prim}]
        hit_juni = [sid for sid in dists if sid in {s["id"] for s in juni}]

        if mode == "both" and not (hit_prim and hit_juni):
            continue

        clues = _clues_for([r["id"]], set(want.keys())).get(r["id"], [])
        strong = [c for c in clues if c["confidence"] in ("high", "medium")]
        if has_clue and not strong:
            continue

        hits.append({
            "residence": r, "dists": dists, "clues": clues,
            "hit_prim": hit_prim, "hit_juni": hit_juni,
        })

    # ---- 打分
    total_schools = max(1, len(located))
    for h in hits:
        dvals = []
        for sid, d in h["dists"].items():
            rad = want[sid] or global_radius
            dvals.append(1 - min(d, rad) / rad)
        dist_score = 100 * (sum(dvals) / len(dvals) if dvals else 0)
        clue_score = 100 * min(1.0, sum(
            config.CLUE_WEIGHT.get(c["clue_type"], 0.2)
            for c in h["clues"] if c["confidence"] in ("high", "medium")))
        count_score = 100 * min(1.0, len(h["dists"]) / total_schools)
        h["score"] = round(0.55 * dist_score + 0.30 * clue_score + 0.15 * count_score, 1)
        h["hit_mode"] = "both" if (h["hit_prim"] and h["hit_juni"]) else (
            "primary" if h["hit_prim"] else "junior")

    hits.sort(key=lambda h: h["score"], reverse=True)
    truncated = len(hits) > limit
    if truncated:
        warnings.append(f"命中 {len(hits)} 个，仅返回前 {limit} 个")
    hits = hits[:limit]

    school_map = {s["id"]: s for s in located}
    residences = []
    for h in hits:
        r = h["residence"]
        residences.append({
            "id": r["id"], "name": r["name"], "district": r["district"],
            "lng": float(r["lng"]), "lat": float(r["lat"]),
            "hit_mode": h["hit_mode"], "score": h["score"],
            "distances": [
                {"school_id": sid, "dist_m": d, "radius_m": want[sid]}
                for sid, d in sorted(h["dists"].items(), key=lambda kv: kv[1])
            ],
            "clues": [_clue_out(c) for c in h["clues"][:4]],
            "flags": {"missing_coord": False, "has_clue": bool(h["clues"])},
        })

    session_id = payload.get("session_id") or str(uuid.uuid4())
    conditions = {
        "levels": levels, "items": [{"school_id": k, "radius_m": v} for k, v in want.items()],
        "global_radius_m": global_radius, "mode": mode, "has_clue": has_clue,
    }
    db.execute(
        """REPLACE INTO search_session (id, city_id, conditions_json, result_summary_json)
           VALUES (:id,:c,:cond,:sum)""",
        {"id": session_id, "c": city_id,
         "cond": __import__("json").dumps(conditions, ensure_ascii=False),
         "sum": __import__("json").dumps(
             {"hit": len(residences), "scanned": len(res_rows), "pending": len(pending)},
             ensure_ascii=False)},
    )

    return {
        "session_id": session_id,
        "schools": [{
            "id": s["id"], "name": s["name"], "level": s["level"],
            "lng": float(s["lng"]) if s["lng"] else None,
            "lat": float(s["lat"]) if s["lat"] else None,
            "geocode_status": s["geocode_status"], "radius_m": want[s["id"]],
        } for s in schools],
        "residences": residences,
        "stats": {"scanned": len(res_rows), "hit": len(residences),
                  "pending_geocode": len(pending), "mode": mode,
                  "elapsed_ms": int((time.perf_counter() - t0) * 1000)},
        "warnings": warnings,
    }, session_id


def _clue_out(c: dict) -> dict:
    return {
        "clue_type": c["clue_type"], "school_id": c["school_id"],
        "school_name": c["school_name"], "school_level": c["school_level"],
        "year": c["year"], "confidence": c["confidence"], "evidence": c["evidence"],
        "is_exception": bool(c["is_exception"]), "exception_desc": c["exception_desc"],
        "source_id": c["source_id"], "source_title": c["source_title"],
        "source_url": c["source_url"], "publisher": c["publisher"],
    }


def _empty_result(city_id, payload, schools, warnings, t0, msg):
    return {
        "session_id": payload.get("session_id") or str(uuid.uuid4()),
        "schools": [{"id": s["id"], "name": s["name"], "level": s["level"],
                     "lng": None, "lat": None,
                     "geocode_status": s["geocode_status"],
                     "radius_m": payload.get("global_radius_m") or 2000} for s in schools],
        "residences": [],
        "stats": {"scanned": 0, "hit": 0, "pending_geocode": 0, "mode": "any",
                  "elapsed_ms": int((time.perf_counter() - t0) * 1000)},
        "warnings": warnings + [msg],
    }, payload.get("session_id") or str(uuid.uuid4())


def list_residences(city_id: int) -> list[dict]:
    """全城住宅只读列表（D4/J5 全城上图 + 红绿全量判定用）。

    - 缺坐标保留在列表（lng/lat 为 null，geocode_status 原样），不参与距离计算
    - has_clue：存在 link_clue.confidence in ('high','medium') 的记录（口径同 search）
    - 按 district, name 排序；纯本地查询，不调高德
    """
    rows = db.query(
        """SELECT r.id, r.name, r.district, r.address, r.lng, r.lat, r.geocode_status,
                  EXISTS(SELECT 1 FROM link_clue c
                         WHERE c.residence_id = r.id AND c.confidence IN ('high','medium')) AS has_clue
           FROM residence r
           WHERE r.city_id = :c
           ORDER BY r.district, r.name""",
        {"c": city_id})
    out: list[dict] = []
    for r in rows:
        located = r["lng"] is not None and r["lat"] is not None
        out.append({
            "id": r["id"],
            "name": r["name"],
            "district": r["district"],
            "address": r["address"],
            "lng": float(r["lng"]) if located else None,
            "lat": float(r["lat"]) if located else None,
            "geocode_status": r["geocode_status"] or "missing",
            "has_clue": bool(r["has_clue"]),
        })
    return out


def residence_detail(res_id: int, school_ids: list[int], city_id: int) -> dict:
    r = db.one("SELECT * FROM residence WHERE id=:i AND city_id=:c", {"i": res_id, "c": city_id})
    if not r:
        raise LookupError("住宅不存在")

    schools = _load_schools(city_id, school_ids) if school_ids else []
    distances = []
    for s in schools:
        if s["lng"] is None or r["lng"] is None:
            continue
        d = haversine_m(r["lng"], r["lat"], s["lng"], s["lat"])
        distances.append({"school_id": s["id"], "name": s["name"], "level": s["level"],
                          "dist_m": d, "radius_m": None, "hit": None})
    distances.sort(key=lambda x: x["dist_m"])

    school_id_set = {s["id"] for s in schools} or {0}
    clues = _clues_for([res_id], school_id_set).get(res_id, [])

    cat_rows = db.query(
        """SELECT c.*, s.name AS school_name, s.level AS school_level,
                  src.title AS source_title, src.url AS source_url, src.publisher
           FROM catchment c
           JOIN school s ON s.id=c.school_id
           JOIN source src ON src.id=c.source_id
           WHERE c.school_id IN ({ph}) ORDER BY c.year DESC""".format(
            ph=",".join(f":s{n}" for n in range(len(school_id_set)))),
        {f"s{n}": v for n, v in enumerate(school_id_set)})

    policy = db.query(
        """SELECT p.title,p.content,p.year,p.level,src.title AS source_title,src.url AS source_url
           FROM policy_note p JOIN source src ON src.id=p.source_id
           WHERE p.city_id=:c ORDER BY p.year DESC""", {"c": city_id})

    return {
        "id": r["id"], "name": r["name"], "district": r["district"], "address": r["address"],
        "build_year": r["build_year"], "lng": float(r["lng"]) if r["lng"] else None,
        "lat": float(r["lat"]) if r["lat"] else None, "geocode_status": r["geocode_status"],
        "distances": distances,
        "catchments": [{
            "school_id": c["school_id"], "school_name": c["school_name"],
            "school_level": c["school_level"], "year": c["year"], "rule_type": c["rule_type"],
            "rule_text": c["rule_text"], "units": c["units_json"], "confidence": c["confidence"],
            "source_id": c["source_id"], "source_title": c["source_title"],
            "note": c["note"],
        } for c in cat_rows],
        "clues": [_clue_out(c) for c in clues],
        "policy": policy,
        "disclaimer": {"catchment": config.DISCLAIMER["catchment"],
                       "residence": config.DISCLAIMER["residence"],
                       "junior": config.DISCLAIMER["junior"]},
    }
