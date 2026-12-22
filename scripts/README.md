# scripts｜S1 数据层运维脚本

四个脚本，全部在项目根目录执行（`cd D:\叠图智能地图`）。Python 用 `py -3`，PowerShell 5.1，无 bash。

| 脚本 | 干什么 | 什么时候用 |
|---|---|---|
| `rebuild_db.py` | 跑 `db\schema.sql` → 跑 `seed\seed_data.py --reset` → 跑 `verify_db.py` | 第一次搭库、改过表结构、想彻底重来 |
| `geocode_backfill.py` | 用高德 Web 服务把 `lng/lat` 补齐，写 `geocode_log` | 拿到 `AMAP_WEB_KEY` 之后 |
| `verify_db.py` | 结构 + 数量 + 口径自查，输出数据指纹 | 每次改完数据都跑 |
| `rebuild_db.py` 里的 `find_mysql()` | 自动定位 `mysql.exe`（默认 8.4） | 换机器时改这里 |

## 常用命令

```powershell
cd D:\叠图智能地图

# 彻底重建（会清空数据，含已回填坐标）
py -3 scripts\rebuild_db.py

# 只更新种子，保留已回填坐标（幂等 upsert）
py -3 seed\seed_data.py

# 自查 + 数据指纹
py -3 scripts\verify_db.py

# 补坐标（Key 为空时不会联网，也不会改库，直接提示退出）
py -3 scripts\geocode_backfill.py --limit 10
```

## 补坐标的前置

`backend\.env` 里填：

```
AMAP_WEB_KEY=你的高德Web服务Key
```

- 必须是「Web服务」类型的 Key，不是 JS API Key。
- 只放后端 `.env`，不写进代码、不进前端、不进 git。
- 命中 `provider_cache`（TTL 30 天）不消耗配额；配额 5000 次/月。

## 幂等怎么保证

- 有稳定业务键的表用 `INSERT ... ON DUPLICATE KEY UPDATE`：`school`/`residence`(city_id+name)、`ranking`(list_key+rank_no)、`catchment`(school_id+year)、`policy_note`(city_id+year+title)、`link_clue`(residence_id+school_id+clue_type+year)。
- `school`/`residence` 的更新语句**不含** `lng/lat/geocode_status/amap_poi_id`，所以重跑种子不会冲掉坐标。
- `verify_db.py` 最后一行 `FINGERPRINT` 就是幂等的判据：连跑两遍 `seed\seed_data.py`，指纹必须一样。

## 出问题先看

| 现象 | 原因 | 处理 |
|---|---|---|
| `找不到 mysql.exe` | 客户端路径不同 | 改 `rebuild_db.py` 的 `MYSQL_CANDIDATES` |
| `FINGERPRINT` 两遍不一样 | 有人手改了表数据，或种子用了 `INSERT` 而非 upsert | 跑 `rebuild_db.py` 归零后再比 |
| `ambiguous` 一堆 | 校名/小区名与 POI 名差异大 | 看 `geocode_log` 里的 `matched_name` 与 `score`，人工确认后改 `amap_poi_id` 或补 `short_name`，**不要**手填坐标 |
