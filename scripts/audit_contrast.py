# -*- coding: utf-8 -*-
"""对比度审计：按 WCAG 公式算可见文字与其有效背景的对比度，列出不达 AA 的。"""
import json

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8000/"

JS = r"""() => {
  const lum = (r, g, b) => {
    const f = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const parse = (s) => {
    const m = s.match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(',').map(x => parseFloat(x));
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const bgOf = (el) => {
    let n = el;
    while (n && n !== document.documentElement) {
      const c = parse(getComputedStyle(n).backgroundColor);
      if (c && c.a > 0.9) return c;
      n = n.parentElement;
    }
    return { r: 255, g: 255, b: 255, a: 1 };
  };
  const out = [];
  const walk = document.querySelectorAll('body *');
  for (const el of walk) {
    const txt = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('');
    if (!txt) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    const fg = parse(cs.color); if (!fg || fg.a < 0.5) continue;
    const bg = bgOf(el);
    const L1 = lum(fg.r, fg.g, fg.b), L2 = lum(bg.r, bg.g, bg.b);
    const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    const size = parseFloat(cs.fontSize), w = parseInt(cs.fontWeight, 10) || 400;
    const large = size >= 24 || (size >= 18.66 && w >= 700);
    const need = large ? 3 : 4.5;
    if (ratio < need) {
      out.push({txt: txt.slice(0, 22), cls: (el.className || el.tagName).toString().slice(0, 40),
                color: cs.color, size, w, ratio: +ratio.toFixed(2), need});
    }
  }
  return out;
}"""

with sync_playwright() as p:
    b = p.chromium.launch(headless=False, channel="chrome", args=["--window-size=1480,960"])
    pg = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
    pg.goto(URL)
    pg.wait_for_timeout(6500)

    def audit(tag):
        bad = pg.evaluate(JS)
        print(f"[{tag}] 不达 AA 的文字节点: {len(bad)}")
        for x in bad[:20]:
            print("   ", json.dumps(x, ensure_ascii=False))
        return bad

    audit("首屏")
    for i in (0, 4):
        pg.click(f"#ranklist .ritem >> nth={i}")
        pg.wait_for_timeout(2600)
    audit("点两校+详情")
    pg.click("#ranklist .ritem >> nth=0")
    pg.wait_for_timeout(1200)
    audit("分数构成展开")
    pg.click("#aiBtn")
    pg.wait_for_timeout(700)
    jb = pg.query_selector("#bdActions [data-ai-judge]")
    if jb:
        jb.click()
        pg.wait_for_timeout(9000)
    audit("AI 面板")
    pg.click("#btnRed")
    pg.wait_for_timeout(9000)
    audit("红绿四态")
    b.close()
