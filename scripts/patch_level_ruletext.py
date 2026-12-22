# -*- coding: utf-8 -*-
"""补齐 A 级条目的公示原文（rule_text）与出处（source_url）：从 four_side_result.json 回填

四级清单 scope_levels.json 里 A 条目没带原文，导致详情卡"公示原文"为空。
four_side_result.json 的字段名是 name/short_name/rule_text/source，这里按名对齐回填。

用法：py -3 scripts/patch_level_ruletext.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "data/reports/four_side_result.json"
LEV = ROOT / "data/reports/scope_levels.json"


def norm(s: str) -> str:
    s = re.sub(r"[\s（）()·\-—]", "", s or "")
    s = re.sub(r"^(郑州市|郑州)", "", s)
    s = re.sub(r"^(金水区|中原区|二七区|管城回族区|管城区|惠济区|郑东新区)", "", s)
    return s


def main() -> int:
    res = json.loads(RES.read_text(encoding="utf-8"))["results"]
    doc = json.loads(LEV.read_text(encoding="utf-8"))
    idx: dict[str, dict] = {}
    for it in res:
        for k in (it.get("name"), it.get("short_name")):
            if k:
                idx.setdefault(norm(k), it)

    filled = 0
    for e in doc["levels"]:
        if e["level"] != "A":
            continue
        it = idx.get(norm(e["school"])) or idx.get(norm(e["school"].replace("(含南校区)", "")))
        if not it:
            print("未匹配：", e["school"])
            continue
        if not (e.get("rule_text") or "").strip():
            e["rule_text"] = it.get("rule_text") or ""
            filled += 1
        if not (e.get("source_url") or "").strip() and it.get("source"):
            e["source_url"] = it["source"]
        if not e.get("area_km2") and it.get("area_km2"):
            e["area_km2"] = it["area_km2"]

    LEV.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    left = [e["school"] for e in doc["levels"] if e["level"] == "A"
            and not (e.get("rule_text") or "").strip()]
    print(f"回填 rule_text {filled} 条；仍缺原文 {len(left)}: {left}")
    no_url = [e["school"] for e in doc["levels"] if e["level"] == "A" and not (e.get("source_url") or "").strip()]
    print(f"仍缺 source_url {len(no_url)}: {no_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
