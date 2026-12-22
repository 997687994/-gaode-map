# -*- coding: utf-8 -*-
"""v1.6 DDL：school 增加综合排名分字段（幂等）"""
from __future__ import annotations

import pymysql

cn = pymysql.connect(host="127.0.0.1", user="root", password="123456",
                     database="smap_v1", charset="utf8mb4", autocommit=True)
c = cn.cursor()

c.execute("""SELECT COUNT(*) FROM information_schema.COLUMNS
             WHERE TABLE_SCHEMA='smap_v1' AND TABLE_NAME='school' AND COLUMN_NAME='rank_score'""")
if c.fetchone()[0] == 0:
    c.execute("ALTER TABLE school ADD COLUMN rank_score DECIMAL(6,2) DEFAULT NULL "
              "COMMENT 'v1.6 综合排名分（资料40/榜单25/覆盖20/完整度15）'")
    print("added rank_score")
else:
    print("rank_score exists")

c.execute("""SELECT COUNT(*) FROM information_schema.COLUMNS
             WHERE TABLE_SCHEMA='smap_v1' AND TABLE_NAME='school' AND COLUMN_NAME='rank_reason'""")
if c.fetchone()[0] == 0:
    c.execute("ALTER TABLE school ADD COLUMN rank_reason MEDIUMTEXT DEFAULT NULL "
              "COMMENT 'v1.6 分数构成 JSON（四项得分+依据）'")
    print("added rank_reason")
else:
    print("rank_reason exists")

c.execute("SHOW COLUMNS FROM school LIKE 'rank%'")
for r in c.fetchall():
    print(r)
