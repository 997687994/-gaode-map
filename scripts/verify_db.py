# -*- coding: utf-8 -*-
r"""
S1 数据层自查（验收口径）
    ① 11 张表 / 字段名 / 类型 / 枚举 与 memory\01_数据字典.md 一致（查 information_schema）
    ② seed 幂等：本脚本输出的“数据指纹”连跑两遍必须相同
    ③ 郑州精标数量达标：小学 ≥10、初中 ≥10、住宅 ≥30、榜单 ≥2 份且每份 10 条、政策 ≥4
    ④ 每条业务行都挂 source_id；坐标缺失必须是 NULL + geocode_status='missing'

用法：
    py -3 scripts\verify_db.py
退出码：0 全通过 / 1 有 FAIL
"""
import hashlib
import os
import sys

import pymysql

DSN = dict(host="127.0.0.1", port=3306, user="root", password="123456",
           database="smap_v1", charset="utf8mb4")

# ---------------------------------------------------------------- 期望结构（抄自 01_数据字典.md）
# table -> [(column, data_type), ...] 顺序即字典顺序
EXPECTED = {
    "city": [("id", "int"), ("name", "varchar"), ("adcode", "varchar"), ("citycode", "varchar"),
             ("center_lng", "decimal"), ("center_lat", "decimal"), ("default_zoom", "tinyint"),
             ("full_mode", "tinyint"), ("is_default", "tinyint"), ("created_at", "datetime")],
    "source": [("id", "int"), ("title", "varchar"), ("publisher", "varchar"), ("url", "varchar"),
               ("publish_year", "smallint"), ("kind", "enum"), ("credibility", "tinyint"),
               ("note", "varchar")],
    "school": [("id", "int"), ("city_id", "int"), ("name", "varchar"), ("short_name", "varchar"),
               ("level", "enum"), ("nature", "enum"), ("district", "varchar"), ("address", "varchar"),
               ("lng", "decimal"), ("lat", "decimal"), ("geocode_status", "enum"),
               ("amap_poi_id", "varchar"), ("source_id", "int"), ("data_year", "smallint"),
               ("remark", "varchar"), ("created_at", "datetime")],
    "residence": [("id", "int"), ("city_id", "int"), ("name", "varchar"), ("district", "varchar"),
                  ("address", "varchar"), ("lng", "decimal"), ("lat", "decimal"),
                  ("geocode_status", "enum"), ("amap_poi_id", "varchar"), ("source_id", "int"),
                  ("build_year", "smallint"), ("remark", "varchar"), ("created_at", "datetime")],
    "catchment": [("id", "int"), ("school_id", "int"), ("year", "smallint"), ("rule_type", "enum"),
                  ("rule_text", "text"), ("units_json", "json"), ("boundary_json", "json"),
                  ("source_id", "int"), ("confidence", "enum"), ("note", "varchar")],
    "ranking": [("id", "int"), ("list_key", "varchar"), ("list_title", "varchar"), ("level", "enum"),
                ("rank_no", "smallint"), ("school_name", "varchar"), ("school_id", "int"),
                ("year", "smallint"), ("source_id", "int"), ("caliber", "varchar")],
    "link_clue": [("id", "int"), ("residence_id", "int"), ("school_id", "int"), ("clue_type", "enum"),
                  ("year", "smallint"), ("evidence", "text"), ("source_id", "int"),
                  ("confidence", "enum"), ("is_exception", "tinyint"), ("exception_desc", "varchar")],
    "policy_note": [("id", "int"), ("city_id", "int"), ("level", "varchar"), ("year", "smallint"),
                    ("title", "varchar"), ("content", "text"), ("source_id", "int")],
    "search_session": [("id", "varchar"), ("city_id", "int"), ("conditions_json", "json"),
                       ("result_summary_json", "json"), ("created_at", "datetime"),
                       ("updated_at", "datetime")],
    "provider_cache": [("cache_key", "varchar"), ("provider", "varchar"), ("endpoint", "varchar"),
                       ("payload_json", "mediumtext"), ("created_at", "datetime"),
                       ("expires_at", "datetime")],
    "geocode_log": [("id", "int"), ("target_type", "enum"), ("target_id", "int"),
                    ("provider", "varchar"), ("query", "varchar"), ("matched_name", "varchar"),
                    ("score", "decimal"), ("status", "enum"), ("created_at", "datetime")],
}

