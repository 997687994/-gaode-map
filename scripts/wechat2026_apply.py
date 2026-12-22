# -*- coding: utf-8 -*-
"""2026 公众号语料 → 分级出图 一键流水线（v1.5）

前置：先把语料解析并合并进 data/corpus（scripts/wechat2026_corpus.py --merge-corpus）。

步骤（严格按顺序，任一步失败即停）：
  1. scripts/four_side_geo.py      四至文字 → 划片面（A 级几何）
  2. scripts/estimate_scope.py     A/C/D 分级 + 清单估算
  3. scripts/finalize_levels.py    校点存疑降级 + 别名去重
  4. scripts/ingest_levels.py      写库（year=2026，source 指公众号原文）

用法：
  py -3 scripts/wechat2026_apply.py             # 跑到第 3 步，第 4 步 dry-run
  py -3 scripts/wechat2026_apply.py --apply     # 真写库
  py -3 scripts/wechat2026_apply.py --skip-geo  # 跳过 1，只重算 2-4
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app import db  # noqa: E402

OUT_DIR = ROOT / "data" / "reports" / "wechat_2026"
DISTRICTS = ["金水区", "中原区", "二七区", "管城回族区", "惠济区", "郑东新区"]
LEVEL_ORDER = ["A", "B", "C", "D", "none"]


def snapshot() -> dict:
    rows = db.query(
        """SELECT s.district, s.name,
                  CASE c.geom_kind
                    WHEN 'official_four_side' THEN 'A'
                    WHEN 'official' THEN 'A'
                    WHEN 'official_trace' THEN 'B'
                    WHEN 'units_estimate' THEN 'C'
                    WHEN 'circle_estimate' THEN 'D'
                    ELSE 'none' END AS lv,
                  c.source_year
           FROM school s
           JOIN city ci ON ci.id=s.city_id
           LEFT JOIN catchment c ON c.school_id=s.id AND c.year=2026
           WHERE s.level='primary' AND ci.name='郑州'""")
    out = {}
    for r in rows:
        out[r["name"]] = {"district": r["district"] or "", "level": r["lv"] or "none",
                          "source_year": r["source_year"]}
    return out


def counts(snap: dict) -> dict:
    c = {d: Counter() for d in DISTRICTS}
    for v in snap.values():
        c.setdefault(v["district"], Counter())[v["level"]] += 1
    return c


def run(script: str, *args: str) -> int:
    cmd = [sys.executable, str(ROOT / "scripts" / script), *args]
    print(f"\n$ {' '.join(Path(x).name for x in cmd)}")
    p = subprocess.run(cmd, cwd=str(ROOT))
    return p.returncode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--skip-geo", action="store_true")
    args = ap.parse_args()

    before = snapshot()
    print("== 改前 ==")
    for d in DISTRICTS:
        c = Counter(v["level"] for v in before.values() if v["district"] == d)
        print(f"  {d:<6} " + " ".join(f"{k}={c[k]}" for k in LEVEL_ORDER))

    steps = []
    if not args.skip_geo:
        steps.append(("four_side_geo.py", ()))
    steps += [("estimate_scope.py", ()), ("finalize_levels.py", ()),
              ("ingest_levels.py", () if args.apply else ("--dry-run",))]
    for name, extra in steps:
        code = run(name, *extra)
        if code != 0:
            print(f"\n!! {name} 返回 {code}，停在这里，未写库")
            return code

    after = snapshot() if args.apply else before
    if args.apply:
        print("\n== 改后 ==")
        for d in DISTRICTS:
            c = Counter(v["level"] for v in after.values() if v["district"] == d)
            print(f"  {d:<6} " + " ".join(f"{k}={c[k]}" for k in LEVEL_ORDER))

    # 差异报告
    new_a = sorted([n for n, v in after.items()
                    if v["level"] == "A" and before.get(n, {}).get("level") != "A"], key=str)
    lost = sorted([n for n, v in after.items()
                   if v["level"] != "A" and before.get(n, {}).get("level") == "A"], key=str)
    still_d = sorted([n for n, v in after.items() if v["level"] == "D"], key=str)
    still_none = sorted([n for n, v in after.items() if v["level"] == "none"], key=str)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary = {
        "generated_by": "wechat2026_apply.py",
        "applied": args.apply,
        "counts_before": {d: dict(Counter(v["level"] for v in before.values()
                                           if v["district"] == d)) for d in DISTRICTS},
        "counts_after": {d: dict(Counter(v["level"] for v in after.values()
                                          if v["district"] == d)) for d in DISTRICTS},
        "new_a": [{"name": n, "district": after[n]["district"]} for n in new_a],
        "lost_a": [{"name": n, "district": before[n]["district"]} for n in lost],
        "still_d": [{"name": n, "district": after[n]["district"]} for n in still_d],
        "still_none": [{"name": n, "district": after[n]["district"]} for n in still_none],
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
    print(f"\n新增 A {len(new_a)} 所；失去 A {len(lost)} 所；仍 D {len(still_d)}；仍无几何 {len(still_none)}")
    print(f"  {OUT_DIR / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
