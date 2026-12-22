import pathlib
p = pathlib.Path(__file__).resolve().parent / "four_side_geo.py"
s = p.read_text(encoding="utf-8")
old = '    while len(n) > 1 and n[-1] in DIRS and n[-2] not in "河湖":'
new = '    while len(n) > 2 and n[-1] in DIRS:'
assert old in s, "anchor missing"
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("ok")