# 枚举值与字典完全一致的四个字段
EXPECTED_ENUM = {
    ("school", "level"): ["primary", "junior", "senior"],
    ("school", "nature"): ["public", "private"],
    ("school", "geocode_status"): ["ok", "missing", "ambiguous"],
    ("source", "kind"): ["official", "media", "ranking", "map_poi", "manual"],
    ("catchment", "rule_type"): ["road_box", "community_units", "unknown"],
    ("catchment", "confidence"): ["official", "media", "inferred"],
    ("link_clue", "clue_type"): ["official", "inferred", "policy", "exception"],
    ("link_clue", "confidence"): ["high", "medium", "low"],
    ("search_session", "mode"): None,      # mode 只在 JSON 里，不是列
}

# 字典明文写出的索引
EXPECTED_INDEX = {
    "school": ["uk_city_name", "idx_city_level", "idx_geo"],
    "residence": ["uk_city_name", "idx_geo"],
    "ranking": ["uk_list_rank"],
    "link_clue": ["idx_res", "idx_res_school"],
}

FAILS = []
PASSES = []


def ok(msg):
    PASSES.append(msg)
    print("  [PASS] " + msg)


def bad(msg):
    FAILS.append(msg)
    print("  [FAIL] " + msg)


def main():
    conn = pymysql.connect(**DSN)
    cur = conn.cursor()

    print("== ① 结构自查（information_schema）==")
    cur.execute("""SELECT table_name, table_type FROM information_schema.tables
                   WHERE table_schema='smap_v1' ORDER BY table_name""")
    tables = cur.fetchall()
    base = [t for t, ty in tables if ty == "BASE TABLE"]
    views = [t for t, ty in tables if ty == "VIEW"]
    if sorted(base) == sorted(EXPECTED.keys()):
        ok("基础表 %d 张，表名与字典一致" % len(base))
    else:
        bad("表名不一致：多=%s 少=%s" % (sorted(set(base) - set(EXPECTED)),
                                     sorted(set(EXPECTED) - set(base))))
    if views:
        bad("存在契约外视图：%s（字典只有 11 张表）" % views)
    else:
        ok("无契约外视图")

    for tbl, cols in EXPECTED.items():
        cur.execute("""SELECT column_name, data_type, column_type, is_nullable, column_key
                       FROM information_schema.columns
                       WHERE table_schema='smap_v1' AND table_name=%s ORDER BY ordinal_position""", (tbl,))
        got = cur.fetchall()
        got_names = [c[0] for c in got]
        exp_names = [c[0] for c in cols]
        if got_names == exp_names:
            ok("%-16s 字段 %2d 个，名称与顺序一致" % (tbl, len(got_names)))
        else:
            missing = [c for c in exp_names if c not in got_names]
            extra = [c for c in got_names if c not in exp_names]
            if missing or extra:
                bad("%-16s 字段不符：缺=%s 多=%s" % (tbl, missing, extra))
            else:
                bad("%-16s 字段顺序与字典不同：%s" % (tbl, got_names))
        # 类型
        type_bad = [(c, got_names and dict((g[0], g[1]) for g in got).get(c))
                    for c, t in cols if dict((g[0], g[1]) for g in got).get(c) != t]
        if type_bad:
            bad("%-16s 类型不符：%s" % (tbl, type_bad))

    for (tbl, col), want in [(k, v) for k, v in EXPECTED_ENUM.items() if v]:
        cur.execute("""SELECT column_type FROM information_schema.columns
                       WHERE table_schema='smap_v1' AND table_name=%s AND column_name=%s""", (tbl, col))
        row = cur.fetchone()
        if not row:
            bad("枚举字段不存在：%s.%s" % (tbl, col))
            continue
        ctype = row[0]
        inside = ctype[ctype.find("(") + 1:ctype.rfind(")")].replace("'", "").split(",")
        if inside == want:
            ok("枚举 %s.%s = %s" % (tbl, col, inside))
        else:
            bad("枚举 %s.%s 不符：库=%s 字典=%s" % (tbl, col, inside, want))

    for tbl, idxs in EXPECTED_INDEX.items():
        cur.execute("""SELECT DISTINCT index_name FROM information_schema.statistics
                       WHERE table_schema='smap_v1' AND table_name=%s""", (tbl,))
        have = [r[0] for r in cur.fetchall()]
        miss = [i for i in idxs if i not in have]
        if miss:
            bad("%s 缺索引：%s（现有 %s）" % (tbl, miss, have))
        else:
            ok("%s 索引齐备：%s" % (tbl, idxs))

    print("== ③ 数量与口径 ==")
    def one(sql, args=None):
        cur.execute(sql, args or ())
        return cur.fetchone()[0]

    checks = [
        ("小学 ≥10", one("SELECT COUNT(*) FROM school WHERE level='primary'"), 10),
        ("初中 ≥10", one("SELECT COUNT(*) FROM school WHERE level='junior'"), 10),
        ("住宅 ≥30", one("SELECT COUNT(*) FROM residence"), 30),
        ("榜单族 ≥2", one("SELECT COUNT(DISTINCT list_key) FROM ranking"), 2),
        ("政策说明 ≥4", one("SELECT COUNT(*) FROM policy_note"), 4),
    ]
    for label, got, need in checks:
        (ok if got >= need else bad)("%s：实际 %d" % (label, got))

    cur.execute("""SELECT list_key, COUNT(*) c FROM ranking GROUP BY list_key""")
    for k, c in cur.fetchall():
        (ok if c == 10 else bad)("榜单 %s 条数 = %d（要求 10）" % (k, c))

    for tbl in ["school", "residence", "catchment", "link_clue", "ranking", "policy_note"]:
        n = one("SELECT COUNT(*) FROM `%s` WHERE source_id IS NULL" % tbl)
        (ok if n == 0 else bad)("%s 无 source_id 为空的行" % tbl if n == 0 else
                                "%s 有 %d 行 source_id 为空" % (tbl, n))

    for tbl in ["school", "residence"]:
        n = one("""SELECT COUNT(*) FROM `%s`
                   WHERE (lng IS NULL) <> (lat IS NULL)
                      OR (lng IS NULL AND geocode_status='ok')
                      OR (lng IS NOT NULL AND geocode_status='missing')""" % tbl)
        (ok if n == 0 else bad)("%s 坐标与 geocode_status 一致（违例 %d 行）" % (tbl, n))

    n = one("""SELECT COUNT(*) FROM link_clue c JOIN residence r ON r.id=c.residence_id
               WHERE r.lng IS NULL AND c.confidence='high'""")
    print("  [INFO] 坐标待核但已有 high 线索的行：%d（允许：线索来自公告文本，与坐标无关）" % n)

    n = one("SELECT COUNT(*) FROM link_clue WHERE confidence='low'")
    print("  [INFO] confidence='low' 线索 %d 条（前端必须显示“待核”）" % n)
    n = one("SELECT COUNT(*) FROM catchment WHERE rule_type='unknown'")
    print("  [INFO] rule_type='unknown' 划片 %d 条（只有示意图、无文字规则）" % n)

    print("== 行数 ==")
    counts = {}
    for tbl in EXPECTED:
        counts[tbl] = one("SELECT COUNT(*) FROM `%s`" % tbl)
        print("  %-16s = %d" % (tbl, counts[tbl]))

    print("== ② 数据指纹（连跑两遍 seed 应完全相同）==")
    h = hashlib.md5()
    for tbl in sorted(EXPECTED):
        cur.execute("""SELECT column_name FROM information_schema.columns
                       WHERE table_schema='smap_v1' AND table_name=%s
                         AND column_name NOT IN ('created_at','updated_at')
                       ORDER BY ordinal_position""", (tbl,))
        cols = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT %s FROM `%s` ORDER BY 1" % (",".join("`%s`" % c for c in cols), tbl))
        rows = cur.fetchall()
        chunk = "|".join(",".join("" if v is None else str(v) for v in row) for row in rows)
        h.update((tbl + ":" + chunk).encode("utf-8"))
    print("  FINGERPRINT = " + h.hexdigest())

    conn.close()
    print("\n== 结论 ==  PASS %d / FAIL %d" % (len(PASSES), len(FAILS)))
    if FAILS:
        for f in FAILS:
            print("  - " + f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
