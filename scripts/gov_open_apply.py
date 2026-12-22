# -*- coding: utf-8 -*-
"""政务公开挖源结果 → 外部补录批次（交给 ingest_wechat_links.py 统一算几何/入库）

用法：
  py -3 scripts/gov_open_apply.py             # 合并 data/reports/gov_open/*.json → data/inbox/external_batch/gov_open.json
  py -3 scripts/gov_open_apply.py --report    # 只看报告，不写批次文件

口径：
- 只收有 district/school/rule_text/source_url 且 rule_text 含方位词的条目
- 已经 A 级的学校不重复收（避免覆盖已核原文）
- 每条保留 doc_title/pub_date，便于 source 表写出处
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOV = ROOT / "data/reports/gov_open"
LEVELS = ROOT / "data/reports/scope_levels.json"
BATCH = ROOT / "data/inbox/external_batch/gov_open.json"

SIDES = ("东至", "西至", "南至", "北至", "以东", "以西", "以南", "以北")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    levels = json.loads(LEVELS.read_text(encoding="utf-8"))["levels"]
    already_a = {e["school"] for e in levels if e["level"] == "A"}
    known = {e["school"]: e for e in levels}

    files = sorted(GOV.glob("*.json"))
    if not files:
        print("data/reports/gov_open 下没有 json（子任务还没回来）")
        return 0

    records: list[dict] = []
    seen: set[str] = set()
    skipped: list[str] = []
    for fp in files:
        doc = json.loads(fp.read_text(encoding="utf-8"))
        for s in doc.get("schools") or []:
            school = (s.get("school") or "").strip()
            rule = (s.get("rule_text") or "").strip()
            url = (s.get("source_url") or "").strip()
            dist = (s.get("district") or "").strip()
            if not (school and rule and url and dist):
                skipped.append(f"{school or '?'}（缺字段）")
                continue
            if not any(k in rule for k in SIDES):
                skipped.append(f"{school}（无方位词）")
                continue
            if school in already_a:
                skipped.append(f"{school}（已是 A 级）")
                continue
            if school in seen:
                skipped.append(f"{school}（重复）")
                continue
            seen.add(school)
            records.append({
                "district": dist, "school": school, "rule_text": rule,
                "source_url": url,
                "doc_title": s.get("doc_title") or doc.get("group") or "",
                "pub_date": s.get("pub_date") or "",
                "in_list": school in known,
                "confidence": s.get("confidence") or "",
            })

    print(f"政务公开文件 {len(files)} 份 → 候选 {len(records)} 所；跳过 {len(skipped)} 条")
    for x in skipped[:20]:
        print("  跳过：", x)
    by_d: dict[str, int] = {}
    for r in records:
        by_d[r["district"]] = by_d.get(r["district"], 0) + 1
    print("按区：", by_d)
    not_in_list = [r["school"] for r in records if not r["in_list"]]
    if not_in_list:
        print(f"不在 305 名单里（需人工确认校名）：{len(not_in_list)} 所 -> {not_in_list[:8]}")

    if args.report:
        return 0
    BATCH.parent.mkdir(parents=True, exist_ok=True)
    BATCH.write_text(json.dumps({"source": "gov_open", "records": records},
                                ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"批次已写：{BATCH}")
    print("下一步：py -3 scripts/ingest_wechat_links.py --batch data/inbox/external_batch/gov_open.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
