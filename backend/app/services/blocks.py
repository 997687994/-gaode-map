# -*- coding: utf-8 -*-
"""划片块服务：取块、射线法点在多边形内、红绿落点判定（ADR-009/010/012）

口径见 memory/01_数据字典.md 第 9 节：
- block.kind：official（当年公示四至几何化）/ textonly / candidate；
  只有 official 计入"确定在片"，其余一律 pending（v1.2 / ADR-013）
- 点在多边形内：射线法（经纬度平面近似，3km 内误差可忽略）
- 候选块（candidate）不计入"在片（绿）"的确定判定
"""
from __future__ import annotations

import json
import math
from typing import Any

from .. import db
from ..config import YEAR
from .coord import wgs84_to_gcj02

# v1.2.2 四级出图（ADR-015）：
#   A official_four_side = 当年公示四至围合（可核原文）；year 由 config.YEAR（2026）统一
#   B official_trace     = 公示示意图描点
#   C units_estimate     = 只有小区楼院清单 / 仅部分边界可匹配 → 估算面
#   D circle_estimate    = 完全无资料 → 以校点为心估算圆
# 只有 A/B 计入"在片（绿）"；C/D 只给"黄=估算范围内"，永不给绿。
LEVEL_BY_KIND = {
    "official_four_side": ("A", "four_side"),
    "official": ("A", "four_side"),
    "official_trace": ("B", "trace"),
    "units_estimate": ("C", "units_estimate"),
    "circle_estimate": ("D", "circle_estimate"),
}
OFFICIAL_KINDS = {"official_four_side", "official_trace", "official"}
ESTIMATE_KINDS = {"units_estimate", "circle_estimate"}
PENDING_KINDS = {"textonly", "candidate"} | ESTIMATE_KINDS
DISCLAIMER_IDS = ["catchment", "geometry_test"]
ESTIMATE_NOTICE = f"估算范围，非该校 {YEAR} 公示划片，仅供参考"


# ---------------------------------------------------------------- 几何工具

def _parse_poly(raw: Any) -> list[list[float]] | None:
    """解析 geometry_json / poly_json；非法或缺坐标返回 None（不伪造多边形）。"""
    if not raw:
        return None
    try:
        poly = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return None
    if not isinstance(poly, list) or len(poly) < 3:
        return None
    out: list[list[float]] = []
    for pt in poly:
        try:
            lng, lat = float(pt[0]), float(pt[1])
            out.append([lng, lat])
        except Exception:
            return None
    return out


def point_in_polygon(lng: float, lat: float, poly: list[list[float]] | None) -> bool:
    """射线法判断点是否落在多边形内；poly 为空/非法时返回 False。"""
    if not poly or len(poly) < 3:
        return False
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


# ---------------------------------------------------------------- 取块

