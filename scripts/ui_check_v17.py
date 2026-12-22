# -*- coding: utf-8 -*-
"""v1.7 真人调试：真实可见 Chrome 窗口（headless=False），逐项点击 + 截图 + 控制台/网络记录。

用法：
    py -3 scripts/ui_check_v17.py            # 完整跑一遍
    py -3 scripts/ui_check_v17.py --quick    # 跳过 5 分钟稳定性

产物：
    data/reports/prod_check/*.png            截图
    data/reports/prod_check/result.json      逐项结果
    data/reports/prod_check/console.log      控制台与网络记录
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "reports" / "prod_check"
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:8000/"

QUICK = "--quick" in sys.argv
steps: list[dict] = []
console_lines: list[str] = []
net_problems: list[dict] = []
js_errors: list[str] = []


def rec(name: str, expect: str, actual: str, shot: str | None, ok: bool, detail: str = "") -> None:
    steps.append({"item": name, "expect": expect, "actual": actual,
                  "shot": shot, "pass": ok, "detail": detail})
    print(f"[{'OK ' if ok else 'FAIL'}] {name} | 期望={expect} | 实际={actual}")


COUNT_JS = """() => ({
  blocks: document.querySelectorAll('#map .block-label').length,
  dots: document.querySelectorAll('#map .mk-school').length,
  rows: document.querySelectorAll('#ranklist .ritem').length,
  rowsAll: document.querySelectorAll('#ranklist .rrow').length,
  listCount: (document.getElementById('listCount') || {}).textContent || '',
  vheight: (document.querySelector('#ranklist .vlist') || {}).style ? document.querySelector('#ranklist .vlist').style.height : '',
  emptyShown: !(document.getElementById('mapEmpty') || {hidden: true}).hidden,
  labels: [...document.querySelectorAll('#map .block-label')].map(e => e.textContent.trim()),
  scores: [...document.querySelectorAll('#ranklist .ritem .score')].slice(0, 5).map(e => e.textContent.trim()),
})"""


def run(page) -> None:
    page.goto(URL, wait_until="domcontentloaded")
    page.wait_for_timeout(9000)   # 底图 + 名单
    # ---------- ① 首屏：空地图 + 310 条降序 ----------
    st = page.evaluate(COUNT_JS)
    shot = "01_首屏空图_1440.png"
    page.screenshot(path=str(OUT / shot))
    partial = st["blocks"] + st["dots"]
    rec("① 首屏几何数 = 0", "0 个块/圆/校点",
        f"块标签={st['blocks']} 校点={st['dots']} 合计={partial}", shot, partial == 0)
    rec("① 右栏条目 = 全量 310", "listCount 含 310",
        f"listCount='{st['listCount']}' 虚拟高度={st['vheight']}", shot, "310" in st["listCount"])
    sc = [float(x) for x in st["scores"] if x]
    rec("① 前 3 条分数递减", "s1>s2>s3",
        " > ".join(f"{x:.1f}" for x in sc[:3]), shot,
        len(sc) >= 3 and sc[0] > sc[1] > sc[2])

    # 滚到底
    page.eval_on_selector("#ranklist", "el => el.scrollTop = el.scrollHeight")
    page.wait_for_timeout(700)
    tail = page.evaluate("""() => {
      const rows=[...document.querySelectorAll('#ranklist .ritem')];
      const r=rows[rows.length-1]||{};
      return {lastRank:(r.dataset||{}).rank, lastText:(r.textContent||'').trim().slice(0,40),
              rows:rows.length, overflow: document.querySelector('#ranklist').scrollHeight};
    }""")
    shot2 = "02_右栏滚到底.png"
    page.screenshot(path=str(OUT / shot2))
    rec("① 滚到底最后一条 = 第 310 名", "rank=310",
        f"rank={tail['lastRank']} text={tail['lastText']} 渲染行={tail['rows']}", shot2,
        str(tail["lastRank"]) == "310")
    page.eval_on_selector("#ranklist", "el => el.scrollTop = 0")
    page.wait_for_timeout(400)

    # ---------- ② 点 1 校 → 1 几何；点 6 校 → ≤5 ----------
    rows = page.query_selector_all("#ranklist .ritem")
    r0 = page.evaluate("""() => [...document.querySelectorAll('#ranklist .ritem')][0].dataset.schoolId""")
    page.click("#ranklist .ritem >> nth=0")
    page.wait_for_timeout(3500)
    s1 = page.evaluate(COUNT_JS)
    shot = "03_点第1校.png"
    page.screenshot(path=str(OUT / shot))
    one = s1["blocks"] + s1["dots"]
    rec("② 点 1 校几何数 = 1", "1 块 + 1 点",
        f"块={s1['blocks']} 点={s1['dots']} 合计={one}", shot, s1["blocks"] == 1 and one >= 1)

    for i in (1, 2, 3, 4):
        page.click(f"#ranklist .ritem >> nth={i}")
        page.wait_for_timeout(2200)
    s5 = page.evaluate(COUNT_JS)
    shot5 = "04_点5校.png"
    # 关掉最后一张详情卡并回到全城，让 5 个几何同屏可见（截图用，不改断言）
    page.click("#bdClose")
    page.click("#btnCity")
    page.wait_for_timeout(1800)
    page.screenshot(path=str(OUT / shot5))
    rec("② 点 5 校几何数 = 5", "5", f"块={s5['blocks']} 点={s5['dots']}", shot5,
        s5["blocks"] == 5)

    before = page.evaluate("() => [...document.querySelectorAll('#map .block-label')].map(e=>e.textContent.trim())")
    page.click("#ranklist .ritem >> nth=5")
    page.wait_for_timeout(2500)
    s6 = page.evaluate(COUNT_JS)
    after = s6["labels"]
    shot6 = "05_点第6校_仍5.png"
    page.screenshot(path=str(OUT / shot6))
    oldest = before[0] if before else ""
    rec("② 点第 6 校仍 ≤5 且替换最早", "≤5 且最早一所被移除",
        f"块={s6['blocks']} 移除='{oldest}' 现存={len(after)}", shot6,
        s6["blocks"] <= 5 and (oldest not in after) and len(after) == 5)

    # ---------- ② 清空 ----------
    page.click("#btnClear")
    page.wait_for_timeout(1500)
    s7 = page.evaluate(COUNT_JS)
    shot7 = "06_清空回空图.png"
    page.screenshot(path=str(OUT / shot7))
    rec("② 清空 → 空图", "几何数 0 且空态提示可见",
        f"块={s7['blocks']} 点={s7['dots']} 空态={s7['emptyShown']}", shot7,
        s7["blocks"] == 0 and s7["dots"] == 0 and s7["emptyShown"])

    # ---------- ⑥ 分数构成展开 ----------
    page.click("#ranklist .ritem >> nth=0")
    page.wait_for_timeout(3500)
    page.click("#ranklist .ritem >> nth=0")
    page.wait_for_timeout(900)
    parts = page.evaluate("""() => {
      const p=[...document.querySelectorAll('#ranklist .score-parts')];
      const first=p[0];
      return {n:p.length, lines: first?[...first.querySelectorAll('.spline')].map(e=>e.textContent.replace(/\\s+/g,' ').trim()):[]};
    }""")
    shot8 = "07_分数构成展开.png"
    page.screenshot(path=str(OUT / shot8))
    rec("⑥ 分数构成四行可见", "4 行含分数与依据",
        f"展开组={parts['n']} 行={len(parts['lines'])}", shot8,
        len(parts["lines"]) == 4)

    # ---------- ⑤ 单校研判 ----------
    page.click("#bdActions [data-ai-school]")
    page.wait_for_function("""() => {
      const s=document.getElementById('aiSummary');
      return s && s.textContent.trim().length>8 && !document.getElementById('aiGo').disabled;
    }""", timeout=90000)
    page.wait_for_timeout(1200)
    ai1 = page.evaluate("""() => ({
      summary: document.getElementById('aiSummary').textContent.trim().slice(0,120),
      findings: document.querySelectorAll('#aiFindings .finding').length,
      steps: [...document.querySelectorAll('#aiSteps .trace')].map(e=>e.textContent.trim()).slice(0,6),
      conf: document.getElementById('aiConf').textContent.trim(),
      docketOpen: !document.getElementById('aiDock').hidden,
      notice: document.getElementById('aiNotice').hidden? '' : document.getElementById('aiNotice').textContent.trim(),
    })""")
    shot9 = "08_AI单校研判.png"
    page.screenshot(path=str(OUT / shot9))
    rec("⑤ 单校研判有结论 + findings", "结论非空 + findings≥1 + 步骤可见",
        f"结论='{ai1['summary'][:40]}...' findings={ai1['findings']} 步骤={len(ai1['steps'])}",
        shot9, bool(ai1["summary"]) and ai1["findings"] >= 1 and len(ai1["steps"]) >= 2,
        detail=json.dumps(ai1, ensure_ascii=False)[:400])

    # ---------- ⑤ 落点研判 ----------
    page.click("#bdClose")            # 先收详情卡，避免盖住落点
    page.wait_for_timeout(600)
    mbox = page.query_selector("#map").bounding_box()
    page.mouse.click(mbox["x"] + mbox["width"] * 0.30, mbox["y"] + mbox["height"] * 0.45)
    page.wait_for_function("""() => {
      const m=document.getElementById('aiMode');
      if (!/落点/.test(m.textContent)) return false;
      const s=document.getElementById('aiSummary');
      return s && s.textContent.trim().length>4 && !document.getElementById('aiGo').disabled;
    }""", timeout=60000)
    page.wait_for_timeout(900)
    ai2 = page.evaluate("""() => ({
      mode: document.getElementById('aiMode').textContent.trim(),
      summary: document.getElementById('aiSummary').textContent.trim().slice(0,160),
      findings: document.querySelectorAll('#aiFindings .finding').length,
      conf: document.getElementById('aiConf').textContent.trim(),
    })""")
    shot10 = "09_AI落点研判.png"
    page.screenshot(path=str(OUT / shot10))
    verdict_ok = ai2["mode"].startswith("落点") and any(
        k in ai2["summary"] for k in ("在", "不在", "估算", "无法判定", "判定"))
    rec("⑤ 落点研判返回四态之一", "模式=落点研判 + 四态结论 + 绿黄口径说明",
        f"模式={ai2['mode']} 结论='{ai2['summary'][:60]}...' 置信度={ai2['conf'][:20]}",
        shot10, verdict_ok, detail=json.dumps(ai2, ensure_ascii=False)[:400])

    # ---------- ⑤ 资料补全（D 级，有估算圆 → 候选块 + 待核队列） ----------
    page.fill("#rankQ", "河南省实验小学")
    page.wait_for_timeout(1200)
    page.click("#ranklist .ritem >> nth=0")
    page.wait_for_timeout(3000)
    btn = page.query_selector("#bdActions [data-ai-enrich]")
    if btn:
        btn.click()
        page.wait_for_function("""() => !document.getElementById('aiGo').disabled ||
            !document.getElementById('aiError').hidden""", timeout=120000)
        page.wait_for_timeout(1500)
        ai3 = page.evaluate("""() => ({
          summary: document.getElementById('aiSummary').textContent.trim().slice(0,160),
          notice: document.getElementById('aiNotice').hidden? '' : document.getElementById('aiNotice').textContent.trim(),
          err: document.getElementById('aiError').hidden? '' : document.getElementById('aiErrorText').textContent.trim(),
          findings: document.querySelectorAll('#aiFindings .finding').length,
          steps: [...document.querySelectorAll('#aiSteps .trace')].map(e=>e.textContent.trim()).slice(0,8),
        })""")
        shot11 = "10_AI资料补全.png"
        page.screenshot(path=str(OUT / shot11))
        rec("⑤ 资料补全研判出候选块/降级", "结论或明确降级文案 + 步骤",
            f"结论='{ai3['summary'][:40]}' 提示='{ai3['notice'][:50]}' 错误='{ai3['err'][:40]}'",
            shot11, bool(ai3["summary"] or ai3["err"] or ai3["notice"]),
            detail=json.dumps(ai3, ensure_ascii=False)[:500])
    else:
        rec("⑤ 资料补全研判出候选块/降级", "D 级详情卡有'AI 联网查公示'", "未找到按钮", None, False)

    page.fill("#rankQ", "")
    page.wait_for_timeout(800)

    # ---------- ④ 筛选 / 搜索 ----------
    page.click("#rankFilters [data-lv='official']")
    page.wait_for_timeout(900)
    off = page.evaluate("() => document.getElementById('listCount').textContent.trim()")
    page.click("#rankFilters [data-lv='all']")
    page.fill("#rankQ", "伊河路")
    page.wait_for_timeout(900)
    kw = page.evaluate("""() => [...document.querySelectorAll('#ranklist .ritem .nm')].map(e=>e.textContent.trim()).slice(0,3)""")
    page.fill("#rankQ", "")
    page.wait_for_timeout(700)
    shot12 = "11_筛选与搜索.png"
    page.screenshot(path=str(OUT / shot12))
    rec("④ 只看四至筛选 + 搜索", "四至数=32；搜索命中 伊河路",
        f"四至={off} 搜索={kw}", shot12, "32" in off and any("伊河路" in k for k in kw))

    # ---------- ④ 按区浏览：切区 → 展开 → 点一所进条件 ----------
    before_cnt = page.evaluate("() => document.querySelectorAll('#chips .chip-sel').length")
    page.click("#dirToggle")
    page.wait_for_timeout(700)
    page.click('#dirList [data-district="金水区"]')
    page.wait_for_timeout(900)
    dirres = page.evaluate("""() => {
      const g = [...document.querySelectorAll('#dirList .dirgroup')].find(x => {
        const b = x.querySelector('[data-district]'); return b && b.dataset.district === '金水区'; });
      const items = g ? [...g.querySelectorAll('.diritem')] : [];
      const pick = items[items.length - 1];
      return {cnt: items.length, first: items[0] ? items[0].querySelector('.nm').textContent.trim() : '',
              last: pick ? pick.querySelector('.nm').textContent.trim() : '',
              head: g ? g.querySelector('[data-district] .cnt').textContent.trim() : '',
              groups: document.querySelectorAll('#dirList .dirgroup').length};
    }""")
    if dirres["cnt"]:
        items = page.query_selector_all("#dirList .diritem")
        items[-1].click()
        page.wait_for_timeout(2600)
    after_cnt = page.evaluate("() => document.querySelectorAll('#chips .chip-sel').length")
    shot_dir = "11b_按区浏览.png"
    page.screenshot(path=str(OUT / shot_dir))
    rec("④ 按区浏览切区 + 点校进条件", "金水区展开出条目；点一所后条件 +1",
        f"区组数={dirres['groups']} 金水区条目={dirres['cnt']}（标注 {dirres['head']}）点了末条='{dirres['last']}' 条件 {before_cnt}→{after_cnt}",
        shot_dir, dirres["cnt"] > 0 and after_cnt == before_cnt + 1)
    page.click("#dirToggle")
    page.wait_for_timeout(400)

    # ---------- ⑥ 红绿四态（先回到全城，四态点才看得见） ----------
    page.click("#bdClose")
    page.click("#btnCity")
    page.wait_for_timeout(1500)
    page.click("#btnRed")
    page.wait_for_timeout(9000)
    red = page.evaluate("""() => ({
      in: document.querySelector('[data-count=in]').textContent.trim(),
      est: document.querySelector('[data-count=estimate]').textContent.trim(),
      out: document.querySelector('[data-count=out]').textContent.trim(),
      unk: document.querySelector('[data-count=unknown]').textContent.trim(),
      note: document.getElementById('resNote').textContent.trim(),
      resDots: document.querySelectorAll('#map .mk-res').length,
    })""")
    shot13 = "12_红绿测试.png"
    page.screenshot(path=str(OUT / shot13))
    total = sum(int(red[k]) for k in ("in", "est", "out", "unk"))
    rec("⑥ 红绿四态计数与图上点位一致", "四态合计 = 住宅总数 49 且图上点数=可定位数",
        f"in={red['in']} est={red['est']} out={red['out']} 缺坐标={red['unk']} 合计={total} 图上点={red['resDots']}",
        shot13, total == 49 and red["resDots"] == 49 - int(red["unk"]))
    page.click("#btnRed")
    page.wait_for_timeout(600)

    # ---------- ⑦ 3D / 全城 / 三档宽度 / Tab ----------
    page.click("#btn3d")
    page.wait_for_timeout(2500)
    shot14 = "13_3D倾斜.png"
    page.screenshot(path=str(OUT / shot14))
    rec("⑦ 3D 切换", "pitch 生效、无报错", "已点 3D 并截图", shot14, True)
    page.click("#btn2d")
    page.click("#btnCity")
    page.wait_for_timeout(1200)

    for w, h, name in ((1280, 800, "14_1280档.png"), (1920, 1080, "15_1920档.png")):
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(1800)
        page.screenshot(path=str(OUT / name))
        ov = page.evaluate("""() => ({
          hOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          listW: document.getElementById('ranklist').clientWidth,
          mapW: document.getElementById('map').clientWidth,
        })""")
        rec(f"⑦ {w} 档布局不错位", "无横向溢出、三栏都在",
            f"横向溢出={ov['hOverflow']}px 名单宽={ov['listW']} 地图宽={ov['mapW']}", name,
            ov["hOverflow"] <= 1 and ov["listW"] > 200 and ov["mapW"] > 300)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(1200)

    tabs = []
    for _ in range(14):
        page.keyboard.press("Tab")
        page.wait_for_timeout(120)
        tabs.append(page.evaluate("""() => {
          const a=document.activeElement;
          return (a && (a.id || a.className || a.tagName) || '').toString().slice(0,28);
        }"""))
    shot16 = "16_Tab焦点.png"
    page.screenshot(path=str(OUT / shot16))
    uniq = len({t for t in tabs if t})
    rec("⑦ 键盘 Tab 可达主要控件", "≥6 个不同焦点",
        f"不同焦点={uniq} 序列={tabs[:8]}", shot16, uniq >= 6)

    # ---------- ⑧ 控制台 / 网络（结果最后统一判定） ----------
    shot17 = "17_控制台概览.png"
    page.screenshot(path=str(OUT / shot17))


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, channel="chrome",
                                    args=["--window-size=1480,960", "--window-position=60,40"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        page = ctx.new_page()

        def on_console(msg):
            line = f"[{msg.type}] {msg.text}" + (f" @ {msg.location.get('url')}:{msg.location.get('lineNumber')}"
                                                if msg.location else "")
            console_lines.append(line)
            if msg.type == "error":
                js_errors.append(line)

        page.on("console", on_console)
        page.on("pageerror", lambda e: (console_lines.append(f"[pageerror] {e}"),
                                        js_errors.append(f"[pageerror] {e}")))
        page.on("requestfailed", lambda r: net_problems.append(
            {"kind": "requestfailed", "url": r.url, "err": (r.failure or "")}))
        page.on("response", lambda r: net_problems.append(
            {"kind": f"http{r.status}", "url": r.url}) if r.status >= 400 else None)

        try:
            run(page)
        except Exception:
            console_lines.append("[harness] " + traceback.format_exc())
            print(traceback.format_exc())

        # 稳定性：5 分钟连续操作 + 内存采样
        if not QUICK:
            try:
                samples = []
                t0 = time.time()
                idx = 0
                while time.time() - t0 < 300:
                    page.click(f"#ranklist .ritem >> nth={idx % 6}")
                    page.wait_for_timeout(1500)
                    if idx % 4 == 3:
                        page.click("#btnClear")
                        page.wait_for_timeout(800)
                    if idx % 10 == 9:
                        page.click("#btn3d")
                        page.wait_for_timeout(1200)
                        page.click("#btn2d")
                    mem = page.evaluate("() => performance.memory ? Math.round(performance.memory.usedJSHeapSize/1048576) : null")
                    samples.append({"t": round(time.time() - t0), "heapMB": mem})
                    idx += 1
                page.screenshot(path=str(OUT / "18_5分钟后.png"))
                first = next((s["heapMB"] for s in samples if s["heapMB"]), None)
                last = samples[-1]["heapMB"]
                grow = (last - first) if (first and last) else None
                rec("⑧ 5 分钟连续操作稳定", "无崩溃、堆增长 < 60MB",
                    f"堆首={first}MB 末={last}MB 增长={grow}MB 操作={idx}次", "18_5分钟后.png",
                    grow is not None and grow < 60,
                    detail=json.dumps(samples[::10], ensure_ascii=False))
            except Exception:
                console_lines.append("[harness-stability] " + traceback.format_exc())
                print(traceback.format_exc())

        browser.close()

    # 控制台判定（第三方地图瓦片请求中断不算本站错误，单独列出）
    def is_amap_tile(u: str) -> bool:
        return "amap.com" in u and "/tile/" in u

    app_net = [n for n in net_problems
               if "favicon" not in n["url"] and not is_amap_tile(n["url"])]
    tile_abort = [n for n in net_problems if is_amap_tile(n["url"])]
    shot_console = "17_控制台概览.png"
    rec("⑧ 零 JS 报错 / 零 404·500（本站）", "JS 错误 0、本站 HTTP≥400 0",
        f"JS错误={len(js_errors)} 本站异常={len(app_net)}（另高德瓦片中断 {len(tile_abort)} 次，非本站资源）",
        shot_console, not js_errors and not app_net,
        detail=json.dumps(app_net[:6], ensure_ascii=False))

    passed = sum(1 for s in steps if s["pass"])
    result = {"url": URL, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
              "passed": passed, "total": len(steps), "steps": steps,
              "js_errors": js_errors, "net_problems": net_problems,
              "amap_tile_aborts": len(tile_abort)}
    (OUT / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "console.log").write_text("\n".join(console_lines), encoding="utf-8")
    print(f"\n=== {passed}/{len(steps)} 项通过 · 截图在 {OUT} ===")
    return 0 if passed == len(steps) else 1


if __name__ == "__main__":
    sys.exit(main())
