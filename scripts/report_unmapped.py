# -*- coding: utf-8 -*-
"""从 scope_levels.json 里把"校点存疑/缺坐标/别名变体"的校整理成清单（供交付核对）

用法：py -3 scripts/report_unmapped.py
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEV = ROOT / "data/reports/scope_levels.json"
COORDS = ROOT / "data/geo/school_coords.json"
OUT_JSON = ROOT / "data/reports/unmapped_schools.json"
OUT_MD = ROOT / "data/reports/unmapped_schools.md"


def main() -> int:
    doc = json.loads(LEV.read_text(encoding="utf-8"))
    coords = json.loads(COORDS.read_text(encoding="utf-8")) if COORDS.exists() else {}

    rows = []
    for e in doc["levels"]:
        if e["level"] in ("A", "B", "C", "D"):
            continue
        note = e.get("note") or ""
        if "存疑" in note:
            kind = "校点存疑"
        elif "别名" in note:
            kind = "别名变体"
        else:
            kind = "缺坐标"
        c = coords.get(e["key"]) or {}
        rows.append({
            "district": e["district"], "school": e["school"], "kind": kind,
            "poi_name": c.get("poi_name"), "score": c.get("score"),
            "lng": c.get("lng"), "lat": c.get("lat"),
            "basis": e.get("basis") or "", "note": note,
        })

    OUT_JSON.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    md = ["# 未出图学校清单（v1.2.2 四级出图）", "",
          f"合计 {len(rows)} 所 = "
          f"缺坐标 {sum(1 for r in rows if r['kind'] == '缺坐标')} + "
          f"校点存疑 {sum(1 for r in rows if r['kind'] == '校点存疑')} + "
          f"别名变体 {sum(1 for r in rows if r['kind'] == '别名变体')}", "",
          "> 校点存疑 = 高德返回的 POI 是**另一所学校**（评分低/POI 名不符），照画估算圆会把 A 校的圈挂到 B 校名下，"
          "因此不出几何、退为待核；把校点改正后可直接补 D 级圆。", "",
          "| 区 | 学校 | 类型 | 高德返回的 POI | 评分 | 说明 |", "| --- | --- | --- | --- | --- | --- |"]
    for r in sorted(rows, key=lambda x: (x["kind"], x["district"], x["school"])):
        md.append(f"| {r['district']} | {r['school']} | {r['kind']} | {r['poi_name'] or '—'} | "
                  f"{r['score'] if r['score'] is not None else '—'} | {r['basis'][:60]} |")
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"未出图 {len(rows)} 所 -> {OUT_MD.name} / {OUT_JSON.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
