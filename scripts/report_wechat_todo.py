# -*- coding: utf-8 -*-
"""生成 2026 版公众号补录待办清单 data/reports/wechat_todo.md

口径（2026）：
- 已出 A（2026 公示四至）不再列入待办
- C：有清单无四至 → 找回四至原文可升 A
- D：无资料 → 找 2026 报名须知/划片原文
- none：缺坐标/校点存疑 → 先补校点
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(r"D:\叠图智能地图")
LEVELS = ROOT / "data" / "reports" / "scope_levels.json"
OUT = ROOT / "data" / "reports" / "wechat_todo.md"
ORDER = ["惠济区", "管城回族区", "金水区", "中原区", "二七区", "郑东新区"]


def term_for(district: str, name: str) -> str:
    short = name
    for p in ("郑州市", "郑州", "河南省"):
        if short.startswith(p):
            short = short[len(p):]
    for d in ORDER:
        if short.startswith(d):
            short = short[len(d):]
            break
    return f"{district} {short} 招生范围 2026 划片"


def main() -> int:
    doc = json.loads(LEVELS.read_text(encoding="utf-8"))
    levels = doc["levels"]
    stat = defaultdict(lambda: defaultdict(int))
    buckets: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for e in levels:
        stat[e["district"]][e["level"]] += 1
        buckets[e["district"]][e["level"]].append(e)

    total = len(levels)
    a_total = sum(s["A"] for s in stat.values())
    c_total = sum(s["C"] for s in stat.values())
    d_total = sum(s["D"] for s in stat.values())
    n_total = sum(s["none"] for s in stat.values())

    lines = [
        "# 2026 公众号划片补录 · 逐校待办（年度口径 2026）",
        "",
        "> 路线：本人用浏览器读公众号/校方简章原文 → 存到 `data/inbox/wechat/` → 跑",
        "> `py -3 scripts/wechat2026_corpus.py --merge-corpus` 再 `py -3 scripts/wechat2026_apply.py --apply`，",
        "> 四至自动围合成 A、只有小区清单的转 C。检索词可直接复制到搜狗微信/公众号搜索框。",
        "",
        "## 一、当前分布（scope_levels.json）",
        "",
        f"- 名单小学 **{total}** 所；A（2026 公示四至）**{a_total}**；C（清单估算）**{c_total}**；"
        f"D（无资料）**{d_total}**；待核（缺坐标/校点存疑）**{n_total}**。",
        f"- 待补录合计 **{c_total + d_total + n_total}** 所（C 可升 A，D 需新原文，待核先补校点）。",
        "",
        "| 区 | 总数 | A | C | D | 待核 | 待补合计 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for d in ORDER:
        s = stat[d]
        lines.append(f"| {d} | {s['A'] + s['C'] + s['D'] + s['none']} | {s['A']} | {s['C']} | "
                     f"{s['D']} | {s['none']} | {s['C'] + s['D'] + s['none']} |")

    lines += ["", "## 二、逐校待办（区 → 等级 → 校名）", ""]
    for d in ORDER:
        lines.append(f"### {d}")
        lines.append("")
        for lv, title in (("C", "C · 已有小区清单，缺四至原文（补到即可升 A）"),
                          ("D", "D · 无资料，需找 2026 报名须知/划片原文"),
                          ("none", "待核 · 先补校点再补划片")):
            items = buckets[d][lv]
            if not items:
                continue
            lines.append(f"**{title}（{len(items)} 所）**")
            lines.append("")
            lines.append("| 区 | 学校全称 | 现等级 | 检索词（可复制） |")
            lines.append("| --- | --- | --- | --- |")
            for e in sorted(items, key=lambda x: x["school"]):
                lines.append(f"| {d} | {e['school']} | {lv if lv != 'none' else '待核'} | "
                             f"`{term_for(d, e['school'])}` |")
            lines.append("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"写出 {OUT}（{len(lines)} 行）；待办 {c_total + d_total + n_total} 所"
          f"（C{c_total}/D{d_total}/待核{n_total}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
