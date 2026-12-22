# -*- coding: utf-8 -*-
"""四级出图估算汇总（ADR-015 / F12.3 / F12.7 / F12.8）。

口径：
  A four_side   ：复用 four_side_result.json 中 status in (ok, minor) 且未被
                  human_review 判“不通过”的公示四至围合块；
  B trace       ：公示示意图描点（本轮无可用描点数据，留空，不编造）；
  C units_estimate：清单住宅点集 90% 分位最小覆盖圆 +150m 缓冲（300m~3km），
                  或部分边界按原文方位延长求交补闭合面（partial_boundary）；
  D circle_estimate：完全无资料 → 同区 A/B 等面积圆半径中位数（无则全城，兜底 1200m），
                  >3km 视为异常，只打点不上圆。

输出：
  data/reports/scope_levels.json
  data/reports/level_stats.csv
  data/reports/scope_levels_report.md

用法：py -3 scripts/estimate_scope.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))

from four_side_geo import Roads, build_partial, norm, pj, to_wgs_ring  # noqa: E402
from app import db, config  # noqa: E402
from app.services.coord import gcj02_to_wgs84  # noqa: E402
from shapely.geometry import Point, Polygon, box  # noqa: E402

CORPUS = ROOT / "data" / "corpus"
OSM = ROOT / "data" / "osm" / "zz_roads.json"
DISTRICTS = ROOT / "data" / "geo" / "districts.json"
COORDS = ROOT / "data" / "geo" / "school_coords.json"
RESULT = ROOT / "data" / "reports" / "four_side_result.json"
REVIEW = ROOT / "data" / "reports" / "human_review.json"
OUT_JSON = ROOT / "data" / "reports" / "scope_levels.json"
OUT_CSV = ROOT / "data" / "reports" / "level_stats.csv"
OUT_MD = ROOT / "data" / "reports" / "scope_levels_report.md"

DISTRICTS_ORDER = ["金水区", "中原区", "二七区", "管城回族区", "惠济区", "郑东新区"]

R_MIN_M, R_MAX_M = 300.0, 3000.0
BUFFER_M = 150.0
FALLBACK_R_M = 1200.0
POI_MAX_DIST_M = 8000.0

# 含以下词的条目是报名口径散文，不是楼院名，不参与取点
PROSE_RE = re.compile(r"子女|户籍生|随迁|报名点|符合条件|进城务工|常住人口|居民子女|村民子女|招生范围|辖区内|适龄儿童")
UNIT_SPLIT = re.compile(r"[、，,；;]")
PAREN_NOTE = re.compile(r"[（(].*?[)）]")


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def circle_ring(lng: float, lat: float, r_m: float, seg: int = 16) -> list[list[float]]:
    """以 (lng,lat) 为心、r_m 为半径的估算闭合环（WGS84），首尾相同。"""
    ring: list[list[float]] = []
    for i in range(seg + 1):
        ang = 2 * math.pi * i / seg
        dy = r_m * math.cos(ang)
        dx = r_m * math.sin(ang)
        dlat = dy / 111320.0
        dlng = dx / (111320.0 * math.cos(math.radians(lat)))
        ring.append([round(lng + dlng, 6), round(lat + dlat, 6)])
    return ring


def eq_radius_m(area_km2: float) -> float:
    """等面积圆半径：r = sqrt(面积/π)。"""
    return math.sqrt(max(area_km2, 0.0) * 1e6 / math.pi)


def clean_units(units: list[str]) -> list[str]:
    """从公示 units 条目里拆出楼院/小区名；剔除报名口径散文。"""
    names: list[str] = []
    for u in units or []:
        u = re.sub(r"\s+", "", u or "")
        if not u:
            continue
        if "：" in u:
            u = u.split("：", 1)[1]
        elif ":" in u:
            u = u.split(":", 1)[1]
        for part in UNIT_SPLIT.split(u):
            part = PAREN_NOTE.sub("", part).strip("（）() /")
            if len(part) < 2 or PROSE_RE.search(part):
                continue
            names.append(part)
    # 去重保序
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


# --------------------------------------------------------------------------- #
# 高德 POI 缓存（provider_cache 表，不改动表结构）
# --------------------------------------------------------------------------- #
def cache_key(keywords: str) -> str:
    return hashlib.sha1(("amap|place/text|" + keywords).encode("utf-8")).hexdigest()


def load_cache() -> dict[str, dict]:
    rows = db.query("SELECT cache_key, payload_json FROM provider_cache WHERE endpoint='place/text'")
    out: dict[str, dict] = {}
    for r in rows:
        try:
            out[r["cache_key"]] = json.loads(r["payload_json"])
        except Exception:  # noqa: BLE001
            continue
    return out


def save_cache(key: str, payload: dict) -> None:
    db.execute(
        "INSERT INTO provider_cache (cache_key, provider, endpoint, payload_json, created_at, expires_at) "
        "VALUES (:k, 'amap', 'place/text', :p, NOW(), DATE_ADD(NOW(), INTERVAL 30 DAY)) "
        "ON DUPLICATE KEY UPDATE payload_json=:p",
        {"k": key, "p": json.dumps(payload, ensure_ascii=False)},
    )


def resolve_unit(keywords: str, school_gcj: tuple[float, float], cache: dict[str, dict]) -> dict | None:
    """取一个楼院名的 POI；返回 {lng,lat,name}（GCJ-02），查不到返回 None。"""
    ck = cache_key(keywords)
    payload = cache.get(ck)
    if payload is None:
        import requests
        resp = requests.get(
            "https://restapi.amap.com/v3/place/text",
            params={"keywords": keywords, "city": "郑州", "types": "120300|120000",
                    "offset": 5, "key": config.get("AMAP_WEB_KEY")},
            timeout=10,
        )
        payload = resp.json()
        cache[ck] = payload
        save_cache(ck, payload)
        time.sleep(0.4)  # 防 CUQPS_HAS_EXCEEDED_THE_LIMIT
    if str(payload.get("infocode")) != "10000":
        return None
    pois = payload.get("pois") or []
    sx, sy = school_gcj
    best = None
    for p in pois:
        loc = (p.get("location") or "").split(",")
        if len(loc) != 2:
            continue
        try:
            lng, lat = float(loc[0]), float(loc[1])
        except ValueError:
            continue
        d = haversine_m(sx, sy, lng, lat)
        if d > POI_MAX_DIST_M:
            continue
        name = p.get("name") or ""
        # 名称包含关系加分，距离就近
        score = (1 if keywords in name or name in keywords else 0, -d)
        if best is None or score > best[0]:
            best = (score, {"lng": lng, "lat": lat, "name": name})
    return best[1] if best else None


# --------------------------------------------------------------------------- #
# 数据装载
# --------------------------------------------------------------------------- #
def load_corpus() -> dict[str, dict]:
    """key = 区|规范化全称 → school 记录（含 items、source）。"""
    out: dict[str, dict] = {}
    for fp in sorted(CORPUS.glob("*.json")):
        if fp.stem.startswith("_"):
            continue
        data = json.loads(fp.read_text(encoding="utf-8"))
        district = data.get("district") or fp.stem
        for s in data.get("schools", []):
            key = f"{district}|{norm(s['name'])}"
            out[key] = s
    return out


def build_core_idx(corpus: dict[str, dict]) -> dict[str, dict]:
    """区|去「郑州市」前缀核心名 → 记录（仅该区内唯一时建），
    用于吸收 coords 里「管城回族区五里堡小学」这类缺前缀的变体。"""
    bucket: dict[str, list[dict]] = {}
    for key, s in corpus.items():
        district, _ = key.split("|", 1)
        bucket.setdefault(f"{district}|{_core_name(s['name'])}", []).append(s)
    return {k: v[0] for k, v in bucket.items() if len(v) == 1}


def corpus_lookup(corpus: dict[str, dict], core_idx: dict[str, dict],
                  district: str, name: str) -> dict:
    k = f"{district}|{norm(name)}"
    if k in corpus:
        return corpus[k]
    return core_idx.get(f"{district}|{_core_name(name)}") or {}


def load_human_reject() -> set[tuple[str, str]]:
    if not REVIEW.exists():
        return set()
    data = json.loads(REVIEW.read_text(encoding="utf-8"))
    reject = set()
    for v in data.get("verdicts", []):
        if v.get("verdict") == "不通过":
            reject.add((v["district"], norm(v["school"])))
    return reject


def _core_name(name: str) -> str:
    n = norm(name).replace("（", "(").replace("）", ")")
    return re.sub(r"^郑州市", "", n)


def load_a_blocks() -> tuple[dict[str, dict], dict[str, dict]]:
    """A 级块：four_side_result 中 ok/minor，排除人工复核不通过。

    返回 (by_key, core_idx)：core_idx 按“区+去前缀核心名”建索引，吸收 coords
    里的同校别名变体（如「郑东新区蒲公英小学」/「郑州市郑东新区蒲公英小学」）。
    """
    data = json.loads(RESULT.read_text(encoding="utf-8"))
    reject = load_human_reject()
    by_key: dict[str, dict] = {}
    core_idx: dict[str, dict] = {}
    for r in data["results"]:
        if r["status"] not in ("ok", "minor"):
            continue
        if (r["district"], norm(r["name"])) in reject:
            continue
        by_key.setdefault(r["key"], r)
        core_idx.setdefault(f"{r['district']}|{_core_name(r['name'])}", r)
    return by_key, core_idx


def lookup_a(by_key: dict[str, dict], core_idx: dict[str, dict],
             district: str, name: str) -> tuple[dict | None, str]:
    if f"{district}|{norm(name)}" in by_key:
        return by_key[f"{district}|{norm(name)}"], "exact"
    if f"{district}|{_core_name(name)}" in core_idx:
        return core_idx[f"{district}|{_core_name(name)}"], "alias"
    return None, ""


def build_containers(roads: Roads) -> dict[str, Polygon]:
    districts = json.loads(DISTRICTS.read_text(encoding="utf-8")) if DISTRICTS.exists() else {}
    containers: dict[str, Polygon] = {}
    for district, d in districts.items():
        rings = d.get("rings") or []
        if rings:
            largest = max((Polygon(r) for r in rings), key=lambda p: p.area)
            containers[district] = Polygon([pj(x, y) for x, y in largest.exterior.coords])
        else:
            b = d.get("bbox") or [113.55, 34.60, 114.05, 34.95]
            containers[district] = box(*pj(b[0], b[1]), *pj(b[2], b[3]))
    return containers


# --------------------------------------------------------------------------- #
# 分级主流程
# --------------------------------------------------------------------------- #
def cover_circle(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
    """90% 分位最小覆盖圆：去掉最远 10% 离群点，返回 (半径m, 中心lng, 中心lat)。"""
    n = len(pts)
    cx = sum(p[0] for p in pts) / n
    cy = sum(p[1] for p in pts) / n
    ordered = sorted(pts, key=lambda p: haversine_m(cx, cy, p[0], p[1]))
    keep = ordered[: max(1, math.ceil(n * 0.9))]
    cx = sum(p[0] for p in keep) / len(keep)
    cy = sum(p[1] for p in keep) / len(keep)
    r = max(haversine_m(cx, cy, p[0], p[1]) for p in keep)
    return r, cx, cy


def main() -> int:
    roads = Roads(OSM)
    containers = build_containers(roads)
    coords = json.loads(COORDS.read_text(encoding="utf-8"))
    corpus = load_corpus()
    corpus_core = build_core_idx(corpus)
    by_key, core_idx = load_a_blocks()
    cache = load_cache()

    # 区/全城 A/B 等面积圆半径中位数（B 本轮为空，仅 A）
    district_radii: dict[str, list[float]] = {d: [] for d in DISTRICTS_ORDER}
    for r in by_key.values():
        if r.get("area_km2"):
            district_radii.setdefault(r["district"], []).append(eq_radius_m(r["area_km2"]))
    all_radii = [x for v in district_radii.values() for x in v]

    def district_fallback_radius(district: str) -> tuple[float, str]:
        rs = district_radii.get(district) or []
        if rs:
            rs = sorted(rs)
            med = rs[len(rs) // 2]
            return med, f"同区 {len(rs)} 所 A 级块等面积圆半径中位数"
        if all_radii:
            rs = sorted(all_radii)
            med = rs[len(rs) // 2]
            return med, f"全城 {len(rs)} 所 A 级块等面积圆半径中位数（本区无 A/B）"
        return FALLBACK_R_M, "无 A/B 参照，兜底 1200m"

    # 汇总计数与遗留清单
    levels: list[dict] = []
    stat: dict[str, dict[str, int]] = {d: {"A": 0, "B": 0, "C": 0, "D": 0, "none": 0}
                                       for d in DISTRICTS_ORDER}
    unlocated_units = 0
    cap_schools: list[str] = []
    missing_schools: list[str] = []
    partial_used = 0

    def add_entry(entry: dict) -> None:
        levels.append(entry)
        stat[entry["district"]][entry["level"]] += 1

    # 先放 coords 里的学校；再补 corpus 有、coords 无的学校
    # 去重口径用「区 + 去郑州市前缀核心名」：语料里的全称与 coords 里的简称是同一所学校，
    # 否则会把 133 条变体当成新校写进 school 表（v1.5 踩过的坑）。
    universe: list[tuple[str, str, dict]] = []
    seen = set()
    seen_core = set()
    for key, pt in coords.items():
        district, name = key.split("|", 1)
        seen.add(key)
        seen_core.add(f"{district}|{_core_name(name)}")
        universe.append((district, name, pt))
    for key, s in corpus.items():
        district, name = key.split("|", 1)
        ck = f"{district}|{_core_name(name)}"
        if key in seen or ck in seen_core:
            continue
        seen.add(key)
        seen_core.add(ck)
        universe.append((district, name, {"status": "missing", "lng": None, "lat": None}))

    for district, name, pt in universe:
        key = f"{district}|{norm(name)}"
        src = corpus_lookup(corpus, corpus_core, district, name)
        items = src.get("items") or []
        src_meta = src.get("source") or {}
        source_url = src_meta.get("url") or ""
        rule_text = "\n".join((it.get("raw_text") or "").strip()
                              for it in items if (it.get("raw_text") or "").strip())
        year_tag = "2026 公示" if src.get("year_2026") else "2025 公示（2026 未取得原文，沿用对照）"

        # ---- 无坐标：保留清单，标缺坐标·待核，不估算 ----
        if pt.get("status") != "ok":
            missing_schools.append(f"{district}|{name}")
            add_entry({
                "key": key, "district": district, "school": name,
                "level": "none", "geom_kind": None, "level_detail": None,
                "geometry_wgs84": None, "radius_m": None, "area_km2": None,
                "basis": "无校点，未参与估算", "units_total": 0, "units_located": 0,
                "units_unlocated": 0, "source_url": source_url, "note": "缺坐标·待核",
            })
            continue

        sx, sy = float(pt["lng"]), float(pt["lat"])
        spt = Point(*pj(*gcj02_to_wgs84(sx, sy)))

        # ---- 清单住宅点落地（A 块同样回填清单计数，但几何以四至为准） ----
        units_clean: list[str] = []
        for it in items:
            units_clean.extend(clean_units(it.get("units")))
        units_clean = list(dict.fromkeys(units_clean))
        located: list[dict] = []
        for u in units_clean:
            poi = resolve_unit(u, (sx, sy), cache)
            if poi is not None:
                located.append(poi)
        units_total = len(units_clean)
        units_located = len(located)
        units_unlocated = units_total - units_located
        unlocated_units += units_unlocated

        # ---- A：公示四至围合 ----
        a, match_by = lookup_a(by_key, core_idx, district, name)
        if a is not None:
            ring = a.get("geometry_wgs84")
            flags = list(a.get("review_flags") or [])
            if match_by == "alias":
                flags.append("同校别名变体，几何复用对应公示块")
            note = "；".join(flags)
            add_entry({
                "key": key, "district": district, "school": name,
                "level": "A", "geom_kind": "official_four_side", "level_detail": "four_side",
                "geometry_wgs84": ring, "radius_m": round(eq_radius_m(a["area_km2"]), 1),
                "area_km2": a["area_km2"],
                "basis": f"{year_tag} 四至围合（four_side_result 状态 ok/minor，未被人工复核否决）",
                "units_total": units_total, "units_located": units_located,
                "units_unlocated": units_unlocated,
                "source_url": source_url, "note": note,
                "rule_text": rule_text, "source_meta": src_meta if src.get("year_2026") else None,
            })
            continue

        # ---- 部分边界外推（有四至节点但围合不完整） ----
        partial = None
        for it in items:
            if not any(it.get(s) for s in ("west", "east", "south", "north")):
                continue
            poly, reason = build_partial(roads, containers[district], spt, it)
            if poly is not None:
                partial = (poly, reason)
                break

        # ---- C：清单 ≥3 点 → 覆盖圆；否则部分边界 ----
        if units_located >= 3:
            wgs = [gcj02_to_wgs84(p["lng"], p["lat"]) for p in located]
            r0, cx, cy = cover_circle(wgs)
            r = min(max(r0 + BUFFER_M, R_MIN_M), R_MAX_M)
            if r >= R_MAX_M:
                cap_schools.append(f"{district}|{name}（清单拟合触顶 3km）")
            ring = circle_ring(cx, cy, r)
            area = math.pi * (r / 1000.0) ** 2
            add_entry({
                "key": key, "district": district, "school": name,
                "level": "C", "geom_kind": "units_estimate", "level_detail": "units",
                "geometry_wgs84": ring, "radius_m": round(r, 1), "area_km2": round(area, 3),
                "basis": f"公示小区清单 {units_total} 个，定位 {units_located} 个，覆盖半径 {r:.0f}m",
                "units_total": units_total, "units_located": units_located,
                "units_unlocated": units_unlocated, "source_url": source_url,
                "rule_text": rule_text, "source_meta": src_meta if src.get("year_2026") else None,
                "note": "清单拟合估算面，非官方划片边界",
            })
            continue

        if partial is not None:
            poly, reason = partial
            ring = to_wgs_ring(poly.exterior.coords)
            area_km2 = round(poly.area / 1e6, 3)
            partial_used += 1
            add_entry({
                "key": key, "district": district, "school": name,
                "level": "C", "geom_kind": "units_estimate", "level_detail": "partial_boundary",
                "geometry_wgs84": ring, "radius_m": round(eq_radius_m(area_km2), 1),
                "area_km2": area_km2,
                "basis": f"部分边界可匹配，按原文方位延长求交补闭合面（{reason}）",
                "units_total": units_total, "units_located": units_located,
                "units_unlocated": units_unlocated, "source_url": source_url,
                "rule_text": rule_text, "source_meta": src_meta if src.get("year_2026") else None,
                "note": "部分边界+外推估算面，非官方划片边界",
            })
            continue

        # ---- D：完全无资料 → 估算圆 ----
        med, med_basis = district_fallback_radius(district)
        if med > R_MAX_M:
            cap_schools.append(f"{district}|{name}")
            add_entry({
                "key": key, "district": district, "school": name,
                "level": "D", "geom_kind": "circle_estimate", "level_detail": "circle",
                "geometry_wgs84": None, "radius_m": None, "area_km2": None,
                "basis": f"无公示四至/清单；{med_basis}，半径 {med:.0f}m 触顶 3km，只打点不上圆",
                "units_total": units_total, "units_located": units_located,
                "units_unlocated": units_unlocated, "source_url": source_url,
                "rule_text": rule_text, "source_meta": src_meta if src.get("year_2026") else None,
                "note": "估算半径触顶 3km，校点或资料异常，仅打点",
            })
            continue

        # D 以校点为心；校点为 GCJ-02，先转 WGS84 再画估算圆
        wx, wy = gcj02_to_wgs84(sx, sy)
        ring = circle_ring(wx, wy, med)
        area = math.pi * (med / 1000.0) ** 2
        add_entry({
            "key": key, "district": district, "school": name,
            "level": "D", "geom_kind": "circle_estimate", "level_detail": "circle",
            "geometry_wgs84": ring, "radius_m": round(med, 1), "area_km2": round(area, 3),
            "basis": f"无公示四至/清单；{med_basis}，半径 {med:.0f}m",
            "units_total": units_total, "units_located": units_located,
            "units_unlocated": units_unlocated, "source_url": source_url,
                "rule_text": rule_text, "source_meta": src_meta if src.get("year_2026") else None,
            "note": "无资料估算圆，非官方划片范围",
        })

    # ---- 写出 JSON ----
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(
        {"generated_by": "estimate_scope.py", "city": "郑州", "year": 2026, "levels": levels},
        ensure_ascii=False, indent=1), encoding="utf-8")

    write_csv(levels, stat)
    write_report(levels, stat, unlocated_units, cap_schools, missing_schools, partial_used)

    # 控制台自检
    total = len(levels)
    ok_n = sum(1 for e in levels if e["level"] != "none")
    print(f"学校条目 {total}（有坐标 {ok_n}，缺坐标 {len(missing_schools)}）")
    for d in DISTRICTS_ORDER:
        print(f"  {d}: {stat[d]}")
    print(f"清单未定位楼院 {unlocated_units} 个；触顶 3km {len(cap_schools)} 所；部分边界外推 {partial_used} 所")
    return 0


# --------------------------------------------------------------------------- #
# CSV / 报告
# --------------------------------------------------------------------------- #
def write_csv(levels: list[dict], stat: dict[str, dict[str, int]]) -> None:
    fields = ["区", "学校全称", "等级", "level_detail", "半径m", "面积km2", "依据", "来源URL", "校点状态"]
    rows: list[list] = []
    # 总计行
    tot = {"A": 0, "B": 0, "C": 0, "D": 0, "none": 0}
    for d in stat:
        for k in tot:
            tot[k] += stat[d][k]
    rows.append(["总计", "六区合计", "", "", "", "",
                 f"A={tot['A']} B={tot['B']} C={tot['C']} D={tot['D']} 缺坐标={tot['none']}", "", ""])
    # 分区小计
    for d in DISTRICTS_ORDER:
        c = stat[d]
        rows.append([d, "小计", "", "", "", "",
                     f"A={c['A']} B={c['B']} C={c['C']} D={c['D']} 缺坐标={c['none']}", "", ""])
    # 明细
    for e in levels:
        rows.append([
            e["district"], e["school"], e["level"], e["level_detail"] or "",
            e["radius_m"] if e["radius_m"] is not None else "",
            e["area_km2"] if e["area_km2"] is not None else "",
            e["basis"], e["source_url"],
            "ok" if e["level"] != "none" else "missing",
        ])
    with OUT_CSV.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(fields)
        w.writerows(rows)


def write_report(levels: list[dict], stat: dict[str, dict[str, int]],
                 unlocated: int, cap: list[str], missing: list[str], partial_used: int) -> None:
    lines: list[str] = []
    final = {e["key"]: e for e in levels}
    res = json.loads(RESULT.read_text(encoding="utf-8"))["results"]

    def reason_of(r: dict) -> str:
        return r.get("reason") or "；".join(r.get("review_flags") or [])

    multi = [r for r in res if r["status"] == "multi_block"]
    major = [r for r in res if r["status"] == "major"]
    # 多块 origin：当前 multi + 主片区校验失败转 major（flag 含“拆条后围合”）
    multi_origin = multi + [r for r in major if "拆条后围合" in reason_of(r)]

    lines += ["# 郑州六区小学 2026 四级出图汇总报告", "",
              "> 口径：A 公示四至围合 / B 示意图描点 / C 清单估算或部分边界外推 / D 无资料估算圆。",
              "> C/D 一律虚线低填充、标“估算”，不参与“在片（绿）”判定（ADR-015、F12.8）。", ""]

    # ① 分级数量表
    lines += ["## ① 各区 A/B/C/D 数量", "",
              "| 区 | A 四至 | B 描点 | C 清单/部分边界 | D 估算圆 | 合计 |",
              "| --- | --- | --- | --- | --- | --- |"]
    tot = {"A": 0, "B": 0, "C": 0, "D": 0}
    for d in DISTRICTS_ORDER:
        c = stat[d]
        for k in tot:
            tot[k] += c[k]
        lines.append(f"| {d} | {c['A']} | {c['B']} | {c['C']} | {c['D']} | "
                     f"{c['A']+c['B']+c['C']+c['D']} |")
    lines.append(f"| **总计** | **{tot['A']}** | **{tot['B']}** | **{tot['C']}** | **{tot['D']}** | "
                 f"**{sum(tot.values())}** |")
    alias_n = sum(1 for e in levels if "别名变体" in (e["note"] or ""))
    lines.append("")
    lines.append(f"> 注：A 级 {tot['A']} 条记录对应 **{tot['A'] - alias_n}** 个公示四至块；"
                 f"另 {alias_n} 条为同校别名变体，几何复用对应公示块。")
    lines.append("")

    # ② 三堆补救结果
    lines += ["## ② 三堆补救结果", ""]
    rescued = [e for e in levels if "拆条后围合" in (e["note"] or "")]
    lines += [f"### 堆 1：多块并集拆条（原 {len(multi_origin) + len(rescued)} 条）", "",
              f"- 拆条成功、主片区围合并过校验升级 A：**{len(rescued)}** 所",
              "  - " + ("；".join(f"{e['district']}{e['school']}" for e in rescued) or "无"),
              f"- 拆不开 / 主片区围合失败，落入 C（部分边界外推）或 D：**{len(multi_origin)}** 所", ""]
    if multi_origin:
        lines += ["| 区 | 学校 | 主片区卡点 | 最终等级 |", "| --- | --- | --- | --- |"]
        for r in multi_origin:
            fe = final.get(r["key"])
            lines.append(f"| {r['district']} | {r['name']} | "
                         f"{reason_of(r).replace('|', '/')[:70]} | {fe['level'] if fe else '?'} |")
        lines.append("")

    # 堆 2：别名 / 归一化重跑
    lines += ["### 堆 2：缺路名 / 边界路过远（别名与归一化后重跑）", "",
              "- 引擎增量：别名（旧名/铁路/河道映射）、复合边界名拆分、归一化（去“路/街/大道/大街”"
              "及方位后缀）；全量重跑前后对比：",
              "  - 改前：ok 18 / minor 9 / major 38 / textonly 76 / multi_block 8 / no_geo 14（A=27）；",
              "  - 改后：ok 18 / minor 11 / major 40 / textonly 76 / multi_block 4 / no_geo 14，"
              "剔除人工复核否决 1 所后 **28 个公示块**；既有 27 块几何与面积零变化；",
              f"- 仍无法围合（OSM 缺路名或边界离校过远）：**{len(major)}** 条 major，"
              f"另多块未拆开 **{len(multi)}** 条，均落入 C/D。", ""]
    if major:
        lines += ["| 区 | 学校 | 卡点 |", "| --- | --- | --- |"]
        for r in major:
            reason = reason_of(r).replace("|", "/")[:80]
            lines.append(f"| {r['district']} | {r['name']} | {reason} |")
        lines.append("")

    # 堆 3：楼院清单 / 示意图
    c_units = [e for e in levels if e["level"] == "C" and e["level_detail"] == "units"]
    c_partial = [e for e in levels if e["level"] == "C" and e["level_detail"] == "partial_boundary"]
    d_schools = [e for e in levels if e["level"] == "D"]
    lines += ["### 堆 3：楼院清单 / 示意图 / 其余无块学校", "",
              f"- C 清单估算（≥3 个住宅点落地）：**{len(c_units)}** 所；",
              f"- C 部分边界+外推：**{len(c_partial)}** 所；",
              f"- D 无资料估算圆：**{len(d_schools)}** 所。", ""]

    # ③ 遗留问题
    lines += ["## ③ 遗留问题", "",
              f"- 清单中查不到点的楼院（units_unlocated 合计）：**{unlocated}** 个；",
              f"- 半径触顶 3km 的学校：**{len(cap)}** 所（D 级只打点不上圆；C 级清单拟合圆按 3km 封顶）"
              + ("（" + "；".join(cap) + "）" if cap else "；"),
              f"- 仍无坐标、保留清单待核的学校：**{len(missing)}** 所"
              + ("（" + "；".join(missing[:20]) + ("…" if len(missing) > 20 else "") + "）" if missing else "；"),
              "- B 级（公示示意图描点）：本轮无可用描点数据，留空未编造；后续拿到示意图逐点描点后可补 B。", ""]

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
