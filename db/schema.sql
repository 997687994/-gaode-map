-- ============================================================
-- 智能地图 · 数据库结构  v1.1
-- 库：smap_v1   字符集：utf8mb4   排序：utf8mb4_0900_ai_ci   引擎：InnoDB
-- 依据：memory/01_数据字典.md（字段/枚举改动先改字典再改这里）
-- 执行：py -3 scripts\rebuild_db.py      （推荐，会顺带跑 seed + 自查）
--       & D:\mysql8\bin\mysql.bat -uroot -p123456 --default-character-set=utf8mb4 -e "source db/schema.sql"
-- v1.1 变更（相对 v1.0，仅新增索引/唯一键，未改任何字段名、类型、枚举）：
--   1. link_clue 补 idx_res_school(residence_id, school_id)  —— 字典第7节明文要求
--   2. catchment 增 uk_school_year(school_id, year)          —— 一校一年一条规则，seed 幂等依赖
--   3. policy_note 增 uk_city_year_title(city_id, year, title) —— seed 幂等依赖
--   4. 删除视图 v_residence_clue（字典只有 11 张表，视图不在契约内）
-- ============================================================

CREATE DATABASE IF NOT EXISTS `smap_v1`
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE `smap_v1`;

DROP VIEW IF EXISTS v_residence_clue;

SET FOREIGN_KEY_CHECKS = 0;
DROP TABLE IF EXISTS geocode_log, provider_cache, search_session, link_clue,
  policy_note, ranking, catchment, residence, school, source, city;
SET FOREIGN_KEY_CHECKS = 1;

