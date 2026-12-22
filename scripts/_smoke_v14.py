# -*- coding: utf-8 -*-
"""v1.4 冒烟：加载页面，打印关键状态与 JS 错误，确认双模式/选校器/按区浏览没炸"""
from __future__ import annotations

import json
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/"


def main() -> int:
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome", headless=True,
                               args=["--use-gl=angle", "--enable-unsafe-swiftshader"])
        page = b.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        errs: list[str] = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.on("console", lambda m: errs.append("console:" + m.text) if m.type == "error" else None)
        page.goto(URL, wait_until="load", timeout=60000)
        page.wait_for_timeout(6000)
        st = page.evaluate("() => window.__ui.state()")
        keys = ["rightMode", "rightItems", "rankItems", "rankTotal", "chips", "catalogTotal",
                "dirOpen", "dirItems", "blocksDrawn", "blocksTotal", "levelCounts"]
        print(json.dumps({k: st.get(k) for k in keys}, ensure_ascii=False))
        print("districts:", st.get("dirDistricts"))
        # 选校器
        ids = page.evaluate("() => window.__ui.pick('伊河路')")
        page.wait_for_timeout(800)
        print("picker:", ids, "open:", page.evaluate("() => window.__ui.state().pickerOpen"))
        page.evaluate("(id) => window.__ui.pickSchool(id)", ids[0] if ids else 0)
        page.wait_for_timeout(2500)
        s1 = page.evaluate("() => window.__ui.state()")
        print("after pick:", {k: s1.get(k) for k in ["chips", "rightMode", "rightItems", "condSchools", "condHits"]})
        page.screenshot(path="D:/叠图智能地图/data/reports/ui_check/_smoke_pick.png")
        # 按区浏览
        page.click("#dirToggle")
        page.wait_for_timeout(600)
        print("dir items(all):", page.evaluate("() => window.__ui.state().dirItems"))
        page.evaluate("() => window.__ui.expandDistrict('金水区')")
        page.wait_for_timeout(500)
        n_jinshui = page.locator('[data-testid="dir-school"][data-level]').count()
        print("dir rows after expand:", n_jinshui)
        page.evaluate("() => window.__ui.setDirFilter('official')")
        page.wait_for_timeout(400)
        print("official rows:", page.evaluate("() => window.__ui.state().dirItems"),
              page.locator('[data-testid="dir-school"]').count())
        page.screenshot(path="D:/叠图智能地图/data/reports/ui_check/_smoke_dir.png")
        print("errors:", errs[:5])
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
