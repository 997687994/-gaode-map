# -*- coding: utf-8 -*-
"""人工逐块比对：生成"块 + 底图 + 学校点位 + 公示原文面板"核查图。
只读取 four_side_result.json / zz_roads.json，输出到 data/reports/sample_check/。
"""
import json
import math
import re
import sys
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import shape, Point

ROOT = Path(r"D:\叠图智能地图")
sys.path.insert(0, str(ROOT / "backend"))
from app import config  # noqa: E402
from app.services.coord import ring_wgs84_to_gcj02  # noqa: E402

OUT = ROOT / "data" / "reports" / "sample_check"
OUT.mkdir(parents=True, exist_ok=True)

MAP_W, MAP_H = 800, 800
PANEL_H = 200
FONT_PATH = "C:/Windows/Fonts/msyh.ttc"
if not Path(FONT_PATH).exists():
    FONT_PATH = "C:/Windows/Fonts/simhei.ttf"

KEY = config.AMAP_WEB_KEY
BASE = "https://restapi.amap.com/v3/staticmap"


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_PATH, size)


def simplify_ring(ring: list[list[float]], max_pts: int = 40) -> list[list[float]]:
    """Douglas-Peucker 简化，控制顶点数，避免静态图 URL 超长。"""
    if len(ring) <= max_pts:
        return ring
    g = shape({"type": "Polygon", "coordinates": [ring]})
    tol = 0.0001
    for _ in range(12):
        s = g.simplify(tol, preserve_topology=True)
        coords = list(s.exterior.coords)
        if len(coords) <= max_pts:
            break
        tol *= 1.5
    else:
        step = math.ceil(len(ring) / max_pts)
        return ring[::step]
    out = [[round(x, 6), round(y, 6)] for x, y in coords]
    if out[0] != out[-1]:
        out.append(out[0])
    return out


def zoom_for(lngs: list[float], lats: list[float]) -> int:
    """让块在画面中占 ≥50% 的自动 zoom。"""
    lat = sum(lats) / len(lats)
    w_m = (max(lngs) - min(lngs)) * 111320 * math.cos(math.radians(lat))
    h_m = (max(lats) - min(lats)) * 110540
    res = max(w_m / (MAP_W * 0.5), h_m / (MAP_H * 0.5))  # 米/像素上限
    z = math.log2(156543.03392 * math.cos(math.radians(lat)) / res)
    return int(max(12, min(17, round(z))))


def safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "", s)


def wrap(text: str, width: int) -> list[str]:
    lines, cur = [], ""
    for ch in text:
        cur += ch
        if len(cur) >= width:
            lines.append(cur)
            cur = ""
    if cur:
        lines.append(cur)
    return lines


def main() -> None:
    data = json.loads((ROOT / "data" / "reports" / "four_side_result.json").read_text(encoding="utf-8"))
    rows = [r for r in data["results"] if r["status"] in ("ok", "minor")]
    meta = []

    for i, r in enumerate(rows, start=1):
        ring_wgs = r["geometry_wgs84"]
        ring_gcj = ring_wgs84_to_gcj02(ring_wgs)
        ring_s = simplify_ring(ring_gcj)
        lngs = [p[0] for p in ring_gcj]
        lats = [p[1] for p in ring_gcj]
        cx, cy = sum(lngs) / len(lngs), sum(lats) / len(lats)
        zoom = zoom_for(lngs, lats)

        pts = ";".join(f"{x},{y}" for x, y in ring_s)
        paths = f"6,0x1E88E5,0.9,0x1E88E5,0.22:{pts}"
        slng, slat = r["school_lng"], r["school_lat"]
        markers = f"mid,0xE63946,S:{slng},{slat}"

        params = {
            "location": f"{cx},{cy}",
            "zoom": zoom,
            "size": f"{MAP_W}*{MAP_H}",
            "paths": paths,
            "markers": markers,
            "key": KEY,
        }
        resp = None
        for attempt in range(4):
            resp = requests.get(BASE, params=params, timeout=20)
            if "image" in resp.headers.get("Content-Type", ""):
                break
            if "10021" in resp.text or "10004" in resp.text:
                import time
                time.sleep(2 + attempt * 2)
                continue
            raise RuntimeError(f"静态图非图片: {resp.text[:200]}")
        resp.raise_for_status()
        base = Image.open(__import__("io").BytesIO(resp.content)).convert("RGB")
        if base.size != (MAP_W, MAP_H):
            base = base.resize((MAP_W, MAP_H))

        # 校点是否在块内（GCJ02 面）
        poly = shape({"type": "Polygon", "coordinates": [ring_gcj]})
        inside = poly.contains(Point(slng, slat)) or poly.touches(Point(slng, slat))

        # 公示面板
        panel = Image.new("RGB", (MAP_W, PANEL_H), "white")
        d = ImageDraw.Draw(panel)
        title = f"{i:02d}  {r['district']}  {r['short_name'] or r['name']}"
        d.text((16, 12), title, font=font(22), fill="black")
        area = r.get("area_km2")
        flags = r.get("review_flags") or []
        sub = f"面积 {area} km² | 校点在块内：{'是' if inside else '否'} | zoom={zoom}"
        if flags:
            sub += " | flags: " + "；".join(flags)
        d.text((16, 48), sub, font=font(15), fill="#444444")
        lines = wrap(r["rule_text"].replace("\n", " "), 38)[:4]
        y = 84
        for ln in lines:
            d.text((16, y), ln, font=font(17), fill="black")
            y += 28
        if len(lines) < 4:
            d.text((16, y), "（公示原文，未做改写）", font=font(13), fill="#888888")

        canvas = Image.new("RGB", (MAP_W, MAP_H + PANEL_H), "white")
        canvas.paste(base, (0, 0))
        canvas.paste(panel, (0, MAP_H))

        fname = f"{i:02d}_{safe_name(r['district'])}_{safe_name(r['short_name'] or r['name'])}.png"
        canvas.save(OUT / fname)
        meta.append({
            "idx": i, "district": r["district"], "name": r["name"],
            "short": r["short_name"] or r["name"], "area": area,
            "rule": r["rule_text"], "flags": flags, "zoom": zoom,
            "school_inside": bool(inside), "file": fname,
            "bbox_w": max(lngs) - min(lngs), "bbox_h": max(lats) - min(lats),
        })
        print(f"[{i:02d}] {fname}  zoom={zoom} inside={inside}")

    (OUT / "_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("done:", len(meta))


if __name__ == "__main__":
    main()
