# -*- coding: utf-8 -*-
"""v1.4 前端验收 · 右栏双模式 + 左栏选校器（headless Chrome 真机跑）

验收项（用户定稿，全绿才交）：
  ① 首屏右栏条目数 = 榜单条数（≤20），断言 ≠239
  ② 左栏选 2 所学校 → chips 出现 2 个、右栏切"条件(2)"、只 2 条 + 命中住宅
  ③ 点榜单第 1 条 → 地图飞到该校并打开详情卡
  ④ 按区浏览展开「金水区」→ 条目数 = 该区小学数
  ⑤ 筛选「只看四至」→ 只剩全城 A 级条数（2026 语料后为 32）
  ⑥ D 级详情卡出现「复制检索词」按钮，点击后剪贴板有值（文本非空）
  ⑦ 原有 3D / 红绿四态 / AI 研判继续通过
附加：无 JS 错误 / 初中关闭 / 无高德外链 / 清空条件回榜单并回全城

产物：data/reports/ui_check_v14/*.png、result.json、核对表.md
用法：py -3 scripts/verify_v14_ui.py [--url http://127.0.0.1:8000/] [--headed]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "reports" / "ui_check_v14"
OUT.mkdir(parents=True, exist_ok=True)

rows: list[dict] = []
shots: dict[str, str] = {}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def shot(page, name: str) -> Path:
    p = OUT / name
    page.screenshot(path=str(p), full_page=False)
    shots[name] = sha(p)
    return p


def rec(item: str, action: str, expect: str, actual: str, ok: bool, png: str = "") -> None:
    rows.append({"item": item, "action": action, "expect": expect,
                 "actual": actual, "pass": bool(ok), "screenshot": png})
    print(("  [PASS] " if ok else "  [FAIL] ") + f"{item} {action} -> {actual}")


def state(page) -> dict:
    return page.evaluate("() => (window.__ui && window.__ui.state) ? window.__ui.state() : {}")


def api_json(base: str, path: str) -> dict:
    url = quote(base.rstrip("/") + path, safe=":/?&=%#,")
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))["data"]


def api_post(base: str, path: str, payload: dict) -> dict:
    req = urllib.request.Request(base.rstrip("/") + path,
                                data=json.dumps(payload).encode("utf-8"),
                                headers={"Content-Type": "application/json;charset=utf-8"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))["data"]


def pick_two_with_hits(base: str, schools: list[dict], want_hits: bool) -> list[int]:
    """挑两所有几何、且（最好）附近有收录住宅的学校，作为"选 2 所学校"的样本。"""
    scored = []
    for s in schools[:60]:
        try:
            d = api_post(base, "/api/search", {
                "city_id": 1, "levels": ["primary"],
                "items": [{"school_id": s["id"], "radius_m": 2000}],
                "global_radius_m": 2000, "mode": "any", "has_clue": False, "limit": 50})
            n = len(d.get("residences") or [])
        except Exception:  # noqa: BLE001
            n = 0
        scored.append((n, s["id"]))
    scored.sort(reverse=True)
    if want_hits and scored and scored[0][0] > 0:
        return [scored[0][1], scored[1][1] if len(scored) > 1 else scored[0][1]]
    return [scored[-1][1], scored[-2][1]] if len(scored) > 1 else [scored[0][1]]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000/")
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    # ---- 入库基准（一切断言对着接口真值，不写死魔法数字）----
    blocks = [b for b in api_json(args.url, "/api/blocks?city_name=郑州&level=primary")["blocks"]
              if b.get("poly")]
    want_geom = len(blocks)
    lv_count = {}
    for b in blocks:
        lv_count[b.get("level") or "?"] = lv_count.get(b.get("level") or "?", 0) + 1
    catalog = api_json(args.url, "/api/catalog?city_name=郑州")
    rank = api_json(args.url, "/api/ranking/schools?city_name=郑州&limit=20")
    official = (catalog["levels"].get("A") or 0) + (catalog["levels"].get("B") or 0)
    jinshui = next((d for d in catalog["districts"] if d["name"] == "金水区"), None)
    print(f"入库几何 {want_geom}（{lv_count}）｜目录 {catalog['total']} 所｜"
          f"四至 {official}｜榜单 {rank['total']} 条｜金水 {jinshui['total'] if jinshui else '?'} 所")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=not args.headed,
                                     args=["--use-gl=angle", "--enable-unsafe-swiftshader"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                  permissions=["clipboard-read", "clipboard-write"])
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.url, wait_until="load", timeout=60000)

        t0 = time.time()
        st: dict = {}
        while time.time() - t0 < 60:
            st = state(page) or {}
            if (st.get("blocksDrawn") or 0) >= min(want_geom, 1) and st.get("rankItems"):
                break
            page.wait_for_timeout(700)

        # ---------- ① 首屏右栏条目数 = 榜单条数（≠239） ----------
        right_items = page.locator('[data-testid="rank-item"]').count()
        p1 = shot(page, "01_首屏_右栏榜单.png")
        ok1 = (st.get("rightMode") == "rank" and right_items == st.get("rankItems") == rank["total"]
               and right_items <= 20 and right_items != want_geom)
        rec("① 首屏右栏条数", "统计 rank-item DOM 与 state.rankItems",
            f"= 榜单条数 {rank['total']}（≤20，且 ≠ 全量几何 {want_geom}）",
            f"dom={right_items} state={st.get('rankItems')} total={st.get('rankTotal')} "
            f"mode={st.get('rightMode')}", ok1, p1.name)
        rec("① 榜单口径提示", "读右栏说明文案", "含『非官方排名』",
            f"{(page.locator('#rightNote').inner_text() or '')[:40]}",
            "非官方排名" in (page.locator('#rightNote').inner_text() or ''), p1.name)
        rec("① 几何仍全量上图", "读 blocksDrawn/blocksTotal", f"={want_geom}",
            f"drawn={st.get('blocksDrawn')} total={st.get('blocksTotal')}",
            st.get("blocksDrawn") == st.get("blocksTotal") == want_geom, p1.name)

        # ---------- ② 选 2 所学校 → 条件(2) ----------
        sampled = pick_two_with_hits(args.url, [
            {"id": b["school_id"]} for b in blocks], want_hits=True)
        expect_hits = len(api_post(args.url, "/api/search", {
            "city_id": 1, "levels": ["primary"],
            "items": [{"school_id": i, "radius_m": 2000} for i in sampled],
            "global_radius_m": 2000, "mode": "any", "has_clue": True, "limit": 200}).get("residences") or [])
        page.evaluate("() => window.__ui.setRightMode('rank')")
        for sid in sampled:
            page.evaluate("(sid) => window.__ui.selectSchool(sid)", sid)
            page.wait_for_timeout(1600)
        page.wait_for_timeout(2200)
        s2 = state(page)
        chips = page.locator('[data-testid="chip"]').count()
        cond_btn = page.locator('[data-testid="seg-cond"]').inner_text().replace("\n", " ")
        cond_schools = page.locator('[data-testid="cond-title"]').count()
        cond_hits = page.locator('[data-testid="cond-res"]').count()
        p2 = shot(page, "02_选两校_条件模式.png")
        ok2 = (chips == 2 and s2.get("rightMode") == "cond" and s2.get("rightItems") == 2 + expect_hits
               and cond_hits == expect_hits and cond_schools >= 1)
        rec("② 选 2 所学校", f"selectSchool({sampled})",
            f"chips=2 + 右栏 cond + 只 {2}+{expect_hits} 条（不再 239）",
            f"chips={chips} mode={s2.get('rightMode')} seg={cond_btn} items={s2.get('rightItems')} "
            f"hits={cond_hits}", ok2, p2.name)

        # ---------- ③ 点榜单第 1 条 → 飞 + 详情 ----------
        page.evaluate("() => window.__ui.setRightMode('rank')")
        page.wait_for_timeout(400)
        first = page.locator('[data-testid="rank-item"]').first
        rank_no = first.get_attribute("data-rank")
        rank_sid = int(first.get_attribute("data-school-id") or 0)
        before = state(page)
        first.click()
        page.wait_for_timeout(3200)
        after = state(page)
        detail_open = page.locator('[data-testid="block-detail"]').is_visible()
        moved = (before.get("center") != after.get("center")) or (before.get("zoom") != after.get("zoom"))
        fly = (after.get("lastFlyTarget") or {}).get("schoolId")
        p3 = shot(page, "03_榜单首条_飞校开卡.png")
        rec("③ 点榜单第 1 条", f"rank#{rank_no} school_id={rank_sid}",
            "地图飞到该校 + 详情卡打开",
            f"moved={moved} zoom={after.get('zoom')} fly={fly} detail={detail_open}",
            moved and detail_open and fly == rank_sid, p3.name)

        # ---------- ④ 按区浏览展开金水区 ----------
        page.evaluate("() => window.__ui.setRightMode('rank')")
        page.click("#dirToggle")
        page.wait_for_timeout(500)
        page.evaluate("() => window.__ui.setDirFilter('all')")
        page.evaluate("() => window.__ui.expandDistrict('金水区')")
        page.wait_for_timeout(700)
        n_jinshui = page.evaluate("""() => {
            const sub = document.querySelector('.dirsub[data-district="金水区"]');
            return sub ? sub.querySelectorAll('[data-testid="dir-school"]').length : 0;
        }""")
        p4 = shot(page, "04_按区浏览_金水区展开.png")
        rec("④ 按区浏览", "展开「金水区」数 dir-school",
            f"= 该区小学数 {jinshui['total'] if jinshui else '?'}",
            f"{n_jinshui} 条", bool(jinshui) and n_jinshui == jinshui["total"], p4.name)

        # ---------- ⑤ 筛选只看四至 ----------
        page.click('[data-testid="dir-filters"] button[data-f="official"]')
        page.wait_for_timeout(700)
        n_official = page.locator('[data-testid="dir-school"]').count()
        st5 = state(page)
        p5 = shot(page, "05_只看四至.png")
        rec("⑤ 只看四至", "点筛选「只看四至」数 dir-school",
            f"= 全城四至 {official} 条", f"{n_official} 条（state={st5.get('dirItems')}）",
            n_official == official == st5.get("dirItems"), p5.name)

        # ---------- ⑥ D 级详情卡：复制检索词 ----------
        page.click('[data-testid="dir-filters"] button[data-f="none"]')
        page.wait_for_timeout(700)
        d_row = page.locator('[data-testid="dir-school"][data-level="D"]').first
        d_row.scroll_into_view_if_needed()
        d_row.click()
        page.wait_for_timeout(3200)
        term = ""
        if page.locator('[data-testid="search-term"]').count():
            term = page.locator('[data-testid="search-term"]').first.inner_text().strip()
        btn = page.locator('[data-testid="copy-term"]').first
        has_btn = btn.count() > 0
        clip = ""
        if has_btn:
            btn.click()
            page.wait_for_timeout(900)
            try:
                clip = page.evaluate("() => navigator.clipboard.readText()")
            except Exception:  # noqa: BLE001
                clip = ""
        p6 = shot(page, "06_D级_复制检索词.png")
        ok6 = has_btn and bool(term) and (clip.strip() == term or len(clip.strip()) > 4)
        rec("⑥ D 级复制检索词", "点 D 级条目 → 读按钮 → 点击 → 读剪贴板",
            "按钮存在 + 检索词非空 + 剪贴板有值",
            f"btn={has_btn} term={term[:34]} clip={clip[:34]}", ok6, p6.name)
        rec("⑥ D 级黄条仍在", "读 detail-notice-warn",
            "含「非该校划片」/「待核」",
            f"{(page.locator('#bdBanner').inner_text() or '')[:40]}",
            any(k in (page.locator('#bdBanner').inner_text() or '') for k in ("非该校划片", "待核")), p6.name)

        # ---------- ⑦ 原有能力回归 ----------
        page.click('[data-testid="btn-3d"]')
        page.wait_for_timeout(2800)
        st3 = state(page)
        p7 = shot(page, "07_3D倾斜.png")
        rec("⑦ 3D 切换", "点 [btn-3d]", "pitch>0",
            f"pitch={st3.get('pitch')} bearing={st3.get('bearing')}",
            (st3.get("pitch") or 0) > 0, p7.name)
        page.click('[data-testid="btn-2d"]')
        page.wait_for_timeout(1500)

        page.locator('[data-testid="btn-test"]').click()
        cnt = None
        t6 = time.time()
        while time.time() - t6 < 40:
            cnt = page.evaluate("""() => {
                const box = document.querySelector('[data-testid="test-counts"]');
                if (!box) return null;
                const g = k => { const el = box.querySelector('[data-count="'+k+'"]');
                                 return el ? el.textContent.trim() : null; };
                return {in: g('in'), estimate: g('estimate'), out: g('out'), unknown: g('unknown')};
            }""")
            if cnt and (int(cnt['in'] or 0) + int(cnt['estimate'] or 0) + int(cnt['out'] or 0)) > 0:
                break
            page.wait_for_timeout(350)
        p8 = shot(page, "08_红绿四态.png")
        nums = [int(v) for v in (cnt or {}).values() if v and v.isdigit()]
        rec("⑦ 红绿四态", "点 [btn-test] 轮询计数", "四行都有数且合计>0",
            f"{cnt}", bool(cnt) and len(nums) == 4 and sum(nums) > 0, p8.name)

        page.locator('[data-testid="btn-ai"]').click()
        t_ai = time.time()
        ai: dict = {}
        while time.time() - t_ai < 150:
            ai = state(page) or {}
            if ai.get("aiStatus") in ("done", "degraded", "error"):
                break
            page.wait_for_timeout(1200)
        p9 = shot(page, "09_AI研判.png")
        ai_text = (ai.get("aiText") or "").strip()
        ai_note = (ai.get("aiNotice") or "").strip()
        rec("⑦ AI 研判", "点 [btn-ai] 等待",
            "有结论或明确降级文案",
            f"status={ai.get('aiStatus')} {time.time()-t_ai:.0f}s text={ai_text[:30]}…",
            ai.get("aiStatus") in ("done", "degraded") and (len(ai_text) > 10 or len(ai_note) > 5), p9.name)
        close = page.locator('[data-testid="ai-close"]')
        if close.count():
            close.first.click()
            page.wait_for_timeout(600)

        # ---------- 附加：清空条件回榜单 + 回全城 ----------
        while page.locator('[data-testid="chip"] .x').count():
            page.locator('[data-testid="chip"] .x').first.click()
            page.wait_for_timeout(700)
        page.wait_for_timeout(1800)
        st9 = state(page)
        p10 = shot(page, "10_清空条件_回榜单全城.png")
        rec("⑩ 清空条件", "删光 chips", "回榜单模式 + 回全城 + chips=0",
            f"mode={st9.get('rightMode')} chips={st9.get('chips')} zoom={st9.get('zoom')} "
            f"items={st9.get('rightItems')}",
            st9.get("chips") == 0 and st9.get("rightMode") == "rank"
            and st9.get("rightItems") == rank["total"] and (st9.get("zoom") or 99) <= 12, p10.name)

        lv = (state(page) or {}).get("levelsEnabled") or {}
        rec("⑩ 初中关闭", "读 levelsEnabled", "junior=False / primary=True",
            f"{lv}", lv.get("junior") is False and lv.get("primary") is True, p1.name)
        n_ext = page.locator('a[href*="ditu.amap.com"]').count()
        rec("⑩ 无高德外链", "查 a[href*=ditu.amap.com]", "0 个", f"{n_ext} 个", n_ext == 0, p1.name)
        js_err = "; ".join(errors[:3])
        rec("⑩ 无 JS 错误", "监听 pageerror", "0 个", js_err or "0 个", not errors, p1.name)

        browser.close()

    passed = sum(1 for r in rows if r["pass"])
    result = {"url": args.url, "version": "1.5.0", "passed": passed, "total": len(rows),
              "db_geom": want_geom, "level_counts_db": lv_count,
              "catalog_total": catalog["total"], "official_total": official,
              "rank_total": rank["total"], "jinshui_total": jinshui["total"] if jinshui else None,
              "screens": shots, "rows": rows, "js_errors": errors,
              "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    (OUT / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    md = ["# v1.4 前端验收 · 右栏双模式 / 左栏选校器 逐项核对表", "",
          f"- 执行时间：{result['time']}",
          f"- 页面：{args.url}（headless Chrome 1440×900，剪贴板权限已授予）",
          f"- 入库几何：{want_geom} 条（A{lv_count.get('A', 0)} / B{lv_count.get('B', 0)} / "
          f"C{lv_count.get('C', 0)} / D{lv_count.get('D', 0)}）；目录 {catalog['total']} 所；"
          f"榜单 {rank['total']} 条；四至 {official} 所；金水 {result['jinshui_total']} 所",
          f"- 结果：**{passed}/{len(rows)} 通过**", "",
          "| 项 | 点了什么 | 期望 | 实际 | 结果 | 截图 |", "| --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        md.append(f"| {r['item']} | {r['action']} | {r['expect']} | {r['actual']} | "
                  f"{'✅' if r['pass'] else '❌'} | {r['screenshot']} |")
    if js_err:
        md += ["", "## JS 错误", "", "```", *js_err.split("; ")[:5], "```"]
    (OUT / "核对表.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print(f"\n合计 {len(rows)} 项：PASS {passed} / FAIL {len(rows)-passed}")
    print(f"  截图与核对表：{OUT}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
