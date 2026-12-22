# -*- coding: utf-8 -*-
"""把 data/corpus 里的校名对齐到名单/坐标口径（305 所），并对不上的移出 schools

背景：管城等区的历史语料用的是简称（"东关小学"），而名单/坐标键是
"郑州市管城回族区东关小学"，导致四至围合查不到校点、整区掉成 D。
本脚本按"同区 + 核心名相等/互相包含"做一次性归一：
  - 唯一命中 → 改名为名单校名，原简称记进 alias_names
  - 多命中/无命中 → 记入 unresolved_names，条目移出 schools（不参与出图）

跑法：py -3 scripts/normalize_corpus_names.py [--apply]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(r"D:\叠图智能地图")
CORPUS = ROOT / "data" / "corpus"
COORDS = ROOT / "data" / "geo" / "school_coords.json"
REPORT = ROOT / "data" / "reports" / "wechat_2026" / "corpus_name_fix.json"

DISTRICTS = ["金水区", "中原区", "二七区", "管城回族区", "惠济区", "郑东新区"]
DIST_PREFIX = ["郑州市", "郑州", "河南省"]

# 人工确认过的别名（公众号写法 → 名单校名）。只放确认是同一所学校的
EXACT_ALIAS = {
    ("管城回族区", "创新街文兴路校区"): "郑州市管城回族区文兴路小学",
    ("管城回族区", "创新街小学澜湾/霞飞校区（紫荆山南路小学）"): "郑州市管城回族区紫荆山南路小学",
    ("管城回族区", "创新街小学澜湾/霞飞校区(紫荆山南路小学)"): "郑州市管城回族区紫荆山南路小学",
    ("金水区", "金水区纬五路一小金湾校区"): "郑州市金水区纬五路第一小学金湾校区",
    ("郑东新区", "郑东新区杨桥娄庄小学"): "郑东新区娄庄小学(杨桥娄庄小学)",
    ("管城回族区", "七里河小学"): "郑州市管城回族区腾飞路七里河小学",
}


def norm(s: str) -> str:
    s = (s or "").strip().replace(" ", "").replace("　", "")
    return s.replace("（", "(").replace("）", ")")


def core(s: str) -> str:
    n = norm(s)
    changed = True
    while changed:
        changed = False
        for p in DIST_PREFIX:
            if n.startswith(p) and len(n) > len(p) + 2:
                n = n[len(p):]
                changed = True
    for d in DISTRICTS:
        if n.startswith(d) and len(n) > len(d) + 2:
            n = n[len(d):]
            break
    n = re.sub(r"^郑州(市)?", "", n)
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    coords = json.loads(COORDS.read_text(encoding="utf-8"))
    by_dist: dict[str, list[str]] = {}
    for key in coords:
        d, nm = key.split("|", 1)
        by_dist.setdefault(d, []).append(nm)

    fixed, unresolved, merged_dup, dropped = [], [], [], []
    for fp in sorted(CORPUS.glob("*.json")):
        if fp.stem.startswith("_"):
            continue
        doc = json.loads(fp.read_text(encoding="utf-8"))
        district = doc.get("district")
        names = by_dist.get(district, [])
        out = []
        seen: dict[str, int] = {}
        for s in doc.get("schools", []):
            key = f"{district}|{s['name']}"
            if key in coords:
                target = s["name"]
            else:
                target = EXACT_ALIAS.get((district, s["name"])) or EXACT_ALIAS.get((district, norm(s["name"])))
            if key in coords or target:
                target = target or s["name"]
                if target != s["name"]:
                    s.setdefault("alias_names", [])
                    if s["name"] not in s["alias_names"]:
                        s["alias_names"].append(s["name"])
                    fixed.append({"district": district, "from": s["name"], "to": target})
            else:
                c = core(s["name"])
                cand = [n for n in names if core(n) == c]
                if not cand:
                    cand = [n for n in names if c and (c in core(n) or core(n) in c)]
                if len(cand) == 1:
                    target = cand[0]
                    s.setdefault("alias_names", [])
                    if s["name"] not in s["alias_names"]:
                        s["alias_names"].append(s["name"])
                    fixed.append({"district": district, "from": s["name"], "to": target})
                else:
                    unresolved.append({"district": district, "name": s["name"],
                                       "candidates": cand[:5]})
                    dropped.append(f"{district}|{s['name']}")
                    continue
            s["name"] = target
            if target in seen:
                # 同一校被两条记录覆盖：items 合并，保留前一条的 items_2025
                prev = out[seen[target]]
                prev["items"] = (prev.get("items") or []) + (s.get("items") or [])
                for k in ("cross_check", "alias_names"):
                    if s.get(k):
                        prev.setdefault(k, [])
                        prev[k] = prev[k] + s[k]
                if s.get("source") and not prev.get("source"):
                    prev["source"] = s["source"]
                merged_dup.append({"district": district, "name": target})
                continue
            seen[target] = len(out)
            out.append(s)
        doc["schools"] = out
        doc["unresolved_names"] = [u["name"] for u in unresolved if u["district"] == district]
        if args.apply:
            fp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"改名 {len(fixed)} 条；合并重复 {len(merged_dup)} 条；移出（无对应校点）{len(dropped)} 条")
    for u in unresolved[:12]:
        print("  未对上:", u["district"], u["name"], "候选", u["candidates"])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps({"applied": args.apply, "fixed": fixed,
                                  "unresolved": unresolved, "dropped": dropped,
                                  "merged": merged_dup}, ensure_ascii=False, indent=1),
                      encoding="utf-8")
    print(f"  {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
