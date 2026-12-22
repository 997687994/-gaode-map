import pathlib

p = pathlib.Path(__file__).resolve().parent / "four_side_geo.py"
s = p.read_text(encoding="utf-8")

# 用"边界顶点相对道路的法向偏移均值"判方位，替代按半区面积判断（河/弯路时半区质心不可靠）
old = '''        if tdir and not is_ring:
            half = half_of(container, line, tdir)
            if half is not None:
                side_ok = poly.intersection(half).area / max(poly.area, 1.0)
                dev = round(100 * (1 - side_ok))'''
new = '''        if tdir and not is_ring:
            offs = []
            for vx, vy in list(poly.exterior.coords):
                v = Point(vx, vy)
                if line.distance(v) <= 12:
                    near = line.interpolate(line.project(v))
                    dx, dy = vx - near.x, vy - near.y
                    if math.hypot(dx, dy) > 0.5:
                        offs.append(azimuth(dx, dy))
            if len(offs) >= 3:
                sx = sum(math.sin(math.radians(a)) for a in offs)
                sy = sum(math.cos(math.radians(a)) for a in offs)
                mean_az = azimuth(sx, sy)
                dev = round(az_diff(mean_az, DIR_AZ[tdir]))
                side_ok = 1.0 if dev <= 60 else 0.0'''
assert old in s
s = s.replace(old, new, 1)

old2 = '''        if side_ok is not None and side_ok < SIDE_SHARE_MIN:
            flags_major.append(f"{qname}与原文方位不符(有{dev}%面积在错误一侧)")'''
new2 = '''        if side_ok is not None and side_ok < SIDE_SHARE_MIN:
            flags_major.append(f"{qname}与原文方位不符(边界在错误一侧，偏{dev}°)")'''
assert old2 in s
s = s.replace(old2, new2, 1)

p.write_text(s, encoding="utf-8")
print("ok")
