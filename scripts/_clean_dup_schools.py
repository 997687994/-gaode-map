# -*- coding: utf-8 -*-
"""清理 v1.5 流水线误建的 133 所变体空档（缺「郑州市」前缀的同校重复条目）

只处理 id>=345 且 lng IS NULL 的行（全部是本轮 estimate_scope 去重漏洞造成），
先整表备份到 db/_backup_dup_schools.json，再删 catchment 与 school，可回滚。
"""
from __future__ import annotations

import json
from pathlib import Path

import pymysql

ROOT = Path(r"D:\叠图智能地图")
BACKUP = ROOT / "db" / "_backup_dup_schools.json"

cn = pymysql.connect(host="127.0.0.1", user="root", password="123456",
                     database="smap_v1", charset="utf8mb4", autocommit=False)
c = cn.cursor(pymysql.cursors.DictCursor)

c.execute("SELECT * FROM school WHERE id >= 345 AND city_id = 1 AND lng IS NULL ORDER BY id")
schools = c.fetchall()
ids = [s["id"] for s in schools]
print(f"待删空档 {len(ids)} 所：id {ids[:3]}…{ids[-3:] if ids else ''}")

if not ids:
    print("无需清理")
    raise SystemExit(0)

ph = ",".join(["%s"] * len(ids))
c.execute(f"SELECT * FROM catchment WHERE school_id IN ({ph})", ids)
catchments = c.fetchall()
print(f"关联 catchment {len(catchments)} 条，geom_kind 分布：",
      {k: sum(1 for r in catchments if r["geom_kind"] == k) for k in {r["geom_kind"] for r in catchments}})

BACKUP.write_text(json.dumps({"schools": schools, "catchments": catchments},
                             ensure_ascii=False, indent=1, default=str), encoding="utf-8")
print("备份 →", BACKUP)

c.execute(f"DELETE FROM catchment WHERE school_id IN ({ph})", ids)
print("删 catchment", c.rowcount)
c.execute(f"DELETE FROM school WHERE id IN ({ph}) AND lng IS NULL", ids)
print("删 school", c.rowcount)
cn.commit()
c.execute("SELECT COUNT(*) n FROM school WHERE city_id = 1")
print("郑州 school 剩余", c.fetchone()["n"])
c.execute("SELECT COUNT(*) n FROM catchment")
print("catchment 剩余", c.fetchone()["n"])
