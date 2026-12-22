# -*- coding: utf-8 -*-
"""一次性补丁：polygonize 优先 + 别名表 + 搜名放宽（临时脚本）。"""
import pathlib
import re

p = pathlib.Path(__file__).resolve().parent / "four_side_geo.py"
s = p.read_text(encoding="utf-8")
orig = s

# 1) 阈值与别名表
s = re.sub(r"AZ_TOL = [\d.]+", "AZ_TOL = 90.0", s, count=1)
s = re.sub(r"MAX_ROAD_DIST = \d+", "MAX_ROAD_DIST = 6000", s, count=1)
s = s.replace("from shapely.ops import linemerge, split, unary_union",
              "from shapely.ops import linemerge, polygonize, split, unary_union")
alias_block = '''
# 公示常见旧名/异体名 → OSM 现名（人工登记，只收已核实的）
ALIAS = {
    "熊耳河": "熊儿河",
    "郑花路": "花园路",
}
'''
s = s.replace("AREA_MIN, AREA_MAX = 0.03, 40.0", alias_block + "\nAREA_MIN, AREA_MAX = 0.03, 40.0", 1)

# 2) candidate_names 加别名 + 双向包含
old_cand = '''        out = []
        if q in self.ways:
            out.append(q)'''
new_cand = '''        out = []
        if q in self.ways:
            out.append(q)
        if q in ALIAS and ALIAS[q] in self.ways:
            out.append(ALIAS[q])'''
assert old_cand in s
s = s.replace(old_cand, new_cand, 1)

old_cont = '''        # 核心名包含兜底（"运河" ↔ "东西运河"）
        if not out:
            cont = [n for n in self.ways
                    if qcore and (qcore in self.meta[n][1] or self.meta[n][1] in qcore)
                    and abs(len(self.meta[n][1]) - len(qcore)) <= 2]
            cont.sort(key=lambda n: (abs(len(self.meta[n][1]) - len(qcore)), len(n)))
            out.extend(cont)'''
new_cont = '''        # 字符串双向包含兜底（"运河" ↔ "东西运河"、"东四环" ↔ "四环"）
        if not out:
            cont = [n for n in self.ways if q in n or n in q]
            cont.sort(key=lambda n: (abs(len(n) - len(q)), len(n)))
            out.extend(cont)'''
assert old_cont in s
s = s.replace(old_cont, new_cont, 1)

# 3) build_block：polygonize 优先，半区求交兜底
old_block = s[s.index("    poly = regions[0]"):s.index("    for d in diag:\n        line = lines[d[\"role\"]]")]
new_block = '''    # 主路径：4 条延长线 polygonize，取"包含校点且由这 4 条线围成"的那个面
    ext_lines = [extend(lines[role]) for role in ("west", "east", "south", "north")]
    faces = [f for f in polygonize(unary_union(ext_lines)) if f.contains(spt)]
    if faces:
        poly = min(faces, key=lambda f: f.area)
        method = "polygonize"
    else:
        # 兜底：4 个半区求交
        poly = regions[0]
        for r in regions[1:]:
            poly = poly.intersection(r)
        method = "halfplane"
    if poly.is_empty:
        return {"status": "failed", "reason": "四至互斥，围不出面"}
    if poly.geom_type != "Polygon":
        cand = [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]
        if not cand:
            return {"status": "failed", "reason": f"围合结果不是面（{poly.geom_type}）"}
        poly = max(cand, key=lambda g: g.area)

'''
s = s.replace(old_block, new_block, 1)

# 4) 结果里带上 method
s = s.replace('    return {"status": "ok", "polygon": poly, "diag": diag}',
              '    return {"status": "ok", "polygon": poly, "diag": diag, "method": method}', 1)
s = s.replace('"diag": r["diag"], "review_flags": flags,',
              '"diag": r["diag"], "method": r.get("method"), "review_flags": flags,', 1)

p.write_text(s, encoding="utf-8")
print("patched", len(orig), "->", len(s))
