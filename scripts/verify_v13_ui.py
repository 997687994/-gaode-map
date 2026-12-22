# -*- coding: utf-8 -*-
"""v1.3 前端验收（四级出图版）· headless Chrome + playwright 真机跑

验收项（用户定稿）：
  ① 首屏几何可见总数 = 实际入库数（约 210，绝不许 ≤26），A/B/C/D 四个等级角标都出现
  ② 列表 D 级项显示"无资料"角标；点开后详情卡有黄条提醒（非该校划片）
  ③ 点一所 A 级校 → 飞到该校块；点一所 D 级校 → 飞到该校估算圆
  ④ 3D 切换有可见差异（pitch>0 且截图像素哈希不同）
  ⑤ AI 研判出结论或明确降级文案（不允许静默）
  ⑥ 红绿四态计数与图上几何一致（in/estimate/out/unknown 四行，合计>0）
  ⑦ 抽 5 所 D 级学校逐个截图人工核对（圆 + 校点 + 说明）
  附加：回到全城 / 初中关闭 / 无高德外链 / 无 JS 错误

产物：data/reports/ui_check/*.png、result.json、核对表.md
用法：py -3 scripts/verify_v13_ui.py [--url http://127.0.0.1:8000/] [--headed]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "reports" / "ui_check"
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
    from urllib.parse import quote
    url = quote(base.rstrip("/") + path, safe=":/?&=%#,")
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000/")
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    # 以入库数据为基准（不做"脚本里写死 26"这种自证）
    db_blocks = api_json(args.url, "/api/blocks?city_name=郑州&level=primary")["data"]["blocks"]
    # 只有带几何的块/圆会上图；缺资料占位块（poly=null）只出现在列表里
    db_blocks = [b for b in db_blocks if b.get("poly")]
    want = len(db_blocks)
    by_level: dict[str, list[dict]] = {"A": [], "B": [], "C": [], "D": []}
    for b in db_blocks:
        lv = b.get("level") or "?"
        by_level.setdefault(lv, []).append(b)
    print(f"入库几何 {want} 条：A={len(by_level['A'])} B={len(by_level['B'])} "
          f"C={len(by_level['C'])} D={len(by_level['D'])}")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=not args.headed,
                                     args=["--use-gl=angle", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.url, wait_until="load", timeout=60000)

        # ---------- ① 首屏几何总数 ----------
        t0 = time.time()
        st: dict = {}
        while time.time() - t0 < 60:
            try:
                st = state(page) or {}
            except Exception:  # noqa: BLE001
                st = {}
            if (st.get("blocksDrawn") or 0) >= min(want, 1):
                break
            page.wait_for_timeout(600)
        drawn, total = st.get("blocksDrawn"), st.get("blocksTotal")
        p1 = shot(page, "01_初始全览_四级几何.png")
        ok1 = drawn == want and total == want
        rec("① 首屏几何总数", "打开页面等渲染完成",
            f"blocksDrawn=blocksTotal=入库数 {want}（不许 ≤26）",
            f"drawn={drawn} total={total} zoom={st.get('zoom')} center={st.get('center')}", ok1, p1.name)

        labels = page.locator('[data-testid="block-label"]').count()
        rec("① 几何标签数", "统计 block-label DOM", f"≈{want} 个",
            f"{labels} 个", abs(labels - want) <= max(3, int(want * 0.05)), p1.name)

        badges = page.evaluate("""() => {
            const out = {};
            document.querySelectorAll('[data-testid="level-badge"]').forEach(el => {
                const k = el.getAttribute('data-level') || '?';
                out[k] = (out[k] || 0) + 1;
            });
            return out;
        }""")
        has_abcd = all(k in badges for k in ("A", "B", "C", "D") if by_level.get(k))
        rec("① 四级角标", "统计列表 level-badge 的 data-level 分布",
            f"A/B/C/D 都要出现（A{len(by_level['A'])} B{len(by_level['B'])} "
            f"C{len(by_level['C'])} D{len(by_level['D'])}）",
            f"{badges}", has_abcd, p1.name)

        legend = page.evaluate("""() => {
            const box = document.querySelector('[data-testid="legend"]');
            return box ? Array.from(box.querySelectorAll('[data-level],[data-testid="legend-item"]'))
                          .map(e => e.textContent.trim().slice(0, 12)) : null;
        }""")
        rec("① 图例五项", "读 legend 子项", "5 项（四至/描点/估算/无资料/住宅）",
            f"{legend}", bool(legend) and len(legend) >= 5, p1.name)

        # ---------- ② D 级：角标 + 黄条 ----------
        d_item = None
        n_items = page.locator('[data-testid="list-school"]').count()
        for i in range(n_items):
            el = page.locator('[data-testid="list-school"]').nth(i)
            if (el.get_attribute("data-level") or "") == "D":
                d_item = el
                break
        if d_item is None:
            rec("② D 级列表项", "查找 data-level=D 的列表项", "存在 D 级校", "未找到", False, p1.name)
        else:
            d_sid = d_item.get_attribute("data-school-id")
            badge_txt = d_item.locator('[data-testid="level-badge"]').inner_text().strip()
            flag = d_item.locator('[data-testid="level-flag"]').count()
            d_item.scroll_into_view_if_needed()
            d_item.click()
            page.wait_for_timeout(2800)
            banner = ""
            try:
                banner = page.locator('[data-testid="detail-notice-warn"]').inner_text()
            except Exception:  # noqa: BLE001
                banner = ""
            p2 = shot(page, "02_D级_无资料角标与黄条.png")
            rec("② D 级列表项", f"点 school_id={d_sid}", "角标文案=无资料 + !图标",
                f"badge={badge_txt} flag={flag}", badge_txt == "无资料" and flag >= 1, p2.name)
            rec("② D 级黄条", "读详情卡黄条", "含『非该校划片』的估算说明",
                f"{banner[:70]}", "非该校划片" in banner, p2.name)
            st_d = state(page)
            rec("③ 点 D 级飞圆", "读 lastFlyTarget / center", "lastFlyTarget.level=D 且视野变化",
                f"fly={st_d.get('lastFlyTarget')} zoom={st_d.get('zoom')} cnt={len(st_d.get('center') or [])}",
                (st_d.get("lastFlyTarget") or {}).get("level") == "D", p2.name)

        # ---------- ③ 点 A 级校 → 飞块 ----------
        a_item = None
        for i in range(n_items):
            el = page.locator('[data-testid="list-school"]').nth(i)
            if (el.get_attribute("data-level") or "") == "A":
                a_item = el
                break
        if a_item is None:
            rec("③ A 级飞块", "查找 data-level=A 的列表项", "存在 A 级校", "未找到", False, p1.name)
        else:
            a_sid = a_item.get_attribute("data-school-id")
            before = state(page)
            a_item.scroll_into_view_if_needed()
            a_item.click()
            page.wait_for_timeout(2800)
            after = state(page)
            moved = (before.get("zoom") != after.get("zoom")) or \
                    ((before.get("center") or [0])[0] != (after.get("center") or [0])[0])
            detail_open = page.locator('[data-testid="block-detail"]').is_visible()
            rule_txt = ""
            src_href = ""
            if detail_open:
                rule_txt = page.locator('[data-testid="block-detail"] .rule-text').inner_text()
                src_href = page.locator('[data-testid="block-detail"] a[data-testid="source-link"]') \
                    .get_attribute("href") or ""
            p3 = shot(page, "03_A级_飞到块并高亮.png")
            rec("③ 点 A 级校", f"点 school_id={a_sid}", "飞到该块 + 详情打开 + lastFlyTarget.level=A",
                f"moved={moved} zoom={after.get('zoom')} fly={(after.get('lastFlyTarget') or {}).get('level')} "
                f"detail={detail_open}", moved and detail_open and
                (after.get("lastFlyTarget") or {}).get("level") == "A", p3.name)
            rec("③ A 级详情", "读公示原文与出处", "rule_text 非空 + 出处链接 http",
                f"rule={rule_txt[:24]}… src={src_href[:40]}",
                bool(rule_txt.strip()) and src_href.startswith("http"), p3.name)

        # ---------- ④ 3D ----------
        page.locator('[data-testid="btn-3d"]').click()
        page.wait_for_timeout(3000)
        st3 = state(page)
        p4 = shot(page, "04_3D倾斜视角.png")
        prev = list(shots.values())[-2] if len(shots) > 1 else ""
        diff = shots["04_3D倾斜视角.png"] != prev
        rec("④ 切 3D", "点 [btn-3d]", "pitch>0 且画面与上一张不同",
            f"mode={st3.get('mode')} pitch={st3.get('pitch')} bearing={st3.get('bearing')} diff={diff}",
            (st3.get("pitch") or 0) > 0 and diff, p4.name)
        page.locator('[data-testid="btn-2d"]').click()
        page.wait_for_timeout(2000)
        st2 = state(page)
        rec("④ 切回 2D", "点 [btn-2d]", "pitch 归零", f"pitch={st2.get('pitch')}",
            (st2.get("pitch") or 0) < 1, p4.name)

        # ---------- ⑤ AI ----------
        page.locator('[data-testid="btn-ai"]').click()
        t_ai = time.time()
        ai: dict = {}
        while time.time() - t_ai < 150:
            ai = state(page) or {}
            if ai.get("aiStatus") in ("done", "degraded", "error"):
                break
            page.wait_for_timeout(1200)
        p5 = shot(page, "05_AI研判结果.png")
        ai_text = (ai.get("aiText") or "").strip()
        ai_note = (ai.get("aiNotice") or "").strip()
        findings = page.locator('[data-testid="ai-result"] .ai-finding').count()
        ok5 = ai.get("aiStatus") in ("done", "degraded") and (len(ai_text) > 10 or len(ai_note) > 5)
        rec("⑤ AI 研判", "点 [btn-ai] 等待", "有结论或明确降级文案 + findings≥1 或降级",
            f"status={ai.get('aiStatus')} {time.time()-t_ai:.0f}s findings={findings} "
            f"text={ai_text[:36]}… notice={ai_note[:26]}", ok5, p5.name)

        # 关掉 AI 面板再测红绿（避免遮挡）
        close = page.locator('[data-testid="ai-close"]')
        if close.count():
            close.first.click()
            page.wait_for_timeout(800)

        # ---------- ⑥ 红绿四态 ----------
        page.locator('[data-testid="btn-test"]').click()
        # 批量四态是异步并发，轮询等 in/estimate/out 出数（最多 30s）再截图
        cnt = None
        t6 = time.time()
        while time.time() - t6 < 30:
            cnt = page.evaluate("""() => {
                const box = document.querySelector('[data-testid="test-counts"]');
                if (!box) return null;
                const g = k => { const el = box.querySelector('[data-count="'+k+'"]');
                                 return el ? el.textContent.trim() : null; };
                return {in: g('in'), estimate: g('estimate'), out: g('out'), unknown: g('unknown')};
            }""")
            done = cnt and (int(cnt['in'] or 0) + int(cnt['estimate'] or 0) + int(cnt['out'] or 0)) > 0
            if done:
                break
            page.wait_for_timeout(300)
        p6 = shot(page, "06_红绿四态计数.png")
        bad = [v for v in (cnt or {}).values() if v is None]
        nums = [int(v) for v in (cnt or {}).values() if v and v.isdigit()]
        ok6 = bool(cnt) and not bad and len(nums) == 4 and sum(nums) > 0
        rec("⑥ 红绿四态", "点 [btn-test]", "in/estimate/out/unknown 四行都有数且合计>0",
            f"{cnt}", ok6, p6.name)
        legend4 = page.evaluate("""() => (document.body.innerText||'').includes('几何测试，非入学结论')""")
        rec("⑥ 四态文案", "检查固定文案", "含『几何测试，非入学结论』", f"{legend4}", bool(legend4), p6.name)

        # ---------- ⑦ 抽 5 所 D 级人工核对 ----------
        for k, b in enumerate(by_level.get("D", [])[:5], start=1):
            sid = b["school_id"]
            page.evaluate("(sid) => window.__ui.selectSchool(sid)", sid)
            page.wait_for_timeout(2600)
            s = state(page)
            png = shot(page, f"07_D级核对_{k}_{str(b['school_name'])[:10]}.png")
            rec(f"⑦ D 级核对{k}", f"{b['school_name']}（{b.get('district')}）",
                f"圆可见 + radius={b.get('radius_m')}m + 黄条非该校划片",
                f"fly={(s.get('lastFlyTarget') or {}).get('level')} zoom={s.get('zoom')} "
                f"detail={page.locator('[data-testid=\"block-detail\"]').is_visible()}",
                (s.get("lastFlyTarget") or {}).get("level") == "D", png.name)

        # ---------- 附加 ----------
        page.locator('[data-testid="btn-city"]').click()
        page.wait_for_timeout(2400)
        stc = state(page)
        p7 = shot(page, "08_回到全城.png")
        rec("⑧ 回到全城", "点 [btn-city]", "zoom 变小",
            f"zoom={stc.get('zoom')}", (stc.get("zoom") or 99) <= 12, p7.name)

        lv = (state(page) or {}).get("levelsEnabled") or {}
        rec("⑧ 初中关闭", "读 levelsEnabled + 页面文本",
            "junior=False / primary=True / '初中'仅作说明",
            f"{lv}", lv.get("junior") is False and lv.get("primary") is True, p1.name)
        rec("⑧ 无高德外链", "查 a[href*=ditu.amap.com]",
            "0 个", f"{page.locator('a[href*=\"ditu.amap.com\"]').count()} 个",
            page.locator('a[href*="ditu.amap.com"]').count() == 0, p1.name)

        js_err = "; ".join(errors[:3])
        rec("⑨ 无 JS 错误", "监听 pageerror", "0 个", js_err or "0 个", not errors, p1.name)

        browser.close()

    passed = sum(1 for r in rows if r["pass"])
    result = {"url": args.url, "passed": passed, "total": len(rows),
              "db_blocks": want,
              "level_counts_db": {k: len(v) for k, v in by_level.items()},
              "screens": shots, "rows": rows, "js_errors": errors,
              "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    (OUT / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    md = ["# v1.3 前端验收 · 四级出图逐项核对表", "",
          f"- 执行时间：{result['time']}",
          f"- 页面：{args.url}（headless Chrome 1440×900）",
          f"- 入库几何：{want} 条（A{len(by_level['A'])} / B{len(by_level['B'])} / "
          f"C{len(by_level['C'])} / D{len(by_level['D'])}）",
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
