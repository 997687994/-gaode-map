# -*- coding: utf-8 -*-
"""清理 v1.1 旧校与四级清单的重复/残留（v1.2.2）

做的三件事：
1. 删掉所有"不在四级清单里"的学校块（含人工复核不通过的春华商鼎校区）
2. 旧校名与清单校名只是写法差异（郑州市/区名前缀、全半角括号）的，合并到清单里的校：
   把 link_clue / ranking 指到新校，删旧校（避免右栏出现两所同名学校，一所带角标一所"待核"）
3. 合并不掉的旧校（清单里确实没有）保留，只在报告里列出

用法：py -3 scripts/merge_legacy_schools.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402


def norm(s: str) -> str:
    s = re.sub(r"[\s（）()·\-—]", "", s or "")
    s = re.sub(r"^(郑州市|郑州)", "", s)
    s = re.sub(r"^(金水区|中原区|二七区|管城回族区|管城区|惠济区|郑东新区)", "", s)
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    doc = json.loads((ROOT / "data/reports/scope_levels.json").read_text(encoding="utf-8"))
    entries = {(e["district"], e["school"]) for e in doc["levels"]}
    names = {e["school"] for e in doc["levels"]}

    rows = db.query("""SELECT s.id, s.name, s.district,
                        (SELECT COUNT(*) FROM catchment c WHERE c.school_id=s.id) AS n
                       FROM school s WHERE s.city_id=1 AND s.level='primary'""")
    orphans = [r for r in rows if r["name"] not in names]
    targets: dict[str, list[dict]] = {}
    for r in rows:
        if r["name"] in names:
            targets.setdefault(norm(r["name"]), []).append(r)

    merged, dropped_block, leftover = [], [], []
    for o in orphans:
        # 先删残留块（含被人工复核否决的）
        if o["n"] and not args.dry_run:
            db.execute("DELETE FROM catchment WHERE school_id=:i", {"i": o["id"]})
        dropped_block.append(f"{o['name']}（{o['n']} 块）")

        cands = targets.get(norm(o["name"]), [])
        same = [c for c in cands if (c["district"] or "") == (o["district"] or "")]
        if not same:
            # 跨区同名（如"艺术小学"各区都有）不算合并对象，避免把二七区的校并到郑东新区
            leftover.append(f"id={o['id']} {o['district']} {o['name']}")
            continue
        tgt = same[0]
        if not args.dry_run:
            db.execute("UPDATE link_clue SET school_id=:t WHERE school_id=:o",
                       {"t": tgt["id"], "o": o["id"]})
            db.execute("UPDATE ranking SET school_id=:t WHERE school_id=:o",
                       {"t": tgt["id"], "o": o["id"]})
            db.execute("DELETE FROM school WHERE id=:i", {"i": o["id"]})
        merged.append(f"{o['name']} -> {tgt['name']}")

    print(f"合并旧校 {len(merged)} 所：")
    for m in merged:
        print("  ", m)
    print(f"\n清掉残留块：{len(dropped_block)} 条")
    print(f"\n合并不掉的旧校（清单里没有）{len(leftover)} 所：")
    for x in leftover:
        print("  ", x)

    # 清单里判为 none（缺坐标/校点存疑/别名变体）的校，若库里还有旧块，一并删掉，避免与正式块重复
    none_names = {e["school"] for e in doc["levels"] if e["level"] not in ("A", "B", "C", "D")}
    killed = []
    for r in rows:
        if r["name"] in none_names and r["n"]:
            if not args.dry_run:
                db.execute("DELETE FROM catchment WHERE school_id=:i", {"i": r["id"]})
            killed.append(f"{r['name']}（{r['n']} 块）")
    print(f"\n清掉 none 级旧块 {len(killed)} 条：{killed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
