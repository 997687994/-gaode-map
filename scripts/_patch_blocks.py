import pathlib

p = pathlib.Path(__file__).resolve().parents[1] / "backend" / "app" / "services" / "blocks.py"
s = p.read_text(encoding="utf-8")

s = s.replace('''- block.kind：official / derived / textonly / candidate''',
              '''- block.kind：official（2025 公示四至几何化）/ textonly / candidate；
  只有 official 计入"确定在片"，其余一律 pending（v1.2 / ADR-013）''', 1)

s = s.replace('''from .. import db

PENDING_KINDS = {"derived", "textonly", "candidate"}''',
              '''from .. import db
from .coord import wgs84_to_gcj02

# v1.2：只认"四至几何化"的块，v1.1 的 derived/textonly 一律按 pending 处理
OFFICIAL_KINDS = {"official_four_side", "official_trace", "official"}
PENDING_KINDS = {"textonly", "candidate"}''', 1)

s = s.replace('''               c.geom_kind, c.geometry_json, c.source_id, c.confidence, c.note,
               s.name AS school_name, s.level AS school_level,''',
              '''               c.geom_kind, c.geometry_json, c.source_id, c.confidence, c.note,
               c.geom_method, s.name AS school_name, s.level AS school_level,
               s.district AS school_district,''', 1)

old = '''        poly = _parse_poly(r["geometry_json"])
        kind = r["geom_kind"] if r["geom_kind"] in ("official", "derived", "textonly") else "textonly"
        pending = kind in PENDING_KINDS
        note = r["note"]
        if poly is None:
            note = (note + "；" if note else "") + "该校缺坐标，划片块未就绪（待核）"'''
new = '''        poly = _parse_poly(r["geometry_json"])
        kind = "official" if r["geom_kind"] in OFFICIAL_KINDS else "textonly"
        pending = kind in PENDING_KINDS or poly is None
        note = r["note"] or ""
        if poly is not None:
            # 库里存 WGS84（可审计），对前端统一给 GCJ-02
            poly = [list(wgs84_to_gcj02(x, y)) for x, y in poly]
        if poly is None:
            note = (note + "；" if note else "") + "该校缺坐标，划片块未就绪（待核）"'''
assert old in s
s = s.replace(old, new, 1)

old2 = '''            "year": r["year"],
            "kind": kind,'''
new2 = '''            "year": r["year"],
            "district": r.get("school_district"),
            "geom_method": r.get("geom_method"),
            "kind": kind,'''
assert old2 in s
s = s.replace(old2, new2, 1)

p.write_text(s, encoding="utf-8")
print("patched blocks.py")
