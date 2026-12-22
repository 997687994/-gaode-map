-- v1.1 划片块与联网候选（按 memory/01_数据字典.md 第 9 节）
-- 幂等：可重复执行（列已存在会报 1060，脚本外层忽略即可）

ALTER TABLE catchment
  ADD COLUMN geometry_json   MEDIUMTEXT NULL COMMENT '多边形环 [[lng,lat],...]，NULL=未描点',
  ADD COLUMN geom_kind       ENUM('official','derived','textonly') NOT NULL DEFAULT 'textonly' COMMENT 'official=人工描点/derived=凸包推演/textonly=待描点',
  ADD COLUMN geom_updated_at DATETIME NULL COMMENT '边界更新时刻';

CREATE TABLE IF NOT EXISTS candidate_block (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  city_name     VARCHAR(32)  NOT NULL COMMENT '城市名（候选阶段可能无 adcode）',
  school_name   VARCHAR(128) NOT NULL COMMENT '联网得到的校名',
  evidence_url  VARCHAR(512) NOT NULL COMMENT '必填，抓不到出处不入库',
  source_title  VARCHAR(255) DEFAULT NULL,
  poly_json     MEDIUMTEXT   DEFAULT NULL COMMENT '候选多边形 [[lng,lat],...]',
  confidence    ENUM('low','medium') NOT NULL DEFAULT 'low' COMMENT '不允许 high（ADR-012）',
  status        ENUM('pending','verified','rejected') NOT NULL DEFAULT 'pending',
  created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_city_status (city_name, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='联网候选划片块（仅 AI 写入，待核）';