-- 1. city 城市（白名单 + 默认城市）-----------------------------
CREATE TABLE city (
  id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
  name         VARCHAR(40)  NOT NULL                COMMENT '城市名，如郑州',
  adcode       VARCHAR(12)  NOT NULL                COMMENT '高德行政区划 adcode，如 410100',
  citycode     VARCHAR(12)  DEFAULT NULL            COMMENT '高德 citycode，如 0371',
  center_lng   DECIMAL(10,6) NOT NULL               COMMENT '地图初始中心经度',
  center_lat   DECIMAL(10,6) NOT NULL               COMMENT '地图初始中心纬度',
  default_zoom TINYINT      NOT NULL DEFAULT 12,
  full_mode    TINYINT      NOT NULL DEFAULT 0      COMMENT '1=完整模式（有榜单/线索） 0=检索模式',
  is_default   TINYINT      NOT NULL DEFAULT 0      COMMENT '1=默认城市',
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_city_adcode (adcode)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='城市白名单';

-- 2. source 数据出处（一切可追溯的根）-------------------------
CREATE TABLE source (
  id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
  title        VARCHAR(200) NOT NULL,
  publisher    VARCHAR(80)  DEFAULT NULL            COMMENT '发布方',
  url          VARCHAR(500) DEFAULT NULL            COMMENT '原文链接，可空（纸质/图示/人工录入）',
  publish_year SMALLINT     NOT NULL                COMMENT '数据年份，必填',
  kind         ENUM('official','media','ranking','map_poi','manual') NOT NULL,
  credibility  TINYINT      NOT NULL DEFAULT 3      COMMENT '1~5，5=官方原文',
  note         VARCHAR(500) DEFAULT NULL,
  local_path   VARCHAR(300) DEFAULT NULL       COMMENT '本地原文路径（公众号 txt 等）',
  PRIMARY KEY (id),
  KEY idx_kind (kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='一切结论的追溯根';

-- 3. school 学校 ----------------------------------------------
CREATE TABLE school (
  id             INT UNSIGNED NOT NULL AUTO_INCREMENT,
  city_id        INT UNSIGNED NOT NULL              COMMENT '城市隔离钥匙',
  name           VARCHAR(120) NOT NULL              COMMENT '全称',
  short_name     VARCHAR(60)  DEFAULT NULL          COMMENT '简称，用于搜索匹配',
  level          ENUM('primary','junior','senior') NOT NULL,
  nature         ENUM('public','private') NOT NULL DEFAULT 'public',
  district       VARCHAR(40)  DEFAULT NULL          COMMENT '区，如金水区',
  address        VARCHAR(200) DEFAULT NULL          COMMENT '地址文本',
  lng            DECIMAL(10,6) DEFAULT NULL         COMMENT 'NULL=未定位',
  lat            DECIMAL(10,6) DEFAULT NULL         COMMENT 'NULL=未定位',
  geocode_status ENUM('ok','missing','ambiguous') NOT NULL DEFAULT 'missing',
  amap_poi_id    VARCHAR(40)  DEFAULT NULL          COMMENT '高德 POI id，去重用',
  source_id      INT UNSIGNED NOT NULL              COMMENT '校名/地址的出处',
  data_year      SMALLINT     DEFAULT NULL          COMMENT '该条信息年份',
  remark         VARCHAR(300) DEFAULT NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_city_name (city_id, name),
  KEY idx_city_level (city_id, level),
  KEY idx_geo (lng, lat),
  CONSTRAINT fk_school_city   FOREIGN KEY (city_id)   REFERENCES city(id)   ON DELETE CASCADE,
  CONSTRAINT fk_school_source FOREIGN KEY (source_id) REFERENCES source(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='学校点位';

-- 4. residence 住宅小区 ---------------------------------------
CREATE TABLE residence (
  id             INT UNSIGNED NOT NULL AUTO_INCREMENT,
  city_id        INT UNSIGNED NOT NULL,
  name           VARCHAR(120) NOT NULL,
  district       VARCHAR(40)  DEFAULT NULL,
  address        VARCHAR(200) DEFAULT NULL,
  lng            DECIMAL(10,6) DEFAULT NULL         COMMENT 'NULL=未定位',
  lat            DECIMAL(10,6) DEFAULT NULL         COMMENT 'NULL=未定位',
  geocode_status ENUM('ok','missing','ambiguous') NOT NULL DEFAULT 'missing',
  amap_poi_id    VARCHAR(40)  DEFAULT NULL,
  source_id      INT UNSIGNED NOT NULL,
  build_year     SMALLINT     DEFAULT NULL          COMMENT '建成年份（不是房价信息）',
  remark         VARCHAR(300) DEFAULT NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_city_name (city_id, name),
  KEY idx_geo (lng, lat),
  CONSTRAINT fk_res_city   FOREIGN KEY (city_id)   REFERENCES city(id)   ON DELETE CASCADE,
  CONSTRAINT fk_res_source FOREIGN KEY (source_id) REFERENCES source(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='住宅点位（非房源）';

-- 5. catchment 划片规则（小学主力，初中一般无）---------------
CREATE TABLE catchment (
  id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
  school_id     INT UNSIGNED NOT NULL,
  year          SMALLINT     NOT NULL               COMMENT '划片口径年份（v1.5 起统一 2026）',
  source_year   SMALLINT     DEFAULT NULL             COMMENT '原始公示年份（对照用，如 2025）',
  rule_type     ENUM('road_box','community_units','unknown') NOT NULL,
  rule_text     TEXT                                COMMENT '原文',
  units_json    JSON         DEFAULT NULL           COMMENT '[{community,buildings,exclude,note}]',
  boundary_json JSON         DEFAULT NULL           COMMENT '粗略围合矩形 {sw:[lng,lat],ne:[lng,lat]}，仅作参考显示',
  source_id     INT UNSIGNED NOT NULL               COMMENT '必须指向学校公告或官方页面',
  confidence    ENUM('official','media','inferred') NOT NULL DEFAULT 'official',
  note          VARCHAR(500) DEFAULT NULL,
  geometry_json   MEDIUMTEXT NULL                    COMMENT '多边形环 [[lng,lat],...]，NULL=未描点',
  geom_kind       ENUM('official','official_four_side','official_trace','derived','textonly')
                  NOT NULL DEFAULT 'textonly'
                  COMMENT 'v1.2：official_four_side=2025公示四至+OSM几何化（唯一上图口径）；derived/textonly 已下架',
  geom_method     VARCHAR(20) NULL                   COMMENT 'v1.2：polygonize / halfplane / trace',
  geom_updated_at DATETIME NULL                      COMMENT '边界更新时刻',
  PRIMARY KEY (id),
  UNIQUE KEY uk_school_year (school_id, year),
  KEY idx_school_year (school_id, year),
  CONSTRAINT fk_cat_school FOREIGN KEY (school_id) REFERENCES school(id) ON DELETE CASCADE,
  CONSTRAINT fk_cat_source FOREIGN KEY (source_id) REFERENCES source(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='划片规则（小学楼院/道路）';

-- 6. ranking 榜单（民间，非官方）-----------------------------
CREATE TABLE ranking (
  id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
  list_key    VARCHAR(50)  NOT NULL                 COMMENT '榜单一族标识，如 zz_primary_2024',
  list_title  VARCHAR(120) NOT NULL,
  level       ENUM('primary','junior','senior') NOT NULL,
  rank_no     SMALLINT     NOT NULL,
  school_name VARCHAR(120) NOT NULL                 COMMENT '榜单原文校名',
  school_id   INT UNSIGNED DEFAULT NULL             COMMENT '匹配成功则回填，未匹配留 NULL',
  year        SMALLINT     NOT NULL,
  source_id   INT UNSIGNED NOT NULL                 COMMENT 'kind 应为 ranking',
  caliber     VARCHAR(120) DEFAULT NULL             COMMENT '口径',
  PRIMARY KEY (id),
  UNIQUE KEY uk_list_rank (list_key, rank_no),
  KEY idx_list_level (list_key, level),
  CONSTRAINT fk_rk_source FOREIGN KEY (source_id) REFERENCES source(id),
  CONSTRAINT fk_rk_school FOREIGN KEY (school_id) REFERENCES school(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='民间榜单（非官方排名）';

-- 7. link_clue 线索（"有线索"开关的唯一依据）-----------------
CREATE TABLE link_clue (
  id             INT UNSIGNED NOT NULL AUTO_INCREMENT,
  residence_id   INT UNSIGNED NOT NULL,
  school_id      INT UNSIGNED NOT NULL,
  clue_type      ENUM('official','inferred','policy','exception') NOT NULL,
  year           SMALLINT     NOT NULL,
  evidence       TEXT,
  source_id      INT UNSIGNED NOT NULL,
  confidence     ENUM('high','medium','low') NOT NULL DEFAULT 'low',
  is_exception   TINYINT      NOT NULL DEFAULT 0    COMMENT '1=楼号例外',
  exception_desc VARCHAR(300) DEFAULT NULL          COMMENT '例外的具体楼号说明',
  PRIMARY KEY (id),
  UNIQUE KEY uk_res_school_type_year (residence_id, school_id, clue_type, year),
  KEY idx_res (residence_id),
  KEY idx_res_school (residence_id, school_id),
  CONSTRAINT fk_clue_res    FOREIGN KEY (residence_id) REFERENCES residence(id) ON DELETE CASCADE,
  CONSTRAINT fk_clue_school FOREIGN KEY (school_id)    REFERENCES school(id)    ON DELETE CASCADE,
  CONSTRAINT fk_clue_source FOREIGN KEY (source_id)    REFERENCES source(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='有线索开关的唯一依据';

-- 8. policy_note 政策说明（不参与命中计算，只做展示）---------
CREATE TABLE policy_note (
  id        INT UNSIGNED NOT NULL AUTO_INCREMENT,
  city_id   INT UNSIGNED NOT NULL,
  level     VARCHAR(20)  NOT NULL                   COMMENT 'primary/junior/senior/all',
  year      SMALLINT     NOT NULL,
  title     VARCHAR(200) NOT NULL,
  content   TEXT,
  source_id INT UNSIGNED NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_city_year_title (city_id, year, title),
  KEY idx_city_level (city_id, level),
  CONSTRAINT fk_pol_city   FOREIGN KEY (city_id)   REFERENCES city(id) ON DELETE CASCADE,
  CONSTRAINT fk_pol_source FOREIGN KEY (source_id) REFERENCES source(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='政策说明（不参与命中计算）';

-- 9. search_session 搜索会话（换城市保留条件的载体）----------
CREATE TABLE search_session (
  id                  VARCHAR(36) NOT NULL          COMMENT 'uuid',
  city_id             INT UNSIGNED NOT NULL,
  conditions_json     JSON NOT NULL                 COMMENT '{levels,items[{school_id,radius_m}],global_radius_m,mode,has_clue}',
  result_summary_json JSON DEFAULT NULL             COMMENT '命中数、耗时、警告',
  created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_city (city_id),
  CONSTRAINT fk_ss_city FOREIGN KEY (city_id) REFERENCES city(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='换城市保留条件的载体';

-- 10. provider_cache 外部调用缓存（省高德配额）---------------
CREATE TABLE provider_cache (
  cache_key    VARCHAR(64) NOT NULL                 COMMENT 'sha1(provider|endpoint|params)',
  provider     VARCHAR(20) NOT NULL                 COMMENT 'amap',
  endpoint     VARCHAR(60) NOT NULL                 COMMENT 'place/text、geocode 等',
  payload_json MEDIUMTEXT NOT NULL                  COMMENT '原始响应',
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  expires_at   DATETIME NOT NULL                    COMMENT '榜单类 TTL 7 天，地理编码 30 天',
  PRIMARY KEY (cache_key),
  KEY idx_expire (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='省高德配额';

-- 11. geocode_log 地理编码审计（"待核"的证据链）--------------
CREATE TABLE geocode_log (
  id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
  target_type  ENUM('school','residence') NOT NULL,
  target_id    INT UNSIGNED NOT NULL,
  provider     VARCHAR(20) NOT NULL DEFAULT 'amap',
  query        VARCHAR(200) DEFAULT NULL,
  matched_name VARCHAR(200) DEFAULT NULL,
  score        DECIMAL(4,2) DEFAULT NULL            COMMENT '匹配分，< 0.8 记 ambiguous',
  status       ENUM('ok','missing','ambiguous') NOT NULL,
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_target (target_type, target_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='待核的证据链';

-- 12. candidate_block 联网候选划片块（v1.1，仅 AI 写入）------
CREATE TABLE IF NOT EXISTS candidate_block (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  city_name     VARCHAR(32)  NOT NULL               COMMENT '城市名（候选阶段可能无 adcode）',
  school_name   VARCHAR(128) NOT NULL               COMMENT '联网得到的校名',
  evidence_url  VARCHAR(512) NOT NULL               COMMENT '必填，抓不到出处不入库',
  source_title  VARCHAR(255) DEFAULT NULL,
  poly_json     MEDIUMTEXT   DEFAULT NULL           COMMENT '候选多边形 [[lng,lat],...]',
  confidence    ENUM('low','medium') NOT NULL DEFAULT 'low' COMMENT '不允许 high（ADR-012）',
  status        ENUM('pending','verified','rejected') NOT NULL DEFAULT 'pending',
  created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_city_status (city_name, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='联网候选划片块（仅 AI 写入，待核）';
