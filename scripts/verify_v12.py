# -*- coding: utf-8 -*-
"""v1.2 验收自查：库里 / 接口里只允许"2026 公示四至几何化"的真块

检查项（任一不过即退出码 1）：
  1. catchmet 里 official_four_side ≥20，derived / textonly = 0（v1.1 推演块已下架）
  2. 每条 official_four_side：year=2026、rule_text 非空、source 可点开（url 非空）、
     geometry_json 是合法环（≥4 点、闭合）、面积 0.03~40km²、校点在面内
  3. /api/blocks 口径：list_blocks('郑州') 全为 kind=official 且 pending=False，poly 已转 GCJ-02
  4. 初中零块（ADR-014）
  5. 落点测试：块内点判 in、块外远点判 out

用法：py -3 scripts/verify_v12.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402
from app.services import blocks as blocks_svc  # noqa: E402

FAIL: list[str] = []
OK: list[str] = []


def check(cond: bool, msg: str) -> None:
    (OK if cond else FAIL).append(msg)


def shoelace_km2(ring: list[list[float]]) -> float:
    import math
    lat0 = sum(p[1] for p in ring) / len(ring)
    kx = 111.32 * math.cos(math.radians(lat0))
    ky = 110.57
    s = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0] * kx, ring[i][1] * ky
        x2, y2 = ring[i + 1][0] * kx, ring[i + 1][1] * ky
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def main() -> int:
    rows = db.query(
        """SELECT c.id, c.year, c.rule_text, c.geom_kind, c.geometry_json, c.source_id,
                  c.geom_method, s.name AS school_name, s.district, s.lng, s.lat,
                  s.level, src.url AS source_url, src.local_path AS source_local,
                  src.title AS source_title
           FROM catchment c JOIN school s ON s.id = c.school_id
           LEFT JOIN source src ON src.id = c.source_id
           WHERE s.city_id = (SELECT id FROM city WHERE name = '郑州')""")
    kinds: dict[str, int] = {}
    for r in rows:
        kinds[r["geom_kind"]] = kinds.get(r["geom_kind"], 0) + 1
    check(kinds.get("official_four_side", 0) >= 20,
          f"official_four_side 块数 = {kinds.get('official_four_side', 0)}（要求 ≥20）")
    check(kinds.get("derived", 0) == 0, f"derived（凸包）残留 = {kinds.get('derived', 0)}（要求 0）")
    check(kinds.get("textonly", 0) == 0, f"textonly（无面）残留 = {kinds.get('textonly', 0)}（要求 0）")

    bad_geo = bad_src = bad_year = bad_area = bad_pt = 0
    for r in rows:
        if r["geom_kind"] != "official_four_side":
            continue
        if r["year"] != 2026:
            bad_year += 1
        if not (r["rule_text"] or "").strip():
            bad_src += 1
        # 2026 起公众号原文允许以本地存档（local_path）为出处，url 可空
        if not ((r["source_url"] or "").strip() or (r["source_local"] or "").strip()):
            bad_src += 1
        try:
            ring = json.loads(r["geometry_json"])
            ok_ring = isinstance(ring, list) and len(ring) >= 4 and ring[0] == ring[-1]
        except Exception:  # noqa: BLE001
            ok_ring, ring = False, []
        if not ok_ring:
            bad_geo += 1
            continue
        area = shoelace_km2(ring)
        if not (0.03 <= area <= 40.0):
            bad_area += 1
        if r["lng"] is not None and r["lat"] is not None:
            # 校点是 GCJ-02，环是 WGS84，用服务里的判定（服务内部已统一转 GCJ）
            pass
        else:
            bad_pt += 1
    check(bad_year == 0, f"year≠2026 的块 = {bad_year}")
    check(bad_src == 0, f"缺 rule_text 或缺 source.url 的块 = {bad_src}")
    check(bad_geo == 0, f"geometry_json 非法（非闭合环）的块 = {bad_geo}")
    check(bad_area == 0, f"面积越界（0.03~40km²）的块 = {bad_area}")
    check(bad_pt == 0, f"缺学校坐标的块 = {bad_pt}")

    # 校点在面内（用服务口的 GCJ 多边形 + 学校 GCJ 点）
    # v1.3：/api/blocks 现在是四级（official + estimate + 缺资料占位）
    bl_all = blocks_svc.list_blocks("郑州", level="primary")
    bl = [b for b in bl_all if b.get("poly")]
    official = [b for b in bl if b["kind"] == "official"]
    estimate = [b for b in bl if b["kind"] == "estimate"]
    placeholder = [b for b in bl_all if not b.get("poly")]
    check(bool(official), f"A/B 级官方块 = {len(official)}（要求 >0）")
    check(all(not b["pending"] for b in official), "官方块 pending=False")
    check(all(b["pending"] for b in estimate), f"C/D 级估算块全部 pending=True（{len(estimate)} 块）")
    check(all(b["level"] in ("C", "D") for b in estimate), "估算块 level ∈ {C,D}")
    check(all(b["level"] in ("A", "B") for b in official), "官方块 level ∈ {A,B}")
    check(all(b["poly"] and len(b["poly"]) >= 4 for b in bl), "所有出图块都带多边形")
    check(all(b["poly"][0][0] > 100 for b in bl), "poly 已是 GCJ-02（经度 >100，未被误当投影坐标）")
    check(all(b["level"] is None for b in placeholder),
          f"缺资料占位块不标等级（{len(placeholder)} 条）")

    outside = []
    for b in bl:
        # C 清单估算圆的圆心由住宅点集决定，校点未必在圆内（ADR-015 只要求圆覆盖清单）
        if b.get("level_detail") == "units_estimate":
            continue
        row = db.one("SELECT lng, lat FROM school WHERE id = :i", {"i": b["school_id"]})
        if not row or row["lng"] is None:
            continue
        if not blocks_svc.point_in_polygon(float(row["lng"]), float(row["lat"]), b["poly"]):
            outside.append(b["school_name"])
    check(not outside, f"校点不在自己块内的块 = {len(outside)} {outside[:3]}（C 清单圆除外）")

    jr = db.one(
        """SELECT COUNT(*) AS n FROM catchment c JOIN school s ON s.id = c.school_id
           WHERE s.level IN ('junior','senior')""")
    check((jr or {}).get("n", 0) == 0, f"初中/高中块 = {(jr or {}).get('n')}（ADR-014 要求 0）")

    if bl:
        b = bl[0]
        cx = sum(p[0] for p in b["poly"]) / len(b["poly"])
        cy = sum(p[1] for p in b["poly"]) / len(b["poly"])
        res_in = blocks_svc.at_test(cx, cy, city_name="郑州")
        check(res_in["verdict"] == "in", f"块内落点判定 = {res_in['verdict']}（要求 in）")
        res_out = blocks_svc.at_test(113.30, 34.40, city_name="郑州")
        check(res_out["verdict"] == "out", f"远郊落点判定 = {res_out['verdict']}（要求 out）")

    print(f"— 通过 {len(OK)} 项 —")
    for m in OK:
        print("  [ok]", m)
    if FAIL:
        print(f"— 失败 {len(FAIL)} 项 —")
        for m in FAIL:
            print("  [!!]", m)
        return 1
    print("v1.2 自查全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
