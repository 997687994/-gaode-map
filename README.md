# 郑州学区智能地图（叠图智能地图）

按**公示四至围合**出图的郑州公办小学学区查询系统：地图默认空白，点哪所学校画哪所；右侧按综合分排列全城全部小学；AI 负责研判而不是点缀——查划片、判落点、补资料，每条结论都带出处与置信度。

> **免责**：本项目只做公开历史资料的整理与几何推演，**不构成入学承诺**。划片每年调整，入学结果以当年学校公告与教育主管部门口径为准。

当前版本 `1.7.0`，数据年度 `2026`（以 2025 年公示原文整理，2026 招生季适用）。

## 核心能力

| 能力 | 说明 |
|---|---|
| 分级出图 | A 四至围合（实地路网 polygonize）/ B 示意描点 / C 清单估算（覆盖圆 +150m）/ D 无资料圆。**估算块不判绿**，无资料必须显性提醒 |
| 全量排名 | 右栏列出全城 310 所小学，按 `rank_score` 降序，可展开看四项分数构成 |
| 按需上图 | 首屏不画任何学校几何，点一所画一所，最多同屏 5 所，可一键清空 |
| 红绿四态 | 绿（官方四至内）/ 黄（仅估算范围内）/ 红（都不在）/ 灰（该校缺坐标，数据未知） |
| AI 三入口 | 单校研判（招到哪、能不能上、备什么材料）、落点研判（点地图任意位置判四态）、资料补全（C/D 级校联网查公示 → 候选块入待核队列） |

## 界面预览

以下为 v1.7.0 在 1440×900 真实 Chrome 下的实际界面，不是设计稿。

**首屏：地图空白，右栏是全城 310 所小学的综合排名**

![首屏空图与全量排名](docs/screenshots/01-home-empty-map.png)

**点一所画一所：同屏最多 5 所。蓝色实心为公示四至块，橙色虚线为清单估算，灰色虚线为无资料估算**

![点五所学校](docs/screenshots/02-five-schools.png)

**AI 单校研判：检索轨迹、结论、置信度、逐条出处都在面板里**

![AI 单校研判](docs/screenshots/03-ai-school.png)

**AI 落点研判：点地图任意位置，判绿/黄/红/灰，并说明判定依据**

![AI 落点研判](docs/screenshots/04-ai-point.png)

**AI 资料补全：查不到原文就直说查不到；能生成的也只进待核队列（橙色虚线，不自动变绿）**

![AI 资料补全](docs/screenshots/05-ai-enrich.png)

## 技术栈

- 后端：FastAPI + SQLAlchemy + PyMySQL，MySQL 8（库名 `smap_v1`）
- 前端：原生 JS + 高德 JS API 2.0（2D/3D），静态资源由后端托管
- 几何：shapely 2 + pyproj（四至文字 → 直线化 → polygonize → 方位校验 → 差集）
- 研判：任意 OpenAI 兼容接口（默认 DeepSeek `deepseek-chat`），未配 Key 自动降级为规则结论

## 目录结构

```
backend/            FastAPI 服务（app/services 几何与检索、app/ai 研判、app/routers 接口）
  .env.example      配置模板，复制为 .env 后填写
  requirements.txt  依赖
frontend/           index.html + assets（theme.css / api.js / app.js）
db/                 schema.sql 建表、迁移脚本、数据快照备份
scripts/            数据工程：四至围合、清单估算、语料解析、分级落库、OCR 校对、验收脚本
  fetch_osm_roads.py     拉取 OSM 路网缓存（data/osm，未入库，可重建）
  four_side_geo.py       四至文字 → 真实多边形
  estimate_scope.py      清单 → 估算圆
  wechat2026_apply.py    公众号语料 → 结构化划片
data/corpus/        六区划片语料（人工校对后的结构化 JSON + 原文 Markdown）
data/geo/           区界与校点坐标
data/inbox/wechat/  公众号原文存档
memory/             需求基线、数据字典、接口契约、决策记录、进度台账、变更日志
prototype/          早期交互原型（历史基线）
start.ps1           一键启动（检查端口与依赖 → 起服务 → 打印地址）
```

`data/osm/`（约 10MB 路网缓存）与 `data/reports/`（验收截图）不入库，前者可用 `scripts/fetch_osm_roads.py` 重建。

