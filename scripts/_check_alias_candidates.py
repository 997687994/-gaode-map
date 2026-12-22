# -*- coding: utf-8 -*-
"""查 11 所未匹配校名在库里的候选"""
import pymysql

TARGETS = ["西流湖", "鑫苑小学", "长江西路", "七里河", "团结路", "澜湾", "霞飞", "文兴路",
           "十八里河", "工二村", "娄庄", "金湾"]
cn = pymysql.connect(host="127.0.0.1", user="root", password="123456",
                     database="smap_v1", charset="utf8mb4")
c = cn.cursor()
for t in TARGETS:
    c.execute("SELECT id,name,district FROM school WHERE name LIKE %s AND level='primary'", (f"%{t}%",))
    print(t, c.fetchall())
