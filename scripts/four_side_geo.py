# -*- coding: utf-8 -*-
"""四至文字 → 划片面（v1.2 核心，ADR-013）"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import linemerge, polygonize, split, unary_union

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.coord import gcj02_to_wgs84  # noqa: E402

OSM = ROOT / "data" / "osm" / "zz_roads.json"
DISTRICTS = ROOT / "data" / "geo" / "districts.json"
COORDS = ROOT / "data" / "geo" / "school_coords.json"
CORPUS = ROOT / "data" / "corpus"
OUT_JSON = ROOT / "data" / "reports" / "four_side_result.json"
OUT_CSV = ROOT / "data" / "reports" / "four_side_failed.csv"

TO_P = Transformer.from_crs("EPSG:4326", "EPSG:4547", always_xy=True)
TO_W = Transformer.from_crs("EPSG:4547", "EPSG:4326", always_xy=True)

DIR_CN = {"east": "东", "west": "西", "south": "南", "north": "北"}
DIR_AZ = {"east": 90.0, "north": 0.0, "west": 270.0, "south": 180.0}
CN2DIR = {"以东": "east", "以西": "west", "以南": "south", "以北": "north"}

AREA_MIN, AREA_MAX = 0.03, 40.0
SIDE_SHARE_MIN = 0.90      # 块至少 90% 面积必须落在原文所说的那一侧
EDGE_SHARE_MIN = 0.05      # 一条边界至少占块周长 5%，才算真的参与围合
EXTEND_M = 30000
MAX_ROAD_DIST = 6000

ALIAS = {
    # 旧名 / 别号 → OSM 标准名（仅做归一化映射，不改写公示原文）
    "熊耳河": "熊儿河", "郑花路": "花园路",
    "陇海铁路": "陇海线", "陇海线": "陇海线",
    "京广铁路": "京广线", "铁路": "京广线",
    "高铁线": "京广高速线", "高铁": "京广高速线",
    "京广路南路": "京广南路",
    # 2026 公众号原文里的河道/路段俗称（OSM 只有正式名）
    "十八里河河道": "十八里河", "十八里河（河道）": "十八里河",
    "魏河": "魏河北路", "商城遗址": "商城路",
}

DIRS = "东西南北中"
ROAD_SUF = ("快速路", "高架路", "大道", "大街", "公路", "高速",
            "南路", "北路", "东路", "西路", "路", "街")
RAIL_SUF = ("联络线", "支线", "铁路", "线")
WATER_SUF = ("总干渠", "干渠", "运河", "河", "渠", "沟")

# 复合边界名切分符：如“西陈庄前街/自由路”“金水河及西太康路”“龙源东六街、龙湖中环路”
COMB_SPLIT = re.compile(r"[/、及和\-—~]")
PAREN_NOTE = re.compile(r"[（(].*?[)）]")


def split_side_names(qname: str) -> list[str]:
    """把复合边界名拆成候选名；括号注释去掉（如“财院街(冠云路)”→ 财院街/冠云路）。"""
    q = norm(qname)
    out: list[str] = []
    for part in COMB_SPLIT.split(q):
        part = PAREN_NOTE.sub("", part).strip("()（） ")
        part = re.sub(r"\s+", "", part)
        if len(part) >= 2:
            out.append(part)
    return out or [q]


def norm(s: str) -> str:
    s = (s or "").strip().replace(" ", "").replace("　", "")
    return s.replace("（", "(").replace("）", ")")


def category_of(name: str, kind: str) -> str:
    if kind == "railway":
        return "rail"
    if kind == "waterway":
        return "water"
    if name.endswith(("快速路", "高架路")):
        return "rapid"
    return "road"


def core_of(name: str, cat: str) -> str:
    n = norm(name)
    sufs = {"road": ROAD_SUF, "rapid": ("快速路", "高架路"),
            "rail": RAIL_SUF, "water": WATER_SUF}[cat]
    changed = True
    while changed:
        changed = False
        for suf in sufs:
            if n.endswith(suf) and len(n) > len(suf) + 1:
                n = n[: -len(suf)]
                changed = True
                break
    while len(n) > 2 and n[-1] in DIRS:
        n = n[:-1]
    return n


def pj(lng: float, lat: float) -> tuple[float, float]:
    return TO_P.transform(lng, lat)


def to_wgs_ring(ring_proj) -> list[list[float]]:
    out = []
    for x, y in ring_proj:
        lng, lat = TO_W.transform(x, y)
        out.append([round(lng, 6), round(lat, 6)])
    return out


def az_diff(a: float, b: float) -> float:
    d = abs((a - b) % 360.0)
    return min(d, 360.0 - d)


def azimuth(dx: float, dy: float) -> float:
    return (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0


DIR_RE = re.compile("以东|以西|以南|以北")


def text_sides(raw: str) -> list[tuple[str, str]]:
    """从公示原文抠 (路名, 方位)：以每个方位词为锚点向左回溯路名，
    遇到标点/上一个方位词/“及其”就截断，避免"经八路以东经五路以西"被并成一个名字。"""
    raw = norm(raw)
    out: list[tuple[str, str]] = []
    for m in DIR_RE.finditer(raw):
        seg = raw[: m.start()]
        cut = 0
        for sep in ("，", ",", "、", "；", ";", "。", "：", ":", "（", "）", "(",
                    ")", "以东", "以西", "以南", "以北", "及其", "另含", "不含"):
            j = seg.rfind(sep)
            if j >= 0:
                cut = max(cut, j + len(sep))
        name = seg[cut:]
        name = re.split("向南|向北|向东|向西|延伸|延线|属于|东侧|西侧|南侧|北侧", name)[0]
        name = name.strip()
        if 2 <= len(name) <= 14:
            out.append((name, CN2DIR[m.group()]))
    return out


class Roads:
    def __init__(self, path: Path):
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.ways: dict[str, list[list[list[float]]]] = {}
        self.meta: dict[str, tuple[str, str]] = {}
        for w in raw:
            n = norm(w["name"])
            cat = category_of(n, w["kind"])
            self.ways.setdefault(n, []).append(w["pts"])
            self.meta[n] = (cat, core_of(n, cat))

    def candidate_names(self, query: str) -> list[str]:
        q = norm(query)
        if not q:
            return []
        if any(k in q for k in ("铁路", "线", "高铁")):
            cat = "rail"
        elif q.endswith(("河", "渠", "沟", "运河")):
            cat = "water"
        elif q.endswith(("快速路", "高架路")):
            cat = "rapid"
        else:
            cat = "road"
        qcore = core_of(q, cat)

        out: list[str] = []
        if q in self.ways:
            out.append(q)
        if q in ALIAS and ALIAS[q] in self.ways:
            out.append(ALIAS[q])
        # 同核心名只在同一类里找：路名绝不匹配到河渠（"东风南路"≠"东风渠"）
        same = [n for n in self.ways
                if self.meta[n][1] == qcore and self.meta[n][0] == cat and n not in out]
        same.sort(key=lambda n: len(n))
        out.extend(same)
        if not out:
            cont = [n for n in self.ways
                    if (q in n or n in q) and self.meta[n][0] == cat]
            cont.sort(key=lambda n: (abs(len(n) - len(q)), len(n)))
            out.extend(cont)
        return out

    def lines_of(self, name: str) -> list[LineString]:
        pts_list = self.ways.get(name) or []
        lines = [LineString([pj(p[0], p[1]) for p in pts]) for pts in pts_list if len(pts) >= 2]
        if not lines:
            return []
        if len(lines) == 1:
            return [lines[0]] if lines[0].length > 100 else []
        merged = linemerge(unary_union(lines))
        comps = list(merged.geoms) if isinstance(merged, MultiLineString) else [merged]
        return [c for c in comps if c.geom_type == "LineString" and c.length > 100]

    def best_line(self, query: str, spt: Point):
        names = self.candidate_names(query)
        if not names:
            return None, None, "OSM 无此路名"
        best_name, best_line, best_d, best_len = None, None, 1e9, 0.0
        for n in names:
            for ln in self.lines_of(n):
                d = ln.distance(spt)
                if d < best_d - 1 or (abs(d - best_d) <= 1 and ln.length > best_len):
                    best_name, best_line, best_d, best_len = n, ln, d, ln.length
        if best_line is None:
            return None, None, "同名路网过短"
        if best_d > MAX_ROAD_DIST:
            return best_name, None, f"最近的同名路离校 {best_d:.0f}m（>{MAX_ROAD_DIST}m）"
        return best_name, best_line, f"dist={best_d:.0f}m,len={best_len:.0f}m"


def extend(line: LineString, dist: float = EXTEND_M) -> LineString:
    cs = list(line.coords)
    if len(cs) < 2:
        return line

    def push(p0, p1):
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        n = math.hypot(dx, dy) or 1.0
        return (p1[0] + dx / n * dist, p1[1] + dy / n * dist)

    return LineString([push(cs[1], cs[0])] + cs + [push(cs[-2], cs[-1])])


def split_polys(container: Polygon, cutter: LineString) -> list[Polygon]:
    try:
        parts = split(container, cutter)
    except Exception:  # noqa: BLE001
        return []
    return [g for g in getattr(parts, "geoms", [parts]) if g.geom_type == "Polygon" and g.area > 1]


def half_of(container: Polygon, line: LineString, dirn: str) -> Polygon | None:
    """按方位词取"该侧"的半区（不看学校在哪侧，纯按原文）。"""
    polys = split_polys(container, extend(line))
    if len(polys) < 2:
        return None
    best = None
    for p in polys:
        c = p.centroid
        near = line.interpolate(line.project(c))
        dev = az_diff(azimuth(c.x - near.x, c.y - near.y), DIR_AZ[dirn])
        if best is None or dev < best[0]:
            best = (dev, p)
    return best[1]


def build_block(roads: Roads, container: Polygon, spt: Point, item: dict) -> dict:
    pairs = text_sides(item.get("raw_text") or "")
    roles, lines = [], {}
    ring = LineString(list(container.exterior.coords))
    for role in ("west", "east", "south", "north"):
        node = item.get(role)
        if not node or not (node.get("name") or "").strip():
            return {"status": "major", "reason": f"四至缺{DIR_CN[role]}边（原文未给出可匹配边界）"}
        qname = node["name"].strip()
        if "区界" in qname or "界限" in qname:
            lines[role] = (qname, qname, ring, True, "以行政区界为边界")
            roles.append(role)
            continue
        osm_name = line = None
        how = ""
        for cand in split_side_names(qname):
            n, ln, h = roads.best_line(cand, spt)
            if ln is not None:
                osm_name, line, how = n, ln, h
                break
            how = h
        if osm_name is None:
            return {"status": "major", "reason": f"路名未匹配：{qname}（{how}）"}
        if line is None:
            return {"status": "major", "reason": f"{qname}：{how}"}
        roles.append(role)
        lines[role] = (qname, osm_name, line, False, "")

    ext = [ln if is_ring else extend(ln) for (_, _, ln, is_ring, _) in lines.values()]
    faces = [f for f in polygonize(unary_union(ext)) if f.contains(spt) and f.area > 1]
    method = "polygonize"
    if faces:
        rol = list(lines.keys())

        def score(f):
            shares = [f.boundary.intersection(lines[r][2].buffer(10)).length
                      / max(f.length, 1.0) for r in rol]
            return (-sum(1 for s in shares if s >= EDGE_SHARE_MIN), -sum(shares), f.area)

        faces.sort(key=score)
        poly = faces[0]
    else:
        method = "halfplane"
        regions = []
        for r in roles:
            _, _, ln, is_ring, _ = lines[r]
            reg = half_of(container, ln, r) if not is_ring else container
            if reg is None:
                reg = container
            regions.append(reg)
        poly = regions[0]
        for reg in regions[1:]:
            poly = poly.intersection(reg)
        if poly.is_empty:
            return {"status": "major", "reason": "四至互斥，围不出面"}
        if poly.geom_type != "Polygon":
            cand = [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]
            if not cand:
                return {"status": "major", "reason": f"围合结果不是面（{poly.geom_type}）"}
            poly = max(cand, key=lambda g: g.area)

    if poly.area / 1e6 < 0.005:
        return {"status": "major", "reason": "围出的面过小（疑似贴线）"}

    diag, flags_major, flags_minor = [], [], []
    for role in ("west", "east", "south", "north"):
        if role not in lines:
            continue
        qname, osm_name, line, is_ring, note = lines[role]
        share = poly.boundary.intersection(line.buffer(10)).length / max(poly.length, 1.0)
        tdir, dev, side_ok = None, None, None
        for tn, td in pairs:
            if tn and (tn in norm(qname) or norm(qname) in tn):
                tdir = td
                break
        if tdir and not is_ring:
            offs = []
            for vx, vy in list(poly.exterior.coords):
                v = Point(vx, vy)
                if line.distance(v) <= 12:
                    near = line.interpolate(line.project(v))
                    dx, dy = vx - near.x, vy - near.y
                    if math.hypot(dx, dy) > 0.5:
                        offs.append(azimuth(dx, dy))
            if len(offs) >= 3:
                sx = sum(math.sin(math.radians(a)) for a in offs)
                sy = sum(math.cos(math.radians(a)) for a in offs)
                mean_az = azimuth(sx, sy)
                dev = round(az_diff(mean_az, DIR_AZ[tdir]))
                side_ok = 1.0 if dev <= 60 else 0.0
        diag.append({"role": role, "query": qname, "osm_name": osm_name,
                     "text_dir": tdir, "off_side_pct": dev,
                     "edge_share": round(share, 3),
                     "line_len_m": round(line.length), "note": note})
        if is_ring:
            flags_minor.append(f"{qname}按区界围合")
            continue
        if share < EDGE_SHARE_MIN:
            flags_minor.append(f"{qname}未参与围合(占比{share:.2f})")
        if side_ok is not None and side_ok < SIDE_SHARE_MIN:
            flags_major.append(f"{qname}与原文方位不符(边界在错误一侧，偏{dev}°)")

    return {"status": "checked", "polygon": poly, "diag": diag, "method": method,
            "flags_major": flags_major, "flags_minor": flags_minor}


def build_partial(roads: Roads, container: Polygon, spt: Point, item: dict) -> tuple[Polygon | None, str]:
    """部分边界外推：已匹配到的边按原文方位延长求交，补闭合面。

    返回 (polygon, reason)；可匹配边界不足两条 / 互斥 / 面过小时 polygon 为 None。
    供 estimate_scope 的 C 级 partial_boundary 复用。
    """
    roles, lines = [], {}
    ring = LineString(list(container.exterior.coords))
    for role in ("west", "east", "south", "north"):
        node = item.get(role)
        if not node or not (node.get("name") or "").strip():
            continue
        qname = node["name"].strip()
        if "区界" in qname or "界限" in qname:
            lines[role] = (qname, qname, ring, True, "以行政区界为边界")
            roles.append(role)
            continue
        osm_name = line = None
        how = ""
        for cand in split_side_names(qname):
            n, ln, h = roads.best_line(cand, spt)
            if ln is not None:
                osm_name, line, how = n, ln, h
                break
            how = h
        if line is not None:
            roles.append(role)
            lines[role] = (qname, osm_name, line, False, how)

    if len(roles) < 2:
        return None, "可匹配边界不足两条"

    ext = [ln if is_ring else extend(ln) for (_, _, ln, is_ring, _) in lines.values()]
    faces = [f for f in polygonize(unary_union(ext)) if f.contains(spt) and f.area > 1]
    if faces:
        poly = faces[0]
    else:
        regions = []
        for r in roles:
            _, _, ln, is_ring, _ = lines[r]
            reg = half_of(container, ln, r) if not is_ring else container
            regions.append(reg or container)
        poly = regions[0]
        for reg in regions[1:]:
            poly = poly.intersection(reg)
        if poly.is_empty:
            return None, "半平面互斥，围不出面"
        if poly.geom_type != "Polygon":
            cand = [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]
            if not cand:
                return None, "围合结果不是面"
            poly = max(cand, key=lambda g: g.area)

    area_km2 = poly.area / 1e6
    if area_km2 < 0.03:
        return None, "围出的面过小（疑似贴线）"
    if area_km2 > AREA_MAX:
        return None, f"外推面过大 {area_km2:.1f}km²，边界不足，不可信"
    if not poly.contains(spt):
        return None, "校点不在外推面内"
    return poly, "部分边界+外推"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    args = ap.parse_args()

    if not OSM.exists():
        raise SystemExit("缺 data/osm/zz_roads.json，先跑 scripts/fetch_osm_roads.py")
    roads = Roads(OSM)
    districts = json.loads(DISTRICTS.read_text(encoding="utf-8")) if DISTRICTS.exists() else {}
    coords = json.loads(COORDS.read_text(encoding="utf-8")) if COORDS.exists() else {}
    files = sorted(p for p in CORPUS.glob("*.json") if not p.stem.startswith("_"))
    if not files:
        raise SystemExit("data/corpus 下没有语料 json")

    container_cache: dict[str, Polygon] = {}

    def container_for(district: str) -> Polygon:
        if district not in container_cache:
            d = districts.get(district) or {}
            rings = d.get("rings") or []
            if rings:
                largest = max((Polygon(r) for r in rings), key=lambda p: p.area)
                container_cache[district] = Polygon([pj(x, y) for x, y in largest.exterior.coords])
            else:
                b = d.get("bbox") or [113.55, 34.60, 114.05, 34.95]
                container_cache[district] = box(*pj(b[0], b[1]), *pj(b[2], b[3]))
        return container_cache[district]

    results, failed = [], []
    item_map: dict[tuple[str, str, int], dict] = {}

    for fp in files:
        data = json.loads(fp.read_text(encoding="utf-8"))
        district = data.get("district") or fp.stem
        if args.only and args.only != district:
            continue
        container = container_for(district)
        for s in data.get("schools", []):
            ck = f"{district}|{norm(s['name'])}"
            pt = coords.get(ck) or {}
            for idx, item in enumerate(s.get("items") or []):
                rule = item.get("raw_text") or ""
                item_map[(district, s["name"], idx)] = item
                base = {"key": ck, "name": s["name"], "short_name": s.get("short_name"),
                        "district": district, "item_index": idx, "rule_text": rule,
                        "type": item.get("type"), "source": s.get("source") or {},
                        "school_lng": pt.get("lng"), "school_lat": pt.get("lat")}
                if pt.get("status") != "ok":
                    results.append({**base, "status": "no_geo", "reason": "学校无坐标（待核，不估算）"})
                    failed.append({"school": s["name"], "district": district, "rule": rule,
                                   "reason": "学校无坐标（高德未匹配到，待核）"})
                    continue
                if item.get("type") in ("units", "image_only", "other") or \
                        (item.get("type") == "mixed" and not item.get("east")):
                    results.append({**base, "status": "textonly",
                                    "reason": "只有楼院/社区清单或示意图，无可围合四至"})
                    failed.append({"school": s["name"], "district": district, "rule": rule,
                                   "reason": "只有楼院清单/示意图，无法四至围合"})
                    continue

                lng, lat = gcj02_to_wgs84(pt["lng"], pt["lat"])
                spt = Point(*pj(lng, lat))
                multi = rule.count("以东") + rule.count("以西") + rule.count("以南") + rule.count("以北") > 4
                r = build_block(roads, container, spt, item)
                if r["status"] != "checked":
                    if multi:
                        results.append({**base, "status": "multi_block", "reason": r["reason"]})
                        failed.append({"school": s["name"], "district": district, "rule": rule,
                                       "reason": "多块并集（主片区围合失败，不自动拼面）：" + r["reason"]})
                    else:
                        results.append({**base, "status": r["status"], "reason": r["reason"]})
                        failed.append({"school": s["name"], "district": district,
                                       "rule": rule, "reason": r["reason"]})
                    continue

                poly = r["polygon"]
                area_km2 = poly.area / 1e6
                major, minor = list(r["flags_major"]), list(r["flags_minor"])
                if not (AREA_MIN <= area_km2 <= AREA_MAX):
                    major.append(f"面积异常{area_km2:.2f}km²")
                ratio = 1.0
                if districts.get(district, {}).get("rings"):
                    ratio = poly.intersection(container).area / max(poly.area, 1.0)
                    if ratio < 0.85:
                        major.append(f"出区面积{100*(1-ratio):.0f}%")
                if poly.distance(spt) > 2.0:
                    major.append("校点不在面内")

                if multi:
                    minor.append("拆条后围合（主片区；另含片区未并入几何）")
                status = "major" if major else ("minor" if minor else "ok")
                rec = {**base, "status": status, "area_km2": round(area_km2, 3),
                       "geometry_wgs84": to_wgs_ring(poly.exterior.coords),
                       "diag": r["diag"], "method": r["method"],
                       "district_ratio": round(ratio, 3),
                       "review_flags": major + minor}
                results.append(rec)
                if status != "ok":
                    failed.append({"school": s["name"], "district": district, "rule": rule,
                                   "reason": "；".join(major + minor)})

    for rec in results:
        if rec.get("status") not in ("ok", "minor") or not rec.get("geometry_wgs84"):
            continue
        item = item_map.get((rec["district"], rec["name"], rec["item_index"])) or {}
        if not item.get("exclude"):
            continue
        poly_p = Polygon([pj(x, y) for x, y in rec["geometry_wgs84"]])
        unresolved = []
        for ex in item["exclude"]:
            exn = norm(ex)
            hit = None
            for rec2 in results:
                if rec2 is rec or rec2.get("status") not in ("ok", "minor") \
                        or rec2.get("district") != rec["district"]:
                    continue
                nm = norm(rec2.get("name") or "")
                if nm and (exn in nm or nm in exn) and rec2.get("geometry_wgs84"):
                    hit = rec2
                    break
            if hit:
                poly_p = poly_p.difference(Polygon([pj(x, y) for x, y in hit["geometry_wgs84"]]))
            else:
                unresolved.append(ex)
        if unresolved:
            rec["review_flags"] = (rec.get("review_flags") or []) + \
                ["排除项无几何，块可能偏大：" + "、".join(unresolved)]
            if rec["status"] == "ok":
                rec["status"] = "minor"
            failed.append({"school": rec["name"], "district": rec["district"],
                           "rule": rec["rule_text"],
                           "reason": "排除项无几何：" + "、".join(unresolved)})
        if not poly_p.is_empty and poly_p.geom_type == "Polygon":
            rec["geometry_wgs84"] = to_wgs_ring(poly_p.exterior.coords)
            rec["area_km2"] = round(poly_p.area / 1e6, 3)

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({"generated_by": "four_side_geo.py", "coord_sys": "wgs84",
                                    "year": 2026, "results": results},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    with OUT_CSV.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["school", "district", "rule", "reason"])
        w.writeheader()
        for row in failed:
            w.writerow(row)

    stat = {}
    for r in results:
        stat[r["status"]] = stat.get(r["status"], 0) + 1
    print("结果：", stat)
    print(f"  {OUT_JSON}")
    print(f"  {OUT_CSV}（{len(failed)} 条待处理/待复核）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
