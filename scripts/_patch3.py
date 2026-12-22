import pathlib

p = pathlib.Path(__file__).resolve().parent / "four_side_geo.py"
s = p.read_text(encoding="utf-8")

old = '''    for suf in sufs:
        if n.endswith(suf) and len(n) > len(suf):
            n = n[: -len(suf)]
            break'''
new = '''    changed = True
    while changed:
        changed = False
        for suf in sufs:
            if n.endswith(suf) and len(n) > len(suf) + 1:
                n = n[: -len(suf)]
                changed = True
                break'''
assert old in s
s = s.replace(old, new, 1)

old2 = '                if not poly.buffer(0.5).contains(spt):'
new2 = '                if poly.distance(spt) > 2.0:'
assert old2 in s
s = s.replace(old2, new2, 1)

p.write_text(s, encoding="utf-8")
print("ok")
