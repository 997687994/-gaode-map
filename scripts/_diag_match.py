# -*- coding: utf-8 -*-
"""诊断：corpus 校名 vs coords 键 vs DB 校名的错配情况"""
import json
from pathlib import Path

ROOT = Path(r"D:\叠图智能地图")
coords = json.loads((ROOT / "data/geo/school_coords.json").read_text(encoding="utf-8"))
parsed = json.loads((ROOT / "data/reports/wechat_2026/parsed.json").read_text(encoding="utf-8"))

by_dist_corpus = {}
for fp in (ROOT / "data/corpus").glob("*.json"):
    if fp.stem.startswith("_"):
        continue
    d = json.loads(fp.read_text(encoding="utf-8"))
    dist = d.get("district")
    for s in d.get("schools", []):
        by_dist_corpus.setdefault(dist, []).append(s["name"])

c_keys = set(coords)
print("coords 总数", len(coords))
for dist in ["管城回族区", "惠济区"]:
    ck = [k for k in c_keys if k.startswith(dist + "|")]
    print(f"\n== {dist}: coords {len(ck)}，corpus {len(by_dist_corpus.get(dist, []))}")
    print("coords 样例:", [k.split('|', 1)[1] for k in sorted(ck)[:6]])
    print("corpus 样例:", sorted(by_dist_corpus.get(dist, []))[:6])
    same = [n for n in by_dist_corpus.get(dist, []) if f"{dist}|{n}" in c_keys]
    print("corpus 中有坐标的:", len(same), "/", len(by_dist_corpus.get(dist, [])))

miss = [s for s in parsed["schools"] if s.get("matched_key")]
noc = [s for s in miss if s["matched_key"] not in coords]
print(f"\nparsed 匹配到 key 的 {len(miss)} 所，其中 key 无坐标 {len(noc)}")
for s in noc[:12]:
    print("  ", s["district"], s["name"], "->", s["matched_key"])
