import pathlib

p = pathlib.Path(__file__).resolve().parents[1] / "db" / "schema.sql"
s = p.read_text(encoding="utf-8")

old = """  geom_kind       ENUM('official','derived','textonly') NOT NULL DEFAULT 'textonly',"""
new = """  geom_kind       ENUM('official','official_four_side','official_trace','derived','textonly')
                  NOT NULL DEFAULT 'textonly'
                  COMMENT 'v1.2：official_four_side=2025公示四至+OSM几何化（唯一上图口径）；derived/textonly 已下架',
  geom_method     VARCHAR(20) NULL                   COMMENT 'v1.2：polygonize / halfplane / trace',"""
assert old in s, "anchor not found"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("schema.sql updated")
