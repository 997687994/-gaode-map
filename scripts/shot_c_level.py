# -*- coding: utf-8 -*-
"""补一张 C 级（清单估算/部分边界）单校截图，用于交付核对"""
import json
import urllib.request
from urllib.parse import quote
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/reports/ui_check"

url = quote("http://127.0.0.1:8000/api/blocks?city_name=郑州&level=primary", safe=":/?&=%#,")
blocks = json.loads(urllib.request.urlopen(url, timeout=60).read())["data"]["blocks"]
c_all = [b for b in blocks if b.get("level") == "C"]
c_units = [b for b in c_all if (b.get("basis") or "").startswith("公示小区")]
c_part = [b for b in c_all if not (b.get("basis") or "").startswith("公示小区")]
targets = [c_units[0], c_part[0]]

with sync_playwright() as pw:
    br = pw.chromium.launch(channel="chrome", headless=True,
                            args=["--use-gl=angle", "--enable-unsafe-swiftshader"])
    pg = br.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    pg.goto("http://127.0.0.1:8000/", wait_until="load", timeout=60000)
    pg.wait_for_function("() => window.__ui && window.__ui.state().blocksDrawn > 0", timeout=60000)
    pg.wait_for_timeout(2500)
    for i, b in enumerate(targets, start=1):
        pg.evaluate("(sid) => window.__ui.selectSchool(sid)", b["school_id"])
        pg.wait_for_timeout(2600)
        name = f"09_C级核对_{i}_{'清单估算' if b.get('level_detail')=='units' else '部分边界'}.png"
        pg.screenshot(path=str(OUT / name))
        print("saved", name, "|", b["school_name"], b["level_detail"], b.get("radius_m"), b.get("area_km2"))
    br.close()
