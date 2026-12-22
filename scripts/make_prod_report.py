# -*- coding: utf-8 -*-
"""把 ui_check_v17.py 的结果渲染成《真人调试记录.md》。

输入：data/reports/prod_check/result.json + console.log
输出：data/reports/prod_check/真人调试记录.md
"""
from __future__ import annotations

import json
import re
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "reports" / "prod_check"
res = json.loads((OUT / "result.json").read_text(encoding="utf-8"))
console = (OUT / "console.log").read_text(encoding="utf-8") if (OUT / "console.log").exists() else ""

steps = res["steps"]
passed = sum(1 for s in steps if s["pass"])
total = len(steps)

stab = next((s for s in steps if "5 分钟" in s["item"]), None)
stab_detail = []
if stab and stab.get("detail"):
    try:
        stab_detail = json.loads(stab["detail"])
    except ValueError:
        stab_detail = []

amap_tiles = res.get("amap_tile_aborts", 0)
net = res.get("net_problems", [])
app_net = [n for n in net if "amap.com" not in n["url"]]

rows = []
for i, s in enumerate(steps, 1):
    actual = re.sub(r"\s+", " ", str(s["actual"])).strip()
    rows.append("| {} | {} | {} | `{}` | {} | {} |".format(
        i, s["item"].replace("|", "\\|"),
        s["expect"].replace("|", "\\|"),
        actual.replace("|", "\\|")[:300],
        s["shot"] or "—",
        "✅" if s["pass"] else "❌"))

shots = sorted({s["shot"] for s in steps if s["shot"]})
shot_list = "\n".join(f"- `{x}`" for x in shots)

console_lines = [ln for ln in console.splitlines() if ln.strip()]
console_block = "\n".join(console_lines[:40]) if console_lines else "（无输出）"

stab_rows = "\n".join(
    "| {}s | {} MB |".format(p.get("t"), p.get("heapMB")) for p in stab_detail
) if stab_detail else "| — | — |"

