# -*- coding: utf-8 -*-
"""核对：DB 里无 catchment 的小学 vs 2025 名单范围（只为报告口径，不改数据）"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402


def main() -> int:
    rows = db.query("""SELECT s.id, s.name, s.district FROM school s
                       LEFT JOIN catchment c ON c.school_id = s.id
                       WHERE s.level = 'primary' AND c.id IS NULL""")
    doc = json.loads((ROOT / "data/reports/scope_levels.json").read_text(encoding="utf-8"))
    listed = {e["school"] for e in doc["levels"]}
    print("DB 无块小学：", len(rows), "｜名单条目：", len(listed))
    extra = [r for r in rows if r["name"] not in listed]
    print("不在 2025 名单里的：", len(extra))
    for r in extra:
        print("  ", r["id"], r["district"], r["name"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