def _catchment_blocks(city_name: str | None, school_ids: list[int] | None,
                      level: str | None) -> list[dict]:
    sql = """
        SELECT c.id AS catchment_id, c.school_id, c.year, c.rule_text, c.units_json,
               c.geom_kind, c.geometry_json, c.source_id, c.confidence, c.note,
               c.geom_method, c.est_level, c.est_radius_m, c.est_basis,
               c.est_units_total, c.est_units_located,
               s.name AS school_name, s.level AS school_level,
               s.district AS school_district, s.lng AS school_lng, s.lat AS school_lat,
               src.url AS source_url
        FROM catchment c
        JOIN school s ON s.id = c.school_id
        JOIN city ci ON ci.id = s.city_id
        LEFT JOIN source src ON src.id = c.source_id
    """
    params: dict[str, Any] = {}
    if city_name:
        sql += " WHERE ci.name = :city"
        params["city"] = city_name

    rows = db.query(sql, params)
    if school_ids:
        rows = [r for r in rows if r["school_id"] in school_ids]
    if level:
        rows = [r for r in rows if r["school_level"] == level]

    blocks: list[dict] = []
    for r in rows:
        poly = _parse_poly(r["geometry_json"])
        kind_raw = (r["geom_kind"] or "").strip()
        level, level_detail = LEVEL_BY_KIND.get(kind_raw, ("", kind_raw or "unknown"))
        kind = "official" if kind_raw in OFFICIAL_KINDS else (
            "estimate" if kind_raw in ESTIMATE_KINDS else "textonly")
        pending = kind != "official" or poly is None
        note = r["note"] or ""
        if poly is not None:
            # 库里存 WGS84（可审计），对前端统一给 GCJ-02
            poly = [list(wgs84_to_gcj02(x, y)) for x, y in poly]
        if poly is None:
            note = (note + "；" if note else "") + "该校缺坐标，划片块未就绪（待核）"
        if kind == "estimate":
            note = (note + "；" if note else "") + ESTIMATE_NOTICE

        units: list[Any] = []
        if r["units_json"]:
            try:
                units = json.loads(r["units_json"])
                if not isinstance(units, list):
                    units = []
            except Exception:
                units = []

        blocks.append({
            "block_id": f"c{r['catchment_id']}",
            "school_id": r["school_id"],
            "school_name": r["school_name"],
            "school_lng": float(r["school_lng"]) if r["school_lng"] is not None else None,
            "school_lat": float(r["school_lat"]) if r["school_lat"] is not None else None,
            "year": r["year"],
            "district": r.get("school_district"),
            "geom_method": r.get("geom_method"),
            "geom_kind": kind_raw,
            "level": level,
            "level_detail": level_detail,
            "estimated": kind == "estimate",
            "kind": kind,
            "rule_text": r["rule_text"] or "",
            "units_count": len(units),
            "units_total": r.get("est_units_total"),
            "units_located": r.get("est_units_located"),
            "radius_m": r.get("est_radius_m") if kind == "estimate" else None,
            "basis": r.get("est_basis") or "",
            "area_km2": _poly_area_km2(poly) if poly else None,
            "poly": poly,
            "source_id": r["source_id"],
            "source_url": r["source_url"],
            "confidence": r["confidence"],
            "pending": pending,
            "note": note,
        })
    return blocks


def _candidate_blocks(city_name: str | None) -> list[dict]:
    sql = """
        SELECT id, school_name, evidence_url, source_title, poly_json, confidence
        FROM candidate_block WHERE status = 'pending'
    """
    params: dict[str, Any] = {}
    if city_name:
        sql += " AND city_name = :city"
        params["city"] = city_name
    rows = db.query(sql, params)

    blocks: list[dict] = []
    for c in rows:
        poly = _parse_poly(c["poly_json"])
        blocks.append({
            "block_id": f"cand:{c['id']}",
            "school_id": None,
            "school_name": c["school_name"],
            "year": None,
            "kind": "candidate",
            "rule_text": c["source_title"] or "",
            "units_count": 0,
            "poly": poly,
            "source_id": None,
            "source_url": c["evidence_url"],
            "confidence": c["confidence"],
            "pending": True,
            "note": "联网检索候选，待人工核验；不计入确定在片判定",
        })
    return blocks


def _placeholder_blocks(city_name: str | None, school_ids: list[int] | None,
                        level: str | None, have: set[int]) -> list[dict]:
    """没有 catchment 记录的学校（缺坐标/校点存疑）也要留在列表里，标"待核"，不上图。"""
    sql = """SELECT s.id, s.name, s.district, s.lng, s.lat, s.geocode_status
             FROM school s JOIN city ci ON ci.id = s.city_id
             WHERE s.level = 'primary'"""
    params: dict[str, Any] = {}
    if city_name:
        sql += " AND ci.name = :city"
        params["city"] = city_name
    out: list[dict] = []
    for r in db.query(sql, params):
        if int(r["id"]) in have:
            continue
        if school_ids and int(r["id"]) not in school_ids:
            continue
        out.append({
            "block_id": f"none:{r['id']}",
            "school_id": int(r["id"]),
            "school_name": r["name"],
            "school_lng": float(r["lng"]) if r["lng"] is not None else None,
            "school_lat": float(r["lat"]) if r["lat"] is not None else None,
            "year": None,
            "district": r["district"],
            "geom_method": None,
            "geom_kind": None,
            "level": None,
            "level_detail": "no_coords" if r["geocode_status"] != "ok" else "no_geometry",
            "estimated": False,
            "kind": "textonly",
            "rule_text": "",
            "units_count": 0,
            "units_total": None,
            "units_located": None,
            "radius_m": None,
            "basis": "",
            "area_km2": None,
            "poly": None,
            "source_id": None,
            "source_url": None,
            "confidence": None,
            "pending": True,
            "note": ("该校缺坐标（待核），暂不出图" if r["geocode_status"] != "ok"
                     else "该校校点存疑或资料未收录（待核），暂不出图"),
        })
    return out


