# -*- coding: utf-8 -*-
"""为语料里的学校取点位（GCJ-02），产出 data/geo/school_coords.json

铁律 2：取不到就 missing，不许估、不许用行政区中心点顶替。
优先复用库里 school 表已有点位；没有才走高德 place/text（带 0.4s 间隔防 QPS）。

用法：py -3 scripts/geocode_schools.py [--dry-run]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import time
from pathlib import Path

import pymysql
import requests

ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = ROOT / "data" / "corpus"
OUT = ROOT / "data" / "geo" / "school_coords.json"
DSN = dict(host="127.0.0.1", user="root", password="123456", database="smap_v1", charset="utf8mb4")


def read_key() -> str:
    for line in (ROOT / "backend" / ".env").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("AMAP_WEB_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("backend/.env 缺 AMAP_WEB_KEY")


def norm(s: str) -> str:
    s = (s or "").strip().replace(" ", "").replace("　", "")
    s = s.replace("（", "(").replace("）", ")")
    return s


def core(s: str) -> str:
    """去掉常见前后缀，便于同名比对。"""
    s = norm(s)
    for w in ("郑州市", "郑州", "河南", "省"):
        s = s.replace(w, "")
    return s


def similar(a: str, b: str) -> float:
    a, b = core(a), core(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.92
    return difflib.SequenceMatcher(None, a, b).ratio()


def amap_search(key: str, keywords: str) -> list[dict]:
    for attempt in range(3):
        try:
            r = requests.get("https://restapi.amap.com/v3/place/text",
                             params={"key": key, "keywords": keywords, "city": "410100",
                                     "types": "141203", "citylimit": "true",
                                     "offset": 10, "page": 1, "extensions": "base"},
                             timeout=20)
            data = r.json()
            if data.get("status") == "1":
                return data.get("pois") or []
            if "QPS" in (data.get("info") or ""):
                time.sleep(1.2 * (attempt + 1))
                continue
            return []
        except Exception:  # noqa: BLE001
            time.sleep(1.0)
    return []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    files = sorted(CORPUS_DIR.glob("*.json"))
    if not files:
        print("data/corpus 下没有 json，先把语料采回来")
        return 1

    cn = pymysql.connect(**DSN)
    cur = cn.cursor()
    cur.execute("SELECT name, lng, lat, geocode_status, district FROM school")
    db_pts = {(norm(r[4]), core(r[0])): r for r in cur.fetchall()}
    cn.close()

    cache = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    key = read_key()

    stats = {"db": 0, "amap": 0, "missing": 0, "cached": 0}
    todo = []
    for fp in files:
        data = json.loads(fp.read_text(encoding="utf-8"))
        district = data.get("district") or fp.stem
        for s in data.get("schools", []) + data.get("unresolved", []):
            ck = f"{district}|{norm(s['name'])}"
            if ck in cache:
                stats["cached"] += 1
                continue
            todo.append((ck, district, s))

    for ck, district, s in todo:
        name = s["name"]
        db_row = db_pts.get((district, core(name)))
        if db_row and db_row[1] is not None:
            cache[ck] = {"lng": float(db_row[1]), "lat": float(db_row[2]),
                         "status": "ok", "from": "db", "poi_name": db_row[0]}
            stats["db"] += 1
            continue
        if args.dry_run:
            continue
        q = s.get("short_name") or name
        pois = amap_search(key, q)
        time.sleep(0.4)
        best, best_score = None, 0.0
        for p in pois:
            sc = similar(p.get("name", ""), name)
            if p.get("adname") and district and district.replace("回族", "") not in p.get("adname", ""):
                sc -= 0.08
            if sc > best_score:
                best, best_score = p, sc
        if best and best_score >= 0.55:
            lng, lat = (float(x) for x in best["location"].split(","))
            cache[ck] = {"lng": lng, "lat": lat, "status": "ok", "from": "amap",
                         "poi_name": best.get("name"), "address": best.get("address"),
                         "adname": best.get("adname"), "poi_id": best.get("id"),
                         "score": round(best_score, 3)}
            stats["amap"] += 1
        else:
            cache[ck] = {"lng": None, "lat": None, "status": "missing",
                         "from": "amap", "candidates": [p.get("name") for p in pois][:5],
                         "best_score": round(best_score, 3)}
            stats["missing"] += 1

    if not args.dry_run:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    print("点位统计：", stats, "缓存总量", len(cache), "→", OUT)
    miss = [k for k, v in cache.items() if v.get("status") != "ok"]
    if miss:
        print("缺坐标（待核，不上图）：", len(miss))
        for k in miss[:20]:
            print("   ", k)
    return 0


if __name__ == "__main__":
    sys.exit(main())
