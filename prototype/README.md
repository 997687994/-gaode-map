# prototype 目录说明

原型不是插画，是**真实渲染、可点击**的页面；数据来自本机 `smap_v1` 库，距离与红绿判定都是真实计算。

## 文件

| 文件 | 作用 |
|---|---|
| `app.html` | **当前主原型（v2）**：城市下拉、划片三态块、红绿测试、AI 联网轨迹。单文件自包含，双击即可打开 |
| `_tpl2.html` | v2 的模板（含 `__DATA__` 占位），改页面改这里 |
| `build_prototype.py` | 生成器：读 `smap_v1` → 计算凸包划片块 → 把 JSON 内联进模板 → 写出 `app.html` |
| `index.html` / `detail.html` | v1 静态原型（不可交互），仅留作对照 |
| `prototype-main.png` / `prototype-detail.png` | v1 静态原型的渲染截图 |

## 重新生成

```powershell
cd D:\叠图智能地图
py -3 prototype\build_prototype.py
```

前置：MySQL 在跑，`smap_v1` 有数据（`py -3 scripts\verify_db.py` 自查 40 项）。

## 数据从哪来（别以为原型是假数据）

- 学校/住宅坐标：`school`、`residence` 表（高德地理编码回填，缺坐标标"待核"）
- 划片文字：`catchment.rule_text`（四至道路 / 楼院清单）
- 划片块多边形：**生成器现算**——某校已收录小区坐标取凸包、外扩 14% → `derived` 块；不足 3 点 → 六边形示意 → `textonly` 块
- 线索：`link_clue` + `source`
- 榜单：`ranking`（3 族：小学 / 初中官方招生计划 / 高中民间榜）

## 已知限制（如实写在页面上）

1. `catchment.boundary_json` 全为 NULL，**没有官方多边形**，块是推演/示意，不是官方边界（ADR-009）。
2. 高德底图未接，当前是 SVG 示意底图；正式版接 JS API 2.0。
3. 联网检索在原型里是**流程演示**（步骤与文案真实，数据为示例）；真实版由后端 `amap + web_search + LLM` 执行（ADR-012）。
4. 红绿是几何落点测试，**不是入学结论**。
