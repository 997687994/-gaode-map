# -*- coding: utf-8 -*-
"""取六区行政区边界（高德 district API → 转 WGS84 → data/geo/districts.json）

用途：
1) 校验生成的划片块是否大体落在本区范围内（跨区即判为可疑，不上图）；
2) 四至线延长时作为裁剪容器（避免用全国范围的大框）。

用法：py -3 scripts/fetch_districts.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.coord import gcj02_to_wgs84  # noqa: E402

OUT = ROOT / "data" / "geo" / "districts.json"

# keywords 用 adcode（郑东新区是功能区，没有标准 adcode，按名称查）
DISTRICTS = {
    "410105": "金水区",
    "410102": "中原区",
    "410103": "二七区",
    "410104": "管城回族区",
    "410108": "惠济区",
    "郑东新区": "郑东新区",
}


def read_key() -> str:
    for line in (ROOT / "backend" / ".env").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("AMAP_WEB_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("backend/.env 缺 AMAP_WEB_KEY")


def fetch(keyword: str, key: str) -> list[list[list[float]]]:
    """返回 WGS84 多边形列表（每个多边形是一圈坐标）。"""
    data = None
    for attempt in range(4):
        r = requests.get("https://restapi.amap.com/v3/config/district",
                         params={"keywords": keyword, "subdistrict": 0,
                                 "extensions": "all", "key": key}, timeout=30)
        data = r.json()
        if data.get("status") == "1":
            break
        info = data.get("info") or ""
        if "QPS" in info or "LIMIT" in info:
            time.sleep(1.5 * (attempt + 1))
            continue
        raise RuntimeError(f"高德 district 失败：{info}")
    if not data or data.get("status") != "1":
        raise RuntimeError(f"高德 district 重试仍失败：{data.get('info') if data else 'no resp'}")
    ds = data.get("districts") or []
    if not ds:
        raise RuntimeError(f"keywords {keyword} 无返回")
    d = ds[0]
    polyline = d.get("polyline") or ""
    rings = []
    for chunk in polyline.split("|"):
        ring = []
        for pair in chunk.split(";"):
            if not pair.strip():
                continue
            lng_s, lat_s = pair.split(",")
            lng, lat = gcj02_to_wgs84(float(lng_s), float(lat_s))
            ring.append([round(lng, 6), round(lat, 6)])
        if len(ring) >= 4:
            rings.append(ring)
    if not rings:
        raise RuntimeError(f"{keyword} polyline 为空（status={data.get('status')}, info={data.get('info')}）")
    return d.get("name") or keyword, rings


def main() -> int:
    key = read_key()
    out = {}
    for keyword, name in DISTRICTS.items():
        if name == "郑东新区":
            # 郑东新区是功能区，高德行政区划里没有它的面；用外包框兜底（只做容器，不做"是否出区"判据）
            out[name] = {"adcode": "410100", "amap_name": "郑东新区(功能区,无面)",
                         "coord_sys": "wgs84", "rings": [],
                         "bbox": [113.63, 34.70, 113.95, 34.87]}
            print("  [ok] 郑东新区 无行政面 → 用外包框兜底")
            continue
        real_name, rings = fetch(keyword, key)
        out[name] = {"adcode": keyword, "amap_name": real_name,
                     "coord_sys": "wgs84", "rings": rings}
        pts = sum(len(r) for r in rings)
        print(f"  [ok] {name} {keyword} 环 {len(rings)} 点 {pts}")
        time.sleep(1.2)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"写入 {OUT}（{OUT.stat().st_size/1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

