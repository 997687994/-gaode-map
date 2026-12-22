# -*- coding: utf-8 -*-
"""拉取郑州全域带名路网（highway / railway / waterway）几何，落地本地缓存（v1.2 C-10）

为什么三类都要：郑州小学划片的"四至"边界经常是铁路（陇海铁路、京广铁路）、
河渠（运河、七里河、金水河），只拉 highway 会围不出面。

产出：
  data/osm/zz_roads_raw.json    Overpass 原始响应（可重复解析，不再联网）
  data/osm/zz_roads.json        归一化：{name, kind, subtype, pts:[[lng,lat],...]}

用法：py -3 scripts/fetch_osm_roads.py [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "osm"
RAW = OUT_DIR / "zz_roads_raw.json"
NORM = OUT_DIR / "zz_roads.json"

# 郑州全域（含六区 + 外围乡镇），S,W,N,E
BBOX = (34.50, 113.30, 34.98, 114.00)

MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

QUERY = """
[out:json][timeout:900];
(
  way["highway"]["name"]({bbox});
  way["railway"]["name"]({bbox});
  way["waterway"]["name"]({bbox});
);
out geom;
""".replace("{bbox}", "{s},{w},{n},{e}".format(s=BBOX[0], w=BBOX[1], n=BBOX[2], e=BBOX[3]))


def fetch() -> dict:
    body = {"data": QUERY}
    last_err = None
    for attempt in range(1, 4):
        for url in MIRRORS:
            try:
                t0 = time.time()
                r = requests.post(url, data=body, timeout=600,
                                  headers={"User-Agent": "zz-school-map/1.2 (catchment geometry)"})
                if r.status_code != 200:
                    last_err = f"{url} HTTP {r.status_code}: {r.text[:200]}"
                    print(f"  [warn] {last_err}")
                    continue
                data = r.json()
                els = data.get("elements", [])
                if len(els) < 1000:
                    last_err = f"{url} 只返回 {len(els)} 个元素，疑似限流/残缺"
                    print(f"  [warn] {last_err}")
                    continue
                print(f"  [ok] {url} 元素 {len(els)}，耗时 {time.time()-t0:.1f}s")
                return data
            except Exception as exc:  # noqa: BLE001
                last_err = f"{url} {type(exc).__name__}: {exc}"
                print(f"  [warn] {last_err}")
        if attempt < 3:
            print(f"  第 {attempt} 轮失败，10s 后重试")
            time.sleep(10)
    raise SystemExit(f"全部镜像失败：{last_err}")


def normalize(raw: dict) -> list[dict]:
    out = []
    for el in raw.get("elements", []):
        if el.get("type") != "way":
            continue
        tags = el.get("tags") or {}
        name = (tags.get("name") or "").strip()
        if not name or not (el.get("geometry") or []):
            continue
        if "highway" in tags:
            kind, subtype = "highway", tags.get("highway")
        elif "railway" in tags:
            kind, subtype = "railway", tags.get("railway")
        elif "waterway" in tags:
            kind, subtype = "waterway", tags.get("waterway")
        else:
            continue
        pts = [[round(float(p["lon"]), 6), round(float(p["lat"]), 6)]
               for p in el["geometry"] if "lon" in p and "lat" in p]
        if len(pts) < 2:
            continue
        out.append({"id": el.get("id"), "name": name, "kind": kind,
                    "subtype": subtype, "pts": pts})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="忽略已有缓存重新拉取")
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if RAW.exists() and not args.force:
        print(f"已有缓存 {RAW}（{RAW.stat().st_size/1e6:.1f} MB），直接归一化（--force 可重拉）")
        raw = json.loads(RAW.read_text(encoding="utf-8"))
    else:
        print("拉取 Overpass：", QUERY.replace("\n", " ")[:120], "...")
        raw = fetch()
        RAW.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    ways = normalize(raw)
    NORM.write_text(json.dumps(ways, ensure_ascii=False), encoding="utf-8")

    by_kind = {}
    for w in ways:
        by_kind[w["kind"]] = by_kind.get(w["kind"], 0) + 1
    names = {w["name"] for w in ways}
    print(f"归一化完成：way {len(ways)} 条，去重路名 {len(names)} 个，分类 {by_kind}")
    print(f"  {RAW.name} {RAW.stat().st_size/1e6:.1f} MB")
    print(f"  {NORM.name} {NORM.stat().st_size/1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
