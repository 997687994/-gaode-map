# -*- coding: utf-8 -*-
"""v1.2 入库：把 four_side_geo.py 的结果写进 catchment（geom_kind=official_four_side）

铁律（ADR-013 / C-12 / C-15）：
- 只写"四至可围合"的块；derived（凸包/六边形）、textonly（无面）全部下架；
- geometry_json 存 WGS84（可审计），下发时由后端转 GCJ-02；
- rule_text 存 当年（2026）公示原文全文；source_id 必须能点开；
- 围合失败/待复核的学校不入库，只在 data/reports/four_side_failed.csv 里待处理。

用法：py -3 scripts/build_blocks.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402

RESULT = ROOT / "data" / "reports" / "four_side_result.json"
HUMAN = ROOT / "data" / "reports" / "human_review.json"
COORDS = ROOT / "data" / "geo" / "school_coords.json"
CITY = "郑州"
YEAR = 2026
PUBLISH = ("ok", "minor")
KING = {  # 语料 source.kind → source.kind
    "official": ("official", 5),
    "media": ("media", 4),
}


def source_id_of(url: str, title: str, publisher: str | None, cred: int) -> int:
    if not url:
        raise ValueError("缺 url，不能入库（source 必须可点开）")
    row = db.one("SELECT id FROM source WHERE url = :u LIMIT 1", {"u": url})
    if row:
        return row["id"]
    db.execute(
        """INSERT INTO source (title, publisher, url, publish_year, kind, credibility, note)
           VALUES (:t, :p, :u, :y, :k, :c, :n)""",
        {"t": (title or url)[:200], "p": (publisher or "")[:80], "u": url[:500],
         "y": YEAR, "k": "official" if cred >= 5 else "media", "c": cred,
         "n": "v1.2 四至几何化的公示出处"},
    )
    return db.one("SELECT id FROM source WHERE url = :u LIMIT 1", {"u": url})["id"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = json.loads(RESULT.read_text(encoding="utf-8"))
    coords = json.loads(COORDS.read_text(encoding="utf-8")) if COORDS.exists() else {}
    human = {}
    if HUMAN.exists():
        for v in json.loads(HUMAN.read_text(encoding="utf-8")).get("verdicts", []):
            human[(v["district"], v["school"])] = v

    city = db.one("SELECT id FROM city WHERE name = :n", {"n": CITY})
    if not city:
        raise SystemExit("库里没有 郑州，先跑 seed")
    city_id = city["id"]

    # 1) 下架 v1.1 的推演块（凸包/六边形）与无面块
    if not args.dry_run:
        n = db.execute(
            """DELETE c FROM catchment c JOIN school s ON s.id = c.school_id
               WHERE s.city_id = :cid
                 AND c.geom_kind IN ('derived','textonly','official','official_four_side')""",
            {"cid": city_id})
        print(f"清空旧块（含 v1.1 推演块）：{n} 条，随后按结果文件重建")

    seen: set[tuple[str, str]] = set()
    failed_note: list[str] = []
    ins = upd = skip = 0
    for rec in data["results"]:
        if rec.get("status") not in PUBLISH or not rec.get("geometry_wgs84"):
            skip += 1
            continue
        key = (rec["district"], rec["name"])
        if key in seen:
            print(f"  [skip] 同校第二条范围，待人工合并：{rec['name']} #{rec['item_index']}")
            skip += 1
            continue
        hv = human.get(key) or {}
        if hv.get("verdict") == "不通过":
            print(f"  [skip] 人工复核不通过：{rec['name']}（{hv.get('reason','')[:40]}）")
            failed_note.append(rec["name"])
            skip += 1
            continue
        src = rec.get("source") or {}
        url = (src.get("url") or "").strip()
        if not url:
            print(f"  [skip] 无出处链接：{rec['name']}")
            skip += 1
            continue
        try:
            sid = 0 if args.dry_run else source_id_of(
                url, src.get("title"), src.get("publisher"),
                int(src.get("credibility") or (5 if src.get("kind") == "official" else 4)))
        except Exception as exc:  # noqa: BLE001
            print(f"  [skip] {rec['name']} source 失败：{exc}")
            skip += 1
            continue

        ck = rec["key"]
        ptinfo = coords.get(ck) or {}
        lng = rec.get("school_lng") or ptinfo.get("lng")
        lat = rec.get("school_lat") or ptinfo.get("lat")
        note = f"v1.2 四至几何化（{rec.get('method')}）；" + \
               ("；".join(rec.get("review_flags") or []) or "四边围合、方位一致")
        if hv:
            note += f"；人工复核{ hv['verdict'] }：{hv.get('reason','')}"

        school = db.one(
            "SELECT id FROM school WHERE city_id = :c AND name = :n",
            {"c": city_id, "n": rec["name"]})
        if school:
            school_id = school["id"]
            if not args.dry_run:
                db.execute(
                    """UPDATE school SET district = :d, short_name = COALESCE(:sn, short_name),
                       lng = COALESCE(:lng, lng), lat = COALESCE(:lat, lat),
                       geocode_status = CASE WHEN :lng IS NULL THEN geocode_status ELSE 'ok' END,
                       data_year = :y
                       WHERE id = :id""",
                    {"d": rec["district"], "sn": rec.get("short_name"),
                     "lng": lng, "lat": lat, "y": YEAR, "id": school_id})
        else:
            if args.dry_run:
                school_id = 0
            else:
                db.execute(
                    """INSERT INTO school (city_id, name, short_name, level, nature, district,
                           lng, lat, geocode_status, source_id, data_year)
                       VALUES (:c, :n, :sn, 'primary', 'public', :d,
                           :lng, :lat, :gs, :sid, :y)""",
                    {"c": city_id, "n": rec["name"][:120], "sn": (rec.get("short_name") or None),
                     "d": rec["district"], "lng": lng, "lat": lat,
                     "gs": "ok" if lng else "missing", "sid": sid, "y": YEAR})
                school_id = db.one(
                    "SELECT id FROM school WHERE city_id = :c AND name = :n",
                    {"c": city_id, "n": rec["name"][:120]})["id"]

        if not args.dry_run:
            exist = db.one(
                "SELECT id FROM catchment WHERE school_id = :s AND year = :y",
                {"s": school_id, "y": YEAR})
            params = {
                "s": school_id, "y": YEAR, "rt": "road_box",
                "txt": rec["rule_text"], "sid": sid,
                "g": json.dumps(rec["geometry_wgs84"], ensure_ascii=False),
                "note": note[:500], "m": (rec.get("method") or "polygonize")[:20],
            }
            if exist:
                db.execute(
                    """UPDATE catchment SET rule_type = :rt, rule_text = :txt, source_id = :sid,
                       geometry_json = :g, geom_kind = 'official_four_side', confidence = 'official',
                       note = :note, geom_method = :m, geom_updated_at = :ts
                       WHERE id = :id""",
                    {**params, "id": exist["id"], "ts": datetime.now()})
                upd += 1
            else:
                db.execute(
                    """INSERT INTO catchment (school_id, year, rule_type, rule_text, source_id,
                           geometry_json, geom_kind, confidence, note, geom_method, geom_updated_at)
                       VALUES (:s, :y, :rt, :txt, :sid, :g, 'official_four_side', 'official',
                           :note, :m, :ts)""",
                    {**params, "ts": datetime.now()})
                ins += 1
        seen.add(key)

    stat = db.one(
        """SELECT COUNT(*) AS n FROM catchment c JOIN school s ON s.id = c.school_id
           WHERE s.city_id = :cid AND c.geom_kind = 'official_four_side'""",
        {"cid": city_id})
    if failed_note:
        print("人工复核不通过、已下架：", "、".join(failed_note))
    print(f"入库完成：新增 {ins} 条，更新 {upd} 条，跳过 {skip} 条；"
          f"库内 official_four_side 共 {stat['n']} 条" + ("（dry-run 未写库）" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