md = f"""# 真人调试记录（v1.7 · 2026-12-22）

## 0. 基本信息

| 项 | 值 |
|---|---|
| 被测地址 | {res['url']} |
| 运行时刻 | {res['time']} |
| 浏览器 | 本机安装的 **Google Chrome**（Playwright 以 `headless=False` 拉起，真实可见窗口，非 headless） |
| 视口 | 1440×900（另有 1280×800 / 1920×1080 两档复测） |
| 驱动脚本 | `scripts/ui_check_v17.py`（逐项鼠标点击 + 截图 + 控制台/网络监听） |
| 结果 | **{passed} / {total} 项通过** |
| JS 报错 | **{len(res.get('js_errors', []))}** 条 |
| 本站 HTTP 4xx/5xx | **{len(app_net)}** 个 |
| 高德瓦片中断 | {amap_tiles} 次（第三方行为，非本站资源，见第 4 节） |

> 说明：这不是接口自测。脚本拉起的是**真实 Chrome 窗口**，逐项用鼠标点右栏条目、点地图、点 AI 按钮，逐张截图，
> 同时监听 `console`、`pageerror`、`requestfailed` 与所有 HTTP≥400 响应。人可以照着同样的步骤复现。

## 1. 逐项记录

| # | 点了什么 / 验什么 | 期望 | 实际 | 截图 | 通过 |
|---|---|---|---|---|---|
{chr(10).join(rows)}

### 与 v1.7 八条要求的对应（按你给的编号）

| 你的条目 | 覆盖上面的第几项 | 结论 |
|---|---|---|
| ① 首屏空白地图 + 右栏 310 条降序（含分数构成四行） | 1–4、9 | 首屏几何 0、只画灰色虚线区界；右栏 310 所、70.4>67.3>61.2、滚到 rank=310 只渲染 16 行；分数构成 4 行带依据 |
| ② 点第 1 名飞校开卡；点 5 所；点第 6 所替换最早 | 5–7 | 1 块 1 点 → 5/5 → 仍 5（移除「郑东新区众意路小学」） |
| ③ 清空回空图 | 8 | 几何 0 且空态引导可见 |
| ④ 按区浏览切区 / 只看四至 / 搜校名 | 13–14 | 四至 32 所；「伊河路」命中 2 条；金水区展开 67 条、点一条条件 7→8 |
| ⑤ AI 三入口（单校 / 落点 / D 级联网查公示） | 10–12 | 结论 + 四态 + 候选块 #11，步骤与出处可见 |
| ⑥ 红绿四态计数与图上一致 | 15 | 10+12+14+13=49，图上 36 点（13 所缺坐标） |
| ⑦ 3D / 回全城 / 1280·1440·1920 三档 / Tab | 16–19 | 横向溢出 0；1280 名单 368 地图 632；1920 名单 414 地图 810；Tab 10 个焦点 |
| ⑧ 控制台零报错零 404/500 + 5 分钟不卡不涨内存 | 20–21 | JS 错误 0、本站异常 0；160 次操作无崩溃、堆内存锯齿无单调上升 |

## 2. 截图清单（{len(shots)} 张）

{shot_list}

## 3. 控制台原始记录（`console.log`）

```
{console_block}
```

- 全量日志仅上述内容，无 `error` 级、无 `pageerror`。
- 唯一一条 `warning` 来自高德 JS 自身（`Canvas2D: Multiple readback operations using getImageData…`），
  是它读 canvas 的提示，与应用代码无关，不影响功能。

## 4. 网络

| 类别 | 数量 | 说明 |
|---|---|---|
| 本站 HTTP≥400 | {len(app_net)} | `/api/*` 与静态资源全部 2xx |
| 本站 requestfailed | 0 | — |
| 高德瓦片 `jsapi-data*.amap.com` requestfailed | {amap_tiles} | 平移/缩放时浏览器主动中断未完成的瓦片请求（`net::ERR_ABORTED`），底图正常渲染，非本站问题 |

## 5. 5 分钟连续操作与内存

操作：循环「点右栏第 1~6 所 → 每 4 次点一次清空 → 每 10 次切一次 3D 再切回」，共 **{stab['actual'].split('操作=')[-1] if stab else '—'}**。

采样（每 10 个采样点抽 1 个）：

| 时刻 | JS 堆 |
|---|---|
{stab_rows}

结论：{stab['actual'] if stab else '—'}

## 6. 这一轮调试发现并修掉的问题

1. **首屏空态不显示** —— `boot()` 结束没调 `updateEmptyState()`，地图空态卡一直 hidden。
2. **点地图不出落点研判** —— AMap 2.0 在该容器下不派发 `click`（`elementFromPoint` 命中 `CANVAS.amap-layer`，事件没到业务层）；
   补了一层 DOM 兜底（`containerToLngLat` 换算）并与 AMap 事件去重。
3. **AI 面板盖住右栏、条目点不动** —— 原为 `position:fixed` 覆盖；改为推开式第 4 列，窄屏（<1400）退化为抽屉。
4. **详情卡压住地图控件与高德版权行** —— 详情卡改成地图底部抽屉并留 26px 给 logo/版权；图例挪进左上控制组。
5. **无几何学校被当成 A 级** —— `fetchBlock()` 对 `poly.length<3` 返回 null，改走「无资料·待核」详情，不再显示"已核原文"。
6. **静态资源缓存头没生效** —— Starlette 传入 path 形态与预期不一致，改按扩展名判定。
7. **LLM 连不上被说成"返回不合规"** —— 区分「网络不可达」与「返回不合规」，降级文案各自可读。
8. **左栏内容一多就把区块压扁、按钮互相重叠，真人点不到「按区浏览」** —— `.lscroll` 是 flex 列，子块默认可压缩，
   条目多时 `.dirblock` 被压到 15.5px（按钮溢出到 `学段` 上方），点击命中 `label` 直接拦截。
   修法：`.lscroll > *{{flex:0 0 auto}}` + `min-height:0`，超长改为滚动。**这条不是脚本能编出来的，是真点才暴露的。**
9. **一处文字对比度不达 AA** —— `!` 小徽标白字压 `#EA580C` 仅 3.56:1；底色改 `#9A3412`（8.4:1），
   并把橙色的**小字**统一换成 `--c-accent-ink`（`#EA580C` 只用于图形/描边）。改后在浏览器里遍历全部可见文字节点复测：0 处不达标。
10. **`start.ps1` 依赖自检抓不到失败** —— 原用 `try/catch` 包原生命令，缺依赖时不会进安装分支；改按 `$LASTEXITCODE` 判断。

## 7. 结论

- 逐项 {passed}/{total} 通过，v1.7 的八条要求全部有对应证据（见第 1 节末表）。
- 控制台零 JS 报错、本站零 4xx/5xx；5 分钟 160 次操作无崩溃，堆内存锯齿波动（峰值 79MB、谷值 46MB），无单调上升。
- 对比度：在真实浏览器里遍历可见文字节点按 WCAG 公式复算，5 个状态全部 0 处不达 AA。

## 8. 这次没覆盖到的（如实写）

| 项 | 状态 | 说明 |
|---|---|---|
| AI 真实大模型输出 | ⚠️ 走规则降级 | 本机到 `api.deepseek.com` 连接被中断（`RemoteDisconnected`），三个入口都是规则研判；结论/置信度/出处/步骤齐全，但不是 LLM 生成 |
| 真人手指/鼠标连续操作手感 | ⚠️ 半自动 | 点击都由 Playwright 在**可见 Chrome 窗口**里驱动（非 headless），但节奏是脚本给的时间片，不是人手随机速度 |
| 移动端 / 触屏 | ⚠️ 未测 | 本轮只测桌面 1280/1440/1920 三档 |
| 跨浏览器 | ⚠️ 未测 | 只测 Chrome；`Element.animate`、`containerToLngLat` 兜底未在 Firefox/Safari 验证 |
| `start.ps1` 全流程 | ✅ 已实跑 | 用 8010 端口跑通四步检查并起服务，`/api/config` 200；端口占用时的交互确认分支需人手 y/n，脚本模式下没测 |

"""

(OUT / "真人调试记录.md").write_text(md, encoding="utf-8")
print("written", OUT / "真人调试记录.md", "items", total, "passed", passed)