def list_blocks(city_name: str, school_ids: list[int] | None = None,
                level: str | None = None) -> list[dict]:
    """某城市的全部划片块（四级几何 + 联网候选 + 缺资料占位）。"""
    blocks = _catchment_blocks(city_name, school_ids, level)
    have = {b["school_id"] for b in blocks if b["school_id"]}
    return blocks + _candidate_blocks(city_name) + \
        _placeholder_blocks(city_name, school_ids, level, have)


# ---------------------------------------------------------------- 单校块详情

def _poly_area_km2(poly: list[list[float]]) -> float:
    """等距圆柱近似 + 鞋带公式算多边形面积（km²，保留 2 位）；无合法环返回 0。"""
    if not poly or len(poly) < 3:
        return 0.0
    lat0 = sum(p[1] for p in poly) / len(poly)
    m_per_deg_lat = 110540.0
    m_per_deg_lng = 111320.0 * math.cos(math.radians(lat0))
    pts = [(p[0] * m_per_deg_lng, p[1] * m_per_deg_lat) for p in poly]
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return round(abs(s) / 2 / 1_000_000, 2)


def detail_by_school(school_id: int) -> dict:
    """按学校取当年（config.YEAR）official 块详情。

    返回 {"school": {...}|None, "block": {...}|None, "notice": str|None, "status": ...}
    - school 不存在：status=not_found，school=None
    - 非 primary（初中/高中）：status=level_unsupported，block=None，notice 给明确说明
    - primary 但无当年 official 块：status=no_block，block=None，notice 待核提示
    - poly 一律 GCJ-02（复用本文件既有的 wgs84_to_gcj02 转换，不另写一套）
    """
    school = db.one("SELECT id,name,district,level FROM school WHERE id=:i", {"i": school_id})
    if not school:
        return {"school": None, "block": None, "notice": "学校不存在", "status": "not_found"}

    brief = {"id": school["id"], "name": school["name"],
             "district": school["district"], "level": school["level"]}

    if school["level"] != "primary":
        return {"school": brief, "block": None,
                "notice": "初中按区中招办统一分配，本系统不提供初中划片块（关联仅为弱参考，不代表对口）",
                "status": "level_unsupported"}

    row = db.one(
        """SELECT c.id, c.year, c.source_year, c.rule_text, c.geometry_json, c.note, c.source_id,
                  c.geom_kind, c.est_level, c.est_radius_m, c.est_basis,
                  c.est_units_total, c.est_units_located,
                  src.url AS source_url, src.title AS source_title,
                  src.publisher AS source_publisher, src.publish_year AS source_year_src,
                  src.local_path AS source_local_path, src.kind AS source_kind
           FROM catchment c
           LEFT JOIN source src ON src.id = c.source_id
           WHERE c.school_id = :i AND c.year = :y
             AND c.geom_kind IN ('official_four_side','official_trace','official',
                                 'units_estimate','circle_estimate')
           ORDER BY FIELD(c.geom_kind,'official_four_side','official','official_trace',
                          'units_estimate','circle_estimate'), c.id DESC
           LIMIT 1""",
        {"i": school_id, "y": YEAR})

    if not row:
        return {"school": brief, "block": None,
                "notice": f"该校暂无 {YEAR} 公示划片资料（待核）", "status": "no_block"}

    poly = _parse_poly(row["geometry_json"])
    note = row["note"] or ""
    if poly is not None:
        # 库里存 WGS84（可审计），对前端统一给 GCJ-02（与 _catchment_blocks 同一套转换）
        poly = [list(wgs84_to_gcj02(x, y)) for x, y in poly]
    else:
        note = (note + "；" if note else "") + "该校缺坐标，估算范围未就绪（待核）"

    kind_raw = (row["geom_kind"] or "").strip()
    level, level_detail = LEVEL_BY_KIND.get(kind_raw, ("", kind_raw))
    kind = "official" if kind_raw in OFFICIAL_KINDS else (
        "estimate" if kind_raw in ESTIMATE_KINDS else "textonly")
    if kind == "estimate":
        note = (note + "；" if note else "") + ESTIMATE_NOTICE

    block = {
        "block_id": f"c{row['id']}",
        "year": row["year"],
        "source_year": row.get("source_year"),
        "kind": kind,
        "geom_kind": kind_raw,
        "level": level,
        "level_detail": level_detail,
        "estimated": kind == "estimate",
        "rule_text": row["rule_text"] or "",
        "poly": poly,
        "radius_m": row.get("est_radius_m") if kind == "estimate" else None,
        "basis": row.get("est_basis") or "",
        "units_total": row.get("est_units_total"),
        "units_located": row.get("est_units_located"),
        "source_url": row["source_url"],
        "source_title": row.get("source_title"),
        "source_publisher": row.get("source_publisher"),
        "source_publish_year": row.get("source_year_src"),
        "source_kind": row.get("source_kind"),
        "source_raw_id": row["source_id"] if row.get("source_local_path") else None,
        "note": note,
        "area_km2": _poly_area_km2(poly) if poly else None,
    }
    notice = None
    if kind == "estimate":
        notice = ESTIMATE_NOTICE
    return {"school": brief, "block": block, "notice": notice, "status": "ok"}


