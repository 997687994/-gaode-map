# -*- coding: utf-8 -*-
"""入四级出图数据（v1.2.2 / ADR-015）

读 `data/reports/scope_levels.json`（由 scripts/estimate_scope.py 产出），
把六区所有小学按 A/B/C/D 四级写入 school（缺的补建）+ catchment（一校一条 2026 记录）。

- 库里一律存 WGS84 几何（可审计），下发时由 services/blocks.py 转 GCJ-02
- A/B（official_four_side / official_trace）→ pending=false，可判绿
- C/D（units_estimate / circle_estimate）→ pending=true，只判黄
- 不在清单里的旧 catchment（v1.1 derived/textonly）→ 删除

用法：py -3 scripts/ingest_levels.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402

LEVELS_JSON = ROOT / "data/reports/scope_levels.json"
COORDS_JSON = ROOT / "data/geo/school_coords.json"
CITY = "郑州"
YEAR = 2026
KIND_BY_LEVEL = {
    "A": "official_four_side",
    "B": "official_trace",
    "C": "units_estimate",
    "D": "circle_estimate",
}
RULE_TYPE = {"A": "road_box", "B": "road_box", "C": "community_units", "D": "unknown"}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_list_source() -> int:
    """六区小学名单出处（新建学校必须挂 source_id）。"""
    title = "郑州六区公办小学名单（2026 年招生/区教育局公示整理）"
    row = db.one("SELECT id FROM source WHERE title=:t LIMIT 1", {"t": title})
    if row:
        return int(row["id"])
    db.execute(
        """INSERT INTO source (title,publisher,url,publish_year,kind,credibility,note)
           VALUES (:t,:p,:u,:y,'manual',3,:n)""",
        {"t": title, "p": "本项目整理", "u": "", "y": YEAR,
         "n": "v1.2.2 四级出图：六区所有已取得坐标的公办小学名单"})
    return int(db.one("SELECT id FROM source WHERE title=:t", {"t": title})["id"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not LEVELS_JSON.exists():
        print("缺少 data/reports/scope_levels.json，先跑 scripts/estimate_scope.py")
        return 2
    doc = load_json(LEVELS_JSON)
    levels = doc["levels"]
    print(f"scope_levels: {len(levels)} 条")

    coords = load_json(COORDS_JSON) if COORDS_JSON.exists() else {}
    city = db.one("SELECT id FROM city WHERE name=:n", {"n": CITY})
    if not city:
        print("库里没有城市「郑州」")
        return 2
    city_id = int(city["id"])
    list_source = ensure_list_source()

    # 现有学校索引
    schools = db.query("SELECT id,name,district,lng,lat FROM school WHERE city_id=:c AND level='primary'",
                       {"c": city_id})
    by_name = {r["name"]: r for r in schools}
    by_norm = {r["name"].replace(" ", "").replace("（", "(").replace("）", ")"): r for r in schools}

    def norm(s: str) -> str:
        return s.replace(" ", "").replace("（", "(").replace("）", ")")

    stats = defaultdict(Counter)
    created = updated = rows_written = 0
    seen_school_ids: set[int] = set()
    problems: list[str] = []

    for e in levels:
        name = (e.get("school") or "").strip()
        district = (e.get("district") or "").strip()
        level = (e.get("level") or "").strip().upper()
        if not name:
            problems.append(f"跳过非法条目：{e.get('key')}")
            continue
        if level not in KIND_BY_LEVEL:
            level = "none"  # 缺坐标 / 校点存疑 / 别名变体：只建校档，不出几何

        coord = coords.get(f"{district}|{name}") or {}
        lng = lat = None
        if coord.get("status") == "ok" and coord.get("lng") is not None:
            lng, lat = float(coord["lng"]), float(coord["lat"])

        row = by_name.get(name) or by_norm.get(norm(name))
        if row:
            sid = int(row["id"])
            # 规范名匹配上的旧档（全/半角括号、"郑州市/区名"前缀写法不同）：以清单校名归一，
            # 避免同一所学校在库里存两行、地图上画两个同名块
            if row["name"] != name and not args.dry_run:
                db.execute("UPDATE school SET name=:n, short_name=:sn WHERE id=:i",
                           {"n": name, "sn": name[:60], "i": sid})
            if lng is not None and row["lng"] is None and not args.dry_run:
                db.execute("UPDATE school SET lng=:x, lat=:y, geocode_status='ok', district=:d WHERE id=:i",
                           {"x": lng, "y": lat, "d": district or row["district"], "i": sid})
                updated += 1
        else:
            if args.dry_run:
                sid = -1
            else:
                db.execute(
                    """INSERT INTO school (city_id,name,short_name,level,nature,district,lng,lat,
                                           geocode_status,source_id,data_year,remark)
                       VALUES (:c,:n,:sn,'primary','public',:d,:x,:y,:g,:s,:y2,:rm)""",
                    {"c": city_id, "n": name, "sn": name[:60], "d": district or None,
                     "x": lng, "y": lat, "g": "ok" if lng is not None else "missing",
                     "s": list_source, "y2": YEAR,
                     "rm": f"v1.2.2 四级出图补建（{e.get('level_detail')}）"})
                sid = int(db.one("SELECT id FROM school WHERE name=:n AND city_id=:c ORDER BY id DESC LIMIT 1",
                                 {"n": name, "c": city_id})["id"])
                by_name[name] = {"id": sid, "name": name, "district": district,
                                 "lng": lng, "lat": lat}
                created += 1
        if sid > 0:
            seen_school_ids.add(sid)

        poly = e.get("geometry_wgs84")
        geom_json = None
        if poly and len(poly) >= 4:
            if poly[0] != poly[-1]:
                poly = list(poly) + [poly[0]]
            geom_json = json.dumps([[round(float(x), 6), round(float(y), 6)] for x, y in poly])
        elif poly is not None:
            problems.append(f"{name} 几何点数不足：{len(poly)}")

        src_id = list_source
        raw_url = e.get("source_url")
        meta = raw_url if isinstance(raw_url, dict) else {}
        if isinstance(raw_url, dict):
            raw_url = raw_url.get("url") or ""
        url = str(raw_url or "").strip()
        meta_src = e.get("source_meta") or {}
        if isinstance(meta_src, dict) and meta_src:
            m_title = (meta_src.get("title") or f"{name} 2026 招生/划片公示")[:200]
            m_pub = (meta_src.get("publisher") or "")[:80] or None
            m_url = (meta_src.get("url") or "")[:500]
            m_path = (meta_src.get("local_path") or "")[:300] or None
            m_kind = meta_src.get("kind") if meta_src.get("kind") in (
                "official", "media", "ranking", "map_poi", "manual") else "media"
            m_cred = 5 if m_kind == "official" else 3
            m_year = YEAR
            pub = str(meta_src.get("published") or "")
            if len(pub) >= 4 and pub[:4].isdigit():
                m_year = int(pub[:4])
            hit = None
            if m_url:
                hit = db.one("SELECT id FROM source WHERE url=:u LIMIT 1", {"u": m_url})
            if not hit:
                hit = db.one("SELECT id FROM source WHERE title=:t AND publisher<=>CAST(:p AS CHAR) LIMIT 1",
                             {"t": m_title, "p": m_pub})
            if hit:
                src_id = int(hit["id"])
                if not args.dry_run and (m_path or m_url):
                    db.execute("UPDATE source SET local_path=COALESCE(local_path,:lp), "
                               "publish_year=:y WHERE id=:i",
                               {"lp": m_path, "y": m_year, "i": src_id})
            elif not args.dry_run:
                db.execute(
                    """INSERT INTO source (title,publisher,url,publish_year,kind,credibility,note,local_path)
                       VALUES (:t,:p,:u,:y,:k,:c,:n,:lp)""",
                    {"t": m_title, "p": m_pub, "u": m_url or None, "y": m_year,
                     "k": m_kind, "c": m_cred,
                     "n": "2026 公众号原文（本地存档）"[:500], "lp": m_path})
                src_id = int(db.one(
                    "SELECT id FROM source WHERE title=:t AND publisher<=>CAST(:p AS CHAR) "
                    "ORDER BY id DESC LIMIT 1", {"t": m_title, "p": m_pub})["id"])
        elif url:
            s = db.one("SELECT id FROM source WHERE url=:u LIMIT 1", {"u": url})
            if s:
                src_id = int(s["id"])
            elif not args.dry_run:
                # 公示出处不在 source 表里：补一条 official 出处，保证详情卡"查看公示出处"可点
                db.execute(
                    """INSERT INTO source (title,publisher,url,publish_year,kind,credibility,note)
                       VALUES (:t,:p,:u,:y,'official',4,:n)""",
                    {"t": (meta.get("title") or f"{name} 2026 招生/划片公示")[:200],
                     "p": (meta.get("publisher") or "")[:80] or None,
                     "u": url[:500], "y": YEAR,
                     "n": "v1.2.2 四级出图：从公示语料回填的出处"})
                src_id = int(db.one("SELECT id FROM source WHERE url=:u", {"u": url})["id"])
        if sid > 0:
            old = db.one("SELECT id,source_id FROM catchment WHERE school_id=:s AND year=:y",
                         {"s": sid, "y": YEAR})
            if old and not url and not meta_src and (e.get("level") in ("A", "B")):
                src_id = int(old["source_id"] or src_id)

        payload = {
            "s": sid, "y": YEAR,
            "sy": YEAR if meta_src else 2025,
            "rt": RULE_TYPE.get(level, "unknown"),
            "rule": (e.get("rule_text") or e.get("note") or "")[:16000],
            "src": src_id, "conf": "official" if level in ("A", "B") else "inferred",
            "note": (e.get("basis") or "")[:480],
            "geom": geom_json, "kind": KIND_BY_LEVEL.get(level),
            "method": (e.get("level_detail") or "")[:20],
            "lvl": level if level in KIND_BY_LEVEL else None,
            "r": int(e["radius_m"]) if e.get("radius_m") else None,
            "basis": (e.get("basis") or "")[:480],
            "ut": int(e["units_total"]) if e.get("units_total") else None,
            "ul": int(e["units_located"]) if e.get("units_located") else None,
        }
        if sid <= 0:
            stats[district][level] += 1
            continue
        if level not in KIND_BY_LEVEL:
            # 缺坐标 / 校点存疑 / 别名变体：只建校档，不出几何（不入 catchment）
            stats[district]["none"] += 1
            continue
        if not args.dry_run:
            db.execute(
                """INSERT INTO catchment (school_id,year,source_year,rule_type,rule_text,units_json,source_id,
                                          confidence,note,geometry_json,geom_kind,geom_updated_at,
                                          geom_method,est_level,est_radius_m,est_basis,
                                          est_units_total,est_units_located)
                   VALUES (:s,:y,:sy,:rt,:rule,NULL,:src,:conf,:note,:geom,:kind,NOW(),:method,:lvl,:r,:basis,:ut,:ul)
                   ON DUPLICATE KEY UPDATE
                     source_year=VALUES(source_year),
                     rule_type=VALUES(rule_type), rule_text=VALUES(rule_text),
                     source_id=VALUES(source_id), confidence=VALUES(confidence),
                     note=VALUES(note), geometry_json=VALUES(geometry_json),
                     geom_kind=VALUES(geom_kind), geom_updated_at=NOW(),
                     geom_method=VALUES(geom_method), est_level=VALUES(est_level),
                     est_radius_m=VALUES(est_radius_m), est_basis=VALUES(est_basis),
                     est_units_total=VALUES(est_units_total),
                     est_units_located=VALUES(est_units_located)""",
                payload)
            rows_written += 1
        stats[district][level] += 1

    # 清理不在清单内的旧块（v1.1 derived/textonly 等）
    keep = seen_school_ids
    stale_ids: list[int] = []
    stale_rows = db.query(
        """SELECT c.id, c.school_id, c.geom_kind, s.name FROM catchment c
           JOIN school s ON s.id=c.school_id
           WHERE s.city_id=:c AND s.level='primary'""", {"c": city_id})
    for r in stale_rows:
        if int(r["school_id"]) not in keep or r["geom_kind"] in ("derived", "textonly"):
            stale_ids.append(int(r["id"]))
    if stale_ids and not args.dry_run:
        db.execute("DELETE FROM catchment WHERE id IN (%s)" % ",".join(str(i) for i in stale_ids))

    print(f"新建学校 {created} 所 / 补坐标 {updated} 所 / 写入 catchment {rows_written} 条 / 删除旧块 {len(stale_ids)} 条")
    print("\n等级分布（按区）：")
    total = Counter()
    for d in sorted(stats):
        c = stats[d]
        total.update(c)
        print(f"  {d:<6} A={c['A']:>3} B={c['B']:>3} C={c['C']:>3} D={c['D']:>3}  合计 {sum(c.values())}")
    print(f"  总计   A={total['A']:>3} B={total['B']:>3} C={total['C']:>3} D={total['D']:>3}  合计 {sum(total.values())}")
    if problems:
        print(f"\n问题条目 {len(problems)}：")
        for p in problems[:20]:
            print("  -", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
