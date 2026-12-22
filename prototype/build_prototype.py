# -*- coding: utf-8 -*-
"""原型 v2：真实库数据 + 推演划片块 + 全国城市表"""
import json, math, pymysql

cn = pymysql.connect(host="127.0.0.1", user="root", password="123456",
                     database="smap_v1", charset="utf8mb4")
cur = cn.cursor()

cur.execute("""select id,name,short_name,level,district,lng,lat,geocode_status
               from school order by level,id""")
schools = [{"id": r[0], "name": r[1], "short": r[2] or r[1], "level": r[3],
            "district": r[4], "lng": float(r[5]) if r[5] else None,
            "lat": float(r[6]) if r[6] else None, "geo": r[7]} for r in cur.fetchall()]

cur.execute("select id,name,district,lng,lat,geocode_status from residence order by id")
residences = [{"id": r[0], "name": r[1], "district": r[2],
               "lng": float(r[3]) if r[3] else None,
               "lat": float(r[4]) if r[4] else None, "geo": r[5]} for r in cur.fetchall()]

cur.execute("""select c.residence_id,c.school_id,c.clue_type,c.year,c.evidence,
                      c.confidence,c.is_exception,c.exception_desc,
                      s.title,s.url,sc.short_name
               from link_clue c join source s on s.id=c.source_id
               join school sc on sc.id=c.school_id""")
clues = {}
for r in cur.fetchall():
    clues.setdefault(str(r[0]), []).append({
        "school_id": r[1], "type": r[2], "year": r[3], "evidence": r[4],
        "conf": r[5], "exc": bool(r[6]), "exc_desc": r[7],
        "src_title": r[8], "src_url": r[9], "school_name": r[10]})

cur.execute("""select r.list_key,r.list_title,r.level,r.year,r.caliber,r.rank_no,
                      r.school_name,r.school_id,s2.publisher,s2.url,s2.kind
               from ranking r join source s2 on s2.id=r.source_id
               order by r.list_key, r.rank_no""")
rankings = {}
for r in cur.fetchall():
    g = rankings.setdefault(r[0], {"key": r[0], "title": r[1], "level": r[2], "year": r[3],
                                   "caliber": r[4], "publisher": r[8], "url": r[9],
                                   "kind": r[10], "items": []})
    g["items"].append({"no": r[5], "name": r[6], "sid": r[7]})

# 划片块：有楼院清单 → 用已收录住宅坐标推演凸包；只有四至文字 → 虚线示意块
cur.execute("""select c.school_id,c.year,c.rule_type,c.rule_text,
                      json_length(c.units_json),c.confidence,
                      s.title,s.url
               from catchment c join source s on s.id=c.source_id""")
raw_blocks = cur.fetchall()

res_by_school = {}
for rid, cl in clues.items():
    for c in cl:
        if c["type"] in ("official", "exception"):
            r = next((x for x in residences if x["id"] == int(rid)), None)
            if r and r["lng"]:
                res_by_school.setdefault(c["school_id"], []).append((r["lng"], r["lat"]))

def hull(points):
    pts = sorted(set(points))
    if len(pts) < 3:
        return []
    def cross(o, a, b):
        return (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
    lo = []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    up = []
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]

def expand(poly, k=1.14):
    cx = sum(p[0] for p in poly)/len(poly)
    cy = sum(p[1] for p in poly)/len(poly)
    return [[round(cx+(p[0]-cx)*k, 6), round(cy+(p[1]-cy)*k, 6)] for p in poly]

def hexagon(lng, lat, seed):
    """无边界数据时给一个示意块（正六边形，半径按 seed 变化 700~1300m）"""
    rad = 700 + (seed * 137 % 600)
    dLat = rad / 111320.0
    dLng = rad / (111320.0 * math.cos(math.radians(lat)))
    out = []
    for i in range(6):
        a = math.radians(30 + i*60 + (seed * 17 % 20))
        out.append([round(lng + dLng*math.cos(a), 6), round(lat + dLat*math.sin(a), 6)])
    return out

blocks = []
for sb, year, rtype, rtext, ucount, conf, stitle, surl in raw_blocks:
    sch = next((s for s in schools if s["id"] == sb), None)
    if not sch or not sch["lng"]:
        continue
    pts = res_by_school.get(sb, [])
    h = hull(pts)
    if len(h) >= 3:
        poly, kind, note = expand(h), "derived", "按已收录小区推演，非官方边界"
    else:
        poly, kind, note = hexagon(sch["lng"], sch["lat"], sb), "textonly", "仅有四至文字，边界待描点"
    blocks.append({"sid": sb, "name": sch["short"], "full": sch["name"], "year": year,
                   "rtype": rtype, "rule": rtext, "units": ucount or 0,
                   "conf": conf, "src": stitle, "surl": surl,
                   "poly": poly, "kind": kind, "note": note,
                   "point_count": len(pts)})

cur.execute("select title,url,publisher from source order by id")
srcs = [{"title": r[0], "url": r[1], "pub": r[2]} for r in cur.fetchall()]
cn.close()

data = {"schools": schools, "residences": residences, "clues": clues,
        "rankings": list(rankings.values()), "sources": srcs, "blocks": blocks,
        "city": {"name": "郑州", "center": [113.625368, 34.746604]}}

tpl = open(r"D:\叠图智能地图\prototype\_tpl2.html", encoding="utf-8").read()
open(r"D:\叠图智能地图\prototype\app.html", "w", encoding="utf-8").write(
    tpl.replace("__DATA__", json.dumps(data, ensure_ascii=False)))
print("v2 生成完成：学校", len(schools), "住宅", len(residences),
      "线索", sum(len(v) for v in clues.values()),
      "榜单", len(rankings), "划片块", len(blocks),
      "其中推演", sum(1 for b in blocks if b["kind"] == "derived"))
