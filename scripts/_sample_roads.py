# -*- coding: utf-8 -*-
"""临时：按条目在 OSM 路网中找与多边形相交/相邻的道路，辅助核对四至。"""
import json, sys
from pathlib import Path
from shapely.geometry import shape, Point, box

ROOT = Path(r"D:\叠图智能地图")
data = json.loads((ROOT / "data" / "reports" / "four_side_result.json").read_text(encoding="utf-8"))
rows = [r for r in data["results"] if r["status"] in ("ok", "minor")]
roads = json.loads((ROOT / "data" / "osm" / "zz_roads.json").read_text(encoding="utf-8"))

idx = int(sys.argv[1])
r = rows[idx - 1]
poly = shape({"type": "Polygon", "coordinates": [r["geometry_wgs84"]]})
minx, miny, maxx, maxy = poly.bounds
print(f"#{idx} {r['district']} {r['short_name'] or r['name']}")
print("rule:", r["rule_text"].replace("\n", " "))
print(f"bbox lng [{minx:.5f},{maxx:.5f}] lat [{miny:.5f},{maxy:.5f}] area={r.get('area_km2')}")

hits = {}
for rd in roads:
    pts = rd["pts"]
    if not pts: continue
    lngs = [p[0] for p in pts]; lats = [p[1] for p in pts]
    if max(lngs) < minx or min(lngs) > maxx or max(lats) < miny or min(lats) > maxy:
        continue
    g = shape({"type": "LineString", "coordinates": pts})
    inter = g.intersection(poly).length
    hits.setdefault(rd["name"], []).append((rd["kind"], round(inter, 3), len(pts),
                                            round(sum(lngs)/len(lngs), 5), round(sum(lats)/len(lats), 5)))

for name, lst in sorted(hits.items(), key=lambda kv: -sum(x[1] for x in kv[1])):
    tot = sum(x[1] for x in lst)
    print(f"  {name}: 相交总长={tot:.3f}  段数={len(lst)}  代表点={lst[0][3]},{lst[0][4]}  kinds={set(x[0] for x in lst)}")
