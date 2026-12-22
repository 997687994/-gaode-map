# -*- coding: utf-8 -*-
"""坐标回填：把"待核"变成"已定位"，每一步留审计（geocode_log）"""
from __future__ import annotations

import time

from .. import db
from . import amap

TYPE_FILTER = {
    "school_primary": "141203",
    "school_junior": "141202",
    "residence": "120300",
}

EXACT_BONUS = 0.25
PARTIAL = 0.6
THRESHOLD_OK = 0.85
THRESHOLD_AMBIG = 0.6


def _score(query: str, cand_name: str) -> float:
    q, c = query.replace(" ", ""), (cand_name or "").replace(" ", "")
    if not c:
        return 0.0
    if q == c:
        return 1.0
    if q in c or c in q:
        return PARTIAL + EXACT_BONUS * min(len(q), len(c)) / max(len(q), len(c))
    overlap = len(set(q) & set(c)) / max(len(set(q)), 1)
    return round(overlap * 0.5, 2)


def backfill(city_id: int, targets: list[str], dry_run: bool = False) -> dict:
    city = db.one("SELECT name FROM city WHERE id=:i", {"i": city_id})
    if not city:
        raise ValueError("城市不存在")
    city_name = city["name"]

    jobs: list[tuple[str, dict]] = []
    if "school" in targets:
        for s in db.query(
                """SELECT id,name,level FROM school
                   WHERE city_id=:c AND (lng IS NULL OR geocode_status<>'ok')""", {"c": city_id}):
            jobs.append(("school", s))
    if "residence" in targets:
        for r in db.query(
                """SELECT id,name FROM residence
                   WHERE city_id=:c AND (lng IS NULL OR geocode_status<>'ok')""", {"c": city_id}):
            jobs.append(("residence", r))

    if dry_run:
        return {"dry_run": True, "pending": len(jobs),
                "est_quota": len(jobs), "city": city_name,
                "note": "每个待核条目预计消耗 1 次高德搜索配额"}

    done, missing, ambiguous = 0, 0, 0
    details: list[dict] = []
    for kind, row in jobs:
        types = TYPE_FILTER["residence"] if kind == "residence" else \
            TYPE_FILTER["school_primary" if row.get("level") == "primary" else "school_junior"]
        try:
            cands = amap.search_first(row["name"], city_name, types=types)
        except amap.AmapError as exc:
            details.append({"target": row["name"], "status": "error", "msg": exc.message})
            break

        best, best_score = None, 0.0
        for c in cands:
            sc = _score(row["name"], c["name"])
            if sc > best_score:
                best, best_score = c, sc

        if best and best_score >= THRESHOLD_OK:
            status = "ok"
            done += 1
        elif best and best_score >= THRESHOLD_AMBIG:
            status = "ambiguous"        # 有疑似匹配，人工核
            ambiguous += 1
        else:
            status = "missing"
            missing += 1

        if status == "missing":
            db.execute("UPDATE %s SET geocode_status='missing' WHERE id=:i" % kind,
                       {"i": row["id"]})
        else:
            db.execute(
                """UPDATE {t} SET lng=:lng, lat=:lat, geocode_status=:st, amap_poi_id=:pid
                   WHERE id=:i""".format(t=kind),
                {"lng": best["lng"], "lat": best["lat"], "st": status,
                 "pid": best["poi_id"], "i": row["id"]})

        db.execute(
            """INSERT INTO geocode_log (target_type,target_id,provider,query,matched_name,score,status)
               VALUES (:tt,:tid,'amap',:q,:mn,:sc,:st)""",
            {"tt": kind, "tid": row["id"], "q": row["name"],
             "mn": best["name"] if best else None, "sc": round(best_score, 2), "status": status})

        details.append({"target": row["name"], "status": status,
                        "matched": best["name"] if best else None,
                        "score": round(best_score, 2)})
        time.sleep(0.12)                # 控制 QPS，别触发并发限制

    return {"dry_run": False, "ok": done, "ambiguous": ambiguous, "missing": missing,
            "total": len(jobs), "details": details[:50]}