## 快速开始

前置：Python 3.11+、MySQL 8、Node 不需要（前端无构建）。

```powershell
# 1. 建库并导入表结构
mysql -uroot -p -e "CREATE DATABASE smap_v1 CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
mysql -uroot -p smap_v1 < db/schema.sql

# 2. 生成配置文件（只有模板入库，填好的 .env 不会进仓库）
Copy-Item backend\.env.example backend\.env

# 3. 装依赖
py -3 -m pip install -r backend\requirements.txt

# 4. 启动（项目根）
.\start.ps1         # 默认 http://127.0.0.1:8000/
```

### 配置三个 Key

仓库里**只有 `backend/.env.example` 这个空模板**，任何真实 Key 都不在代码里。拉下代码后，把它复制成 `backend/.env`，替换下面三项即可运行：

| 变量 | 必填 | 作用 | 不填的后果 |
|---|---|---|---|
| `AMAP_WEB_KEY` | 是 | 后端 POI 检索、地理编码（仅服务端使用，不会下发到浏览器） | 学校检索、校点补全失效 |
| `AMAP_JS_KEY` | 是 | 前端高德 JS API 加载底图 | 地图白屏 |
| `AMAP_JS_SECRET` | 是 | 与 JS Key 成对的安全密钥 jscode | 地图报 `INVALID_USER_SCODE` 并白屏 |
| `LLM_API_KEY` | 否 | AI 研判调用大模型（默认 DeepSeek） | 自动降级为规则结论，功能仍可用 |

申请入口：<https://console.amap.com/dev/key/app>，创建一个应用同时勾选「Web服务」与「Web端(JS API)」，得到 Web 服务 Key、JS Key 和对应的安全密钥；大模型可用任意 OpenAI 兼容接口，改 `LLM_BASE_URL` / `LLM_MODEL` 即可。

`backend/.env` 已在 `.gitignore` 中，`/api/config` 接口只下发 JS Key（画图必须），Web 服务 Key 与大模型 Key 永不出后端。

数据初始化（可选，仓库已带语料与快照）：`db/schema.sql` 建表后，按需跑 `scripts/` 下的导入链路，或直接从 `db/_backup_*.json` 恢复。

## 口径说明

**分级**：`official_four_side`（A，公示四至围合）/ `official_trace`（B，示意描点）/ `units_estimate`（C，小区清单估算，90% 分位最小覆盖圆 +150m，下限 300m 上限 3km）/ `circle_estimate`（D，无资料，半径取同区 A/B 等面积圆中位数，兜底 1.2km）。

**综合分 `rank_score`（满分 100）**：资料 40（四至 1.0 / 清单 0.7 / 无资料 0.3 / 待核 0.2）+ 榜单 25（`25×(1-(n-1)/10)`）+ 覆盖 20（2km 内已收录住宅数归一）+ 完整度 15（坐标 / 出处 / 2026 年份 各 5）。

## 主要接口

```
GET  /api/health  /api/config  /api/cities
GET  /api/schools       全量名单 + 成绩构成（sort=score|name，level 筛选，q 搜索）
POST /api/blocks/at     落点判定：给定经纬度返回 in/estimate/out/unknown 四态与命中块
GET  /api/blocks        按视图范围取块；GET /api/blocks/{id}
GET  /api/source/{id}   出处处方；/raw 读原文
POST /api/ai/judge      研判（单校 / 多校 / 落点）
POST /api/ai/enrich     资料补全 → 候选块入待核队列
```

## 已知限制

1. 榜单仅覆盖 10 所，其余学校该项计 0 分，综合分区分度主要来自资料与覆盖。
2. 管城 4 所缺校点坐标，按"宁可缺图、不可错挂"不出几何。
3. 惠济 6 所仅清单定位点不足，长期停留 D 级。
4. 无鉴权、无 HTTPS，当前定位是本机单用户工具。
5. 仅在 Chrome 桌面（1280/1440/1920）验收，移动端与 Firefox/Safari 未验证。

## 数据来源与合规

行政区界与校点来自高德开放平台；四至原文来自各区教育局公示与学校招生简章（含公众号原文，已存 `data/inbox/`）；路网骨架来自 OpenStreetMap（ODbL）。数据仅用于个人研究与教学演示，转载或商用请自行核对授权与原文。
