# -*- coding: utf-8 -*-
"""生成待处理清单（人读版）：data/reports/pending.md

把 four_side_failed.csv 按"原因大类 / 区"归并，给出每所学校的卡点，
并按 memory/C-12 的口径说明"为什么不上图"。

用法：py -3 scripts/report_pending.py
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "data" / "reports" / "four_side_result.json"
FAILED = ROOT / "data" / "reports" / "four_side_failed.csv"
OUT = ROOT / "data" / "reports" / "pending.md"

BUCKET = [
    ("只有楼院/社区清单或示意图", ("楼院", "示意图", "无法四至围合")),
    ("学校无坐标（待核）", ("无坐标",)),
    ("OSM 缺路名 / 边界路离校过远", ("未匹配", "同名路")),
    ("原文是多块并集（需逐块拆分）", ("多块",)),
    ("四至只给三面 / 缺边（原文本身不完整）", ("缺",)),
    ("几何异常（方位/面积/出区/互斥/过小）", ("方位", "面积", "出区", "互斥", "过小", "校点")),
]


def bucket_of(reason: str) -> str:
    for name, keys in BUCKET:
        if any(k in reason for k in keys):
            return name
    return "其他"


def main() -> int:
    data = json.loads(RESULT.read_text(encoding="utf-8"))
    rows = list(csv.DictReader(FAILED.open(encoding="utf-8-sig")))
    stat = Counter(r["status"] for r in data["results"])
    per_district = defaultdict(Counter)
    for r in data["results"]:
        per_district[r["district"]][r["status"]] += 1

    by_bucket = defaultdict(list)
    for r in rows:
        by_bucket[bucket_of(r["reason"])].append(r)

    lines = ["# 郑州六区小学 2026 划片：待处理清单", "",
             "> 口径：只上图「2026 公示四至 + OSM 路网几何化」的块（geom_kind=official_four_side）。",
             "> 围合失败、只有楼院清单、原文缺边、几何异常的学校**一律不画推测块**（C-12 / ADR-013）。",
             "> 本清单是待办，不是结论；每条都附原文与卡点。", "",
             "## 一、总体", "",
             "| 状态 | 条数 | 含义 |", "| --- | --- | --- |",
             f"| ok | {stat.get('ok',0)} | 四边围合、方位一致、面积正常，已上图 |",
             f"| minor | {stat.get('minor',0)} | 有轻微疑点（某边占比低/区界替代/排除项无几何），已上图并标待复核 |",
             f"| major | {stat.get('major',0)} | 至少一条边界无法成立，不上图 |",
             f"| textonly | {stat.get('textonly',0)} | 公示只给楼院/社区清单或示意图，无四至可围 |",
             f"| multi_block | {stat.get('multi_block',0)} | 原文是多块并集，需逐块拆分 |",
             f"| no_geo | {stat.get('no_geo',0)} | 学校定位缺失，按铁律不估算 |", "",
             "## 二、分区", "", "| 区 | 已上图 | 待复核 | 无法上图 | 合计 |",
             "| --- | --- | --- | --- | --- |"]
    for d, c in sorted(per_district.items()):
        drawn = c.get("ok", 0) + c.get("minor", 0)
        rest = sum(v for k, v in c.items() if k not in ("ok", "minor"))
        lines.append(f"| {d} | {c.get('ok',0)} | {c.get('minor',0)} | {rest} | {drawn+rest} |")

    lines += ["", "## 三、卡点归类", "", "| 卡点 | 条数 |", "| --- | --- |"]
    for name, items in sorted(by_bucket.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"| {name} | {len(items)} |")

    for name, items in sorted(by_bucket.items(), key=lambda kv: -len(kv[1])):
        lines += ["", f"### {name}（{len(items)} 条）", "",
                  "| 区 | 学校 | 公示原文（截断） | 具体卡点 |", "| --- | --- | --- | --- |"]
        for r in items:
            rule = (r["rule"] or "").replace("\n", " / ").replace("|", "/")
            lines.append(f"| {r['district']} | {r['school']} | {rule[:52]} | "
                         f"{r['reason'].replace('|','/')[:70]} |")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"写出 {OUT}（{len(rows)} 条待处理）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
