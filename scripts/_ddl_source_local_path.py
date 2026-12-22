# -*- coding: utf-8 -*-
"""source 表加 local_path（存公众号原文 txt 路径），幂等"""
import pymysql

cn = pymysql.connect(host="127.0.0.1", user="root", password="123456",
                     database="smap_v1", charset="utf8mb4")
c = cn.cursor()
c.execute("""SELECT COUNT(*) FROM information_schema.COLUMNS
             WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='source' AND COLUMN_NAME='local_path'""")
if c.fetchone()[0]:
    print("已存在 local_path，跳过")
else:
    c.execute("""ALTER TABLE source ADD COLUMN local_path varchar(300) DEFAULT NULL
                 COMMENT '本地原文路径（公众号 txt 等），供 /api/source/{id}/raw 读取'""")
    cn.commit()
    print("已加 source.local_path")
c.execute("SHOW COLUMNS FROM source")
print([r[0] for r in c.fetchall()])
