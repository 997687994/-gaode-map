# -*- coding: utf-8 -*-
"""一次性：把 scripts/ 里 2025 口径改成 2026（保留 list_key 等标识符与"对照"语义）"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scripts"
PLAN = {
    "ingest_levels.py": [
        ("YEAR = 2025", "YEAR = 2026"),
        ("郑州六区公办小学名单（2025 年招生/区教育局公示整理）",
         "郑州六区公办小学名单（2026 年招生/区教育局公示整理）"),
        ("f\"{name} 2025 招生/划片公示\"", "f\"{name} 2026 招生/划片公示\""),
        ("一校一条 2025 记录", "一校一条 2026 记录"),
    ],
    "build_blocks.py": [
        ("YEAR = 2025", "YEAR = 2026"),
        ("2025 公示原文全文", "当年（2026）公示原文全文"),
    ],
    "four_side_geo.py": [
        ("\"year\": 2025", "\"year\": 2026"),
    ],
    "estimate_scope.py": [
        ("2025 公示四至围合（four_side_result 状态 ok/minor，未被人工复核否决）",
         "2026 公示四至围合（four_side_result 状态 ok/minor，未被人工复核否决）"),
        ("\"city\": \"郑州\", \"year\": 2025", "\"city\": \"郑州\", \"year\": 2026"),
        ("郑州六区小学 2025 四级出图汇总报告", "郑州六区小学 2026 四级出图汇总报告"),
    ],
    "ingest_wechat_links.py": [
        ("YEAR = 2025", "YEAR = 2026"),
        ("f\"{rec['school']} 2025 招生/划片公示\"", "f\"{rec['school']} 2026 招生/划片公示\""),
        ("人工补录：2025 公示四至（微信公众号/外部批次）",
         "人工补录：2026 公示四至（微信公众号/外部批次）"),
    ],
    "report_pending.py": [
        ("郑州六区小学 2025 划片：待处理清单", "郑州六区小学 2026 划片：待处理清单"),
        ("只上图「2025 公示四至 + OSM 路网几何化」", "只上图「2026 公示四至 + OSM 路网几何化」"),
    ],
    "verify_v12.py": [
        ("\"2025 公示四至几何化\"", "\"2026 公示四至几何化\""),
        ("year=2025、rule_text 非空", "year=2026、rule_text 非空"),
        ("if r[\"year\"] != 2025:", "if r[\"year\"] != 2026:"),
        ("f\"year≠2025 的块 = {bad_year}\"", "f\"year≠2026 的块 = {bad_year}\""),
    ],
}

for name, pairs in PLAN.items():
    fp = ROOT / name
    if not fp.exists():
        print(f"[skip] {name} 不存在")
        continue
    text = fp.read_text(encoding="utf-8")
    hit = miss = 0
    for old, new in pairs:
        if old in text:
            text = text.replace(old, new)
            hit += 1
        else:
            miss += 1
            print(f"  [miss] {name}: {old[:40]}")
    fp.write_text(text, encoding="utf-8")
    print(f"[ok] {name} 替换 {hit} 处，未命中 {miss}")