# ---------------------------------------------------------------- 红绿落点

def at_test(lng: float, lat: float, school_ids: list[int] | None = None,
            city_name: str | None = None) -> dict:
    """红绿落点测试（v1.2.2 四态）：作用域为已选学校的块；未选学校时退化为全部块。

    - verdict=in      ：落在 A/B 级官方块内（绿）
    - verdict=estimate：只落在 C/D 级估算面/估算圆内（黄，不是"确定在片"）
    - verdict=out     ：都不在（红）
    - 缺坐标学校数在 missing_coords 里（灰）
    """
    blocks = list_blocks(city_name, school_ids=school_ids) if city_name else \
        _catchment_blocks(None, school_ids, None) + _candidate_blocks(None)

    scope = "selected" if school_ids else "all"
    inside: list[dict] = []
    official_hits = estimate_hits = 0
    pending_any = False
    for b in blocks:
        if point_in_polygon(lng, lat, b["poly"]):
            inside.append({
                "block_id": b["block_id"],
                "school_id": b["school_id"],
                "school_name": b["school_name"],
                "kind": b["kind"],
                "level": b.get("level"),
                "estimated": bool(b.get("estimated")),
                "confidence": b["confidence"],
                "pending": b["pending"],
            })
            if b["pending"]:
                pending_any = True
            if b["kind"] == "official":
                official_hits += 1
            elif b["kind"] == "estimate":
                estimate_hits += 1

    if official_hits:
        verdict = "in"
    elif estimate_hits:
        verdict = "estimate"
    else:
        verdict = "out"

    city_row = db.one("SELECT id FROM city WHERE name=:n", {"n": city_name}) if city_name else None
    miss_sql = "SELECT COUNT(*) AS n FROM school WHERE level='primary' AND (lng IS NULL OR lat IS NULL)"
    miss_params: dict[str, Any] = {}
    if city_row:
        miss_sql += " AND city_id=:c"
        miss_params["c"] = city_row["id"]
    missing = db.one(miss_sql, miss_params) or {"n": 0}

    return {
        "verdict": verdict,
        "inside": inside,
        "scope": scope,
        "counts": {"in": official_hits, "estimate": estimate_hits,
                   "out": 0 if inside else 1, "unknown": int(missing["n"] or 0)},
        "official_hits": official_hits,
        "estimate_hits": estimate_hits,
        "missing_coords": int(missing["n"] or 0),
        "disclaimer_ids": DISCLAIMER_IDS,
        "pending_any": pending_any,
    }
