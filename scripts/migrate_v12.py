# -*- coding: utf-8 -*-
"""v1.2 迁移：catchment.geom_kind 增加 official_four_side / official_trace（ADR-013）

用法：py -3 scripts/migrate_v12.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402

DDL = [
    """ALTER TABLE catchment MODIFY COLUMN geom_kind
       ENUM('official','official_four_side','official_trace','derived','textonly')
       NOT NULL DEFAULT 'textonly'""",
    "ALTER TABLE catchment ADD COLUMN geom_method VARCHAR(20) NULL COMMENT 'polygonize/halfplane/trace'",
]


def main() -> int:
    for ddl in DDL:
        try:
            db.execute(ddl)
            print("[ok]", ddl.split("\n")[0].strip()[:70])
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "Duplicate column" in msg or "1060" in msg:
                print("[skip] 已存在：", ddl.split("\n")[0].strip()[:60])
                continue
            raise
    row = db.one("SHOW COLUMNS FROM catchment LIKE 'geom_kind'")
    print("geom_kind 现值：", row["Type"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
