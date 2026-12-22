# -*- coding: utf-8 -*-
"""v1.2.2 迁移：四级出图（ADR-015）

- catchment.geom_kind 增加 units_estimate / circle_estimate
- 新增估算元数据列：est_radius_m / est_basis / est_units_total / est_units_located / est_level

用法：py -3 scripts/migrate_v122.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402

DDL = [
    """ALTER TABLE catchment MODIFY COLUMN geom_kind
       ENUM('official','official_four_side','official_trace','units_estimate',
            'circle_estimate','derived','textonly')
       NOT NULL DEFAULT 'textonly'
       COMMENT 'v1.2.2 四级：official_four_side=A / official_trace=B / units_estimate=C / circle_estimate=D'""",
    "ALTER TABLE catchment ADD COLUMN est_level CHAR(1) NULL COMMENT 'A/B/C/D 资料等级'",
    "ALTER TABLE catchment ADD COLUMN est_radius_m INT NULL COMMENT '估算圆半径（米），A/B 为空'",
    "ALTER TABLE catchment ADD COLUMN est_basis VARCHAR(500) NULL COMMENT '估算依据（人读一句话）'",
    "ALTER TABLE catchment ADD COLUMN est_units_total SMALLINT NULL COMMENT '清单楼院总数'",
    "ALTER TABLE catchment ADD COLUMN est_units_located SMALLINT NULL COMMENT '清单中成功定位数'",
]


def main() -> int:
    for ddl in DDL:
        try:
            db.execute(ddl)
            print("[ok]", ddl.split("COLUMN")[0].split("\n")[0].strip()[:64])
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "Duplicate column" in msg or "1060" in msg:
                print("[skip] 已存在")
                continue
            raise
    print(db.one("SHOW COLUMNS FROM catchment LIKE 'geom_kind'")["Type"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
