# -*- coding: utf-8 -*-
"""临时：盘点 four_side_result.json 中 ok/minor 条目（只读取，不写报告文件）。"""
import json, sys
from pathlib import Path

ROOT = Path(r"D:\叠图智能地图")
data = json.loads((ROOT / "data/reports/four_side_result.json").read_text(encoding="utf-8"))
res = data["results"]
print("total:", len(res))
from collections import Counter
print(Counter(r["status"] for r in res))

rows = [r for r in res if r["status"] in ("ok", "minor")]
print("ok/minor:", len(rows))
for i, r in enumerate(rows):
    ring = r.get("geometry_wgs84") or []
    lngs = [p[0] for p in ring]; lats = [p[1] for p in ring]
    bw = max(lngs) - min(lngs); bh = max(lats) - min(lats)
    print(f"{i+1:02d} | {r['district']} | {r['short_name'] or r['name']} | area={r.get('area_km2')} | "
          f"pts={len(ring)} | bbox={bw:.5f}x{bh:.5f} | flags={r.get('review_flags')} | "
          f"rule={r['rule_text'][:40]}")
