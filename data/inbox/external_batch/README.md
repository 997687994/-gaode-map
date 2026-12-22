# 外部批次入口（人工整理的「校名 → 四至原文 → 来源 URL」成批数据）

本目录是 `scripts/ingest_wechat_links.py` 的**外部补录批次**输入口。
公众号链接收件箱（`data/inbox/wechat_links.txt`）用于交给脚本自行抓正文；
本目录用于人工已把四至原文抄好、直接成批交来的情况——脚本不联网，直接读这里的文件。

- 支持两种格式：**CSV**（`*.csv`）与 **JSON 数组**（`*.json`）；两种可混放。
- 每次运行扫描本目录全部 `*.csv` / `*.json`；也可用 `--batch 路径` 指定单个文件或目录。
- 默认 dry-run：只写 `data/reports/wechat_ingest.json`，不连库；`--apply` 才入库。

## 1. 字段定义

| 列名 | 必填 | 说明 |
| --- | --- | --- |
| `district` | 是 | 区名，须与库内/清单一致：金水区 / 中原区 / 二七区 / 管城回族区 / 惠济区 / 郑东新区 |
| `school` | 是 | 学校全称（与 `scope_levels.json` 一致最稳妥；带校区/括号也要写全） |
| `rule_text` | 是 | 四至原文，照抄公示正文，如「农业南路以东，东风南路以西，商都路以南，陇海路以北」 |
| `source_url` | 是 | 来源文章 URL（公众号文章链接或其他公示页），用于 source 表补 official 出处 |
| `doc_title` | 否 | 文章标题，写入 source.title |
| `pub_date` | 否 | 发布日期，`YYYY-MM-DD` 或 `YYYY-MM`；缺失留空 |

## 2. CSV 示例（`batch_2025.csv`）

```csv
district,school,rule_text,source_url,doc_title,pub_date
惠济区,郑州市惠济区艺术小学,南阳路以东，京广铁路以西，新苑路以南，英才街以北,https://mp.weixin.qq.com/s/EXAMPLE1,2025年惠济区艺术小学一年级招生范围,2025-08-19
管城回族区,郑州市管城回族区东关小学,城东路以东，紫荆山路以西，东关街以南，东大街以北,https://mp.weixin.qq.com/s/EXAMPLE2,管城回族区东关小学2025报名须知,2025-08-20
```

## 3. JSON 示例（`batch_2025.json`）

```json
[
  {
    "district": "惠济区",
    "school": "郑州市惠济区艺术小学",
    "rule_text": "南阳路以东，京广铁路以西，新苑路以南，英才街以北",
    "source_url": "https://mp.weixin.qq.com/s/EXAMPLE1",
    "doc_title": "2025年惠济区艺术小学一年级招生范围",
    "pub_date": "2025-08-19"
  },
  {
    "district": "管城回族区",
    "school": "郑州市管城回族区东关小学",
    "rule_text": "城东路以东，紫荆山路以西，东关街以南，东大街以北",
    "source_url": "https://mp.weixin.qq.com/s/EXAMPLE2",
    "doc_title": "管城回族区东关小学2025报名须知",
    "pub_date": "2025-08-20"
  }
]
```

## 4. 入库口径（与 `scripts/ingest_levels.py` 一致）

- 自检通过才入：面积 0.03~40 km²、校点在面内、`district_ratio ≥ 0.85`（出区不超过 15%）。
- 通过后 catchment 按 `school_id + year=2025` upsert：`geom_kind=official_four_side`，
  `rule_type=road_box`，`confidence=official`，几何存 **WGS84**。
- source 表按 URL 去重补一条 `official` 出处；URL 已存在则复用原 source_id。
- 不达标条目只进 `wechat_ingest.json` 的失败/待复核清单，**不入库**，并写明原因。
- 校点存疑 / 缺坐标（`school_coords.json` 里 status≠ok）的条目不做四至围合，
  记为 `no_geo`，先补校点再补划片。
