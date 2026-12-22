# -*- coding: utf-8 -*-
"""检查 2026 公众号 source 与 A 级块详情"""
import json
import urllib.request

import pymysql

cn = pymysql.connect(host="127.0.0.1", user="root", password="123456",
                     database="smap_v1", charset="utf8mb4")
c = cn.cursor()
c.execute("""SELECT id,LEFT(title,30),LEFT(publisher,16),publish_year,kind,credibility,
                    RIGHT(COALESCE(local_path,''),20)
             FROM source WHERE local_path IS NOT NULL ORDER BY id""")
print("== 公众号 source ==")
for r in c.fetchall():
    print("  ", r)

c.execute("""SELECT c.school_id, s.name, c.year, c.source_year, c.geom_kind, c.est_level,
                    LEFT(c.rule_text,42), src.title, src.publisher
             FROM catchment c JOIN school s ON s.id=c.school_id
             LEFT JOIN source src ON src.id=c.source_id
             WHERE c.year=2026 AND c.geom_kind='official_four_side' ORDER BY c.school_id""")
rows = c.fetchall()
print(f"\n== A 级块 {len(rows)} 条（前 8）==")
for r in rows[:8]:
    print("  ", r)

# 接口侧
def api(path):
    with urllib.request.urlopen("http://127.0.0.1:8000" + path, timeout=20) as f:
        return json.loads(f.read().decode("utf-8"))

cat = api("/api/catalog?city_name=%E9%83%91%E5%B7%9E")["data"]
print("\n== /api/catalog ==", cat["total"], cat["districts"])
sid = rows[0][0]
d = api(f"/api/blocks/{sid}")["data"]["block"]
print("\n== block detail ==", {k: d.get(k) for k in
      ("year", "source_year", "level", "source_title", "source_publisher", "source_raw_id")})
print("raw 可读:", api(f"/api/source/{d['source_raw_id']}")["data"]["source"]["raw_available"])
