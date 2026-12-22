# -*- coding: utf-8 -*-
"""v1.4 冒烟 2：榜单点击 / D 级复制检索词 / 清空回全城"""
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

        # 榜单第 1 条
        first = page.locator('[data-testid="rank-item"]').first
        print("rank1:", first.inner_text().replace("\n", " | "))
        first.click()
        page.wait_for_timeout(3000)
        st = page.evaluate("() => window.__ui.state()")
        print("after rank click:", {k: st.get(k) for k in
              ["rightMode", "chips", "selectedSchoolId", "selectedLevel", "detailOpen", "lastFlyTarget", "zoom"]})
        page.screenshot(path="D:/叠图智能地图/data/reports/ui_check/_smoke_rank.png")

        # D 级：按区浏览 → 只看无资料 → 第一所
        page.click("#dirToggle")
        page.click('[data-testid="dir-filters"] button[data-f="none"]')
        page.wait_for_timeout(600)
        drow = page.locator('[data-testid="dir-school"]').first
        print("D row:", drow.inner_text().replace("\n", " | "))
        drow.click()
        page.wait_for_timeout(3000)
        st2 = page.evaluate("() => window.__ui.state()")
        print("after D click:", {k: st2.get(k) for k in ["rightMode", "chips", "detailOpen", "detailTestids"]})
        txt = page.locator('[data-testid="search-term"]').inner_text() if page.locator('[data-testid="search-term"]').count() else ""
        print("term:", txt)
        page.locator('[data-testid="copy-term"]').first.click()
        page.wait_for_timeout(900)
        print("btn:", page.locator('[data-testid="copy-term"]').first.inner_text())
        page.screenshot(path="D:/叠图智能地图/data/reports/ui_check/_smoke_d.png")

        # 清空 chips → 回榜单 + 回全城
        page.evaluate("() => { const st = window.__ui.state(); st.sel.forEach(id => window.__ui.selectSchool(id)); }")
        for _ in range(5):
            btn = page.locator('[data-testid="chip"] .x').first
            if not btn.count():
                break
            btn.click()
            page.wait_for_timeout(700)
        st3 = page.evaluate("() => window.__ui.state()")
        print("after clear:", {k: st3.get(k) for k in ["chips", "rightMode", "rightItems", "zoom"]})
        print("errors:", errs[:6])
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
