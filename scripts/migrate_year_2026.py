# -*- coding: utf-8 -*-
"""v1.5 年度口径迁移：2025 → 2026（2025 保留为 source_year 对照）

做四件事，全部幂等：
1. catchment：加 source_year 列，回填旧年份，year 统一改 2026；
2. ranking：加 source_year 列，回填，year 统一改 2026；
3. link_clue：加 source_year 列，回填，year 统一改 2026；
4. policy_note：不动 year（那是文件印发年，标题里的〔2025〕20 号是文号），只补 source_year。

用法：
    py -3 scripts/migrate_year_2026.py            # 干跑，只打印计划
    py -3 scripts/migrate_year_2026.py --apply    # 真写
"""
from __future__ import annotations

import sys

from sqlalchemy import create_engine, text

sys.path.insert(0, r"D:\叠图智能地图\backend")
from app.config import MYSQL_DSN  # noqa: E402

TARGET = 2026
ENGINE = create_engine(MYSQL_DSN, pool_pre_ping=True)

PLAN = [
    ("catchment", "ALTER TABLE catchment ADD COLUMN source_year SMALLINT DEFAULT NULL COMMENT '原始公示年份（对照用，年度口径迁移前）' AFTER year"),
    ("ranking", "ALTER TABLE ranking ADD COLUMN source_year SMALLINT DEFAULT NULL COMMENT '原始榜单年份（对照用）' AFTER year"),
    ("link_clue", "ALTER TABLE link_clue ADD COLUMN source_year SMALLINT DEFAULT NULL COMMENT '原始线索年份（对照用）' AFTER year"),
    ("policy_note", "ALTER TABLE policy_note ADD COLUMN source_year SMALLINT DEFAULT NULL COMMENT '文件印发年份（对照用）' AFTER year"),
]


def has_col(conn, table: str, col: str) -> bool:
    rows = conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=:t AND COLUMN_NAME=:c"), {"t": table, "c": col}).scalar()
    return bool(rows)


def main() -> int:
    apply = "--apply" in sys.argv
    with ENGINE.begin() as conn:
        for table, ddl in PLAN:
            if has_col(conn, table, "source_year"):
                print(f"[skip] {table}.source_year 已存在")
            elif apply:
                conn.execute(text(ddl))
                print(f"[ok]   {table} 加 source_year")
            else:
                print(f"[plan] {table} 加 source_year")

        steps = [
            ("catchment", "UPDATE catchment SET source_year=year WHERE source_year IS NULL"),
            ("catchment", f"UPDATE catchment SET year={TARGET} WHERE year<>{TARGET}"),
            ("ranking", "UPDATE ranking SET source_year=year WHERE source_year IS NULL"),
            ("ranking", f"UPDATE ranking SET year={TARGET} WHERE year<>{TARGET}"),
            ("link_clue", "UPDATE link_clue SET source_year=year WHERE source_year IS NULL"),
            ("link_clue", f"UPDATE link_clue SET year={TARGET} WHERE year<>{TARGET}"),
            ("policy_note", "UPDATE policy_note SET source_year=year WHERE source_year IS NULL"),
        ]
        for table, sql in steps:
            if apply:
                n = conn.execute(text(sql)).rowcount
                print(f"[ok]   {table} {sql.split('SET')[1].strip()[:52]} -> {n} 行")
            else:
                n = conn.execute(text(sql.replace("UPDATE ", "SELECT COUNT(*) FROM "))).scalar() if False else None
                print(f"[plan] {table}: {sql}")

    with ENGINE.connect() as conn:
        for table in ("catchment", "ranking", "link_clue", "policy_note"):
            try:
                rows = conn.execute(text(
                    f"SELECT year, source_year, COUNT(*) FROM {table} GROUP BY year, source_year ORDER BY year")).fetchall()
                print(f"  {table}: " + ", ".join(f"year={r[0]}/src={r[1]}:{r[2]}" for r in rows))
            except Exception as exc:  # 干跑时列可能还不存在
                print(f"  {table}: 读不到（{str(exc)[:60]}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
