# -*- coding: utf-8 -*-
"""清掉本轮误建的校档（名字不在 305 名单里、无 catchment、无坐标）"""
import json

import pymysql

coords = json.load(open(r"D:\叠图智能地图\data\geo\school_coords.json", encoding="utf-8"))
names = {k.split("|", 1)[1] for k in coords}

cn = pymysql.connect(host="127.0.0.1", user="root", password="123456",
                     database="smap_v1", charset="utf8mb4")
c = cn.cursor(pymysql.cursors.DictCursor)
c.execute("""SELECT s.id,s.name,s.district,
                    (SELECT COUNT(*) FROM catchment c WHERE c.school_id=s.id) n_catch,
                    (SELECT COUNT(*) FROM link_clue l WHERE l.school_id=s.id) n_clue,
                    (SELECT COUNT(*) FROM ranking r WHERE r.school_id=s.id) n_rank
             FROM school s WHERE s.level='primary' ORDER BY s.id""")
rows = c.fetchall()
extra = [r for r in rows if r["name"] not in names]
print("名单外校档：")
for r in extra:
    print("  ", r)
