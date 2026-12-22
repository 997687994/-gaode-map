# -*- coding: utf-8 -*-
r"""
坐标补齐脚本（唯一允许写 lng/lat 的入口）
铁律：禁止估算；查不到就保持 NULL + geocode_status='missing'；多义记 'ambiguous' 等人工核。

前置：backend\.env 里填 AMAP_WEB_KEY（高德 Web 服务 Key）。
      没有 Key 时本脚本不联网、不改库，直接提示并退出（退出码 0，CI 可安全调用）。

用法：
    py -3 scripts\geocode_backfill.py                # 补齐全部待核点位
    py -3 scripts\geocode_backfill.py --limit 10     # 只跑 10 条，省配额
    py -3 scripts\geocode_backfill.py --type school  # 只补学校
    py -3 scripts\geocode_backfill.py --dry-run      # 只查不写库

缓存：命中 provider_cache（endpoint=place/text，TTL 30 天）不消耗配额。
"""
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta

import pymysql
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, "backend", ".env")

DSN = dict(host="127.0.0.1", port=3306, user="root", password="123456",
           database="smap_v1", charset="utf8mb4", autocommit=False)

API = "https://restapi.amap.com/v5/place/text"
CITY_ADCODE = "410100"      # 郑州
TTL_DAYS = 30               # 地理编码缓存 30 天（03_数据源与合规 第5节）
SLEEP = 0.35                # 单次请求间隔，避免触发限流
TYPES = {"school": "141203|141202", "residence": "120300"}
OK_SCORE = 0.80             # < 0.8 记 ambiguous（01_数据字典 第11节）


def load_env(path):
    env = {}
    if not os.path.isfile(path):
        return env
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.split("#")[0].strip().strip('"').strip("'")
            env[k.strip()] = v
    return env


def norm(name):
    for ch in "（）()·、,， ":
        name = name.replace(ch, "")
    return name


def score(target, matched):
    a, b = norm(target), norm(matched)
    if a == b:
        return 1.00
    if a and b and (a in b or b in a):
        return 0.85
    return 0.50


def cache_get(cur, key):
    cur.execute("SELECT payload_json FROM provider_cache WHERE cache_key=%s AND expires_at>NOW()", (key,))
    row = cur.fetchone()
    return json.loads(row[0]) if row else None


def cache_put(cur, key, payload):
    cur.execute("""REPLACE INTO provider_cache (cache_key,provider,endpoint,payload_json,created_at,expires_at)
                   VALUES (%s,'amap','place/text',%s,NOW(),%s)""",
                (key, json.dumps(payload, ensure_ascii=False),
                 datetime.now() + timedelta(days=TTL_DAYS)))


def query(key, name, types):
    params = {"key": key, "keywords": name, "region": CITY_ADCODE, "city_limit": "true",
              "page_size": 5, "types": types, "show_fields": "business"}
    resp = requests.get(API, params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


def pick(payload, name):
    """在 POI 结果里挑最像的一条；返回 (matched_name, lng, lat, poi_id, score) 或 None"""
    pois = payload.get("pois") or []
    best = None
    for p in pois:
        m = p.get("name") or ""
        loc = p.get("location") or ""
        if "," not in loc:
            continue
        s = score(name, m)
        if best is None or s > best[4]:
            lng, lat = (float(x) for x in loc.split(",")[:2])
            best = (m, lng, lat, p.get("id"), s)
    return best


def main():
    args = sys.argv[1:]
    if "--help" in args or "-h" in args:
        print(__doc__)
        return 0

    env = load_env(ENV_PATH)
    key = env.get("AMAP_WEB_KEY", "").strip()

    conn = pymysql.connect(**DSN)
    cur = conn.cursor()

    def pending(t):
        cur.execute("SELECT COUNT(*) FROM `%s` WHERE city_id=1 AND lng IS NULL" % t)
        return cur.fetchone()[0]

    total_pending = pending("school") + pending("residence")

    if not key:
        print("[跳过] backend\\.env 里 AMAP_WEB_KEY 为空，未联网、未改库。")
        print("       当前待补坐标：school=%d  residence=%d（全部保持 NULL + missing，符合“禁止估算”）"
              % (pending("school"), pending("residence")))
        print("       填好后重跑：py -3 scripts\\geocode_backfill.py")
        print("       Key 申请：https://lbs.amap.com/  创建应用 → 添加 Key → 服务平台选「Web服务」")
        print("       注意：Web 服务 Key 只放后端 .env，不进前端、不进 git。")
        conn.close()
        return 0

    want = None
    limit = 0
    dry = "--dry-run" in args
    for i, a in enumerate(args):
        if a == "--type" and i + 1 < len(args):
            want = args[i + 1]
        if a == "--limit" and i + 1 < len(args):
            limit = int(args[i + 1])
    targets = [want] if want else ["school", "residence"]

    stat = {"ok": 0, "ambiguous": 0, "missing": 0, "error": 0, "cached": 0, "calls": 0}
    done = 0

    for t in targets:
        cur.execute("SELECT id,name FROM `%s` WHERE city_id=1 AND lng IS NULL ORDER BY id" % t)
        rows = cur.fetchall()
        for rid, name in rows:
            if limit and done >= limit:
                break
            done += 1
            params_sig = "|".join(["amap", "place/text", name, CITY_ADCODE, TYPES[t]])
            ckey = hashlib.sha1(params_sig.encode("utf-8")).hexdigest()

            payload = cache_get(cur, ckey)
            if payload is not None:
                stat["cached"] += 1
            else:
                try:
                    payload = query(key, name, TYPES[t])
                    stat["calls"] += 1
                    time.sleep(SLEEP)
                except Exception as exc:                      # 网络/配额问题：不改库，继续下一条
                    stat["error"] += 1
                    print("  [错误] %s %s：%s" % (t, name, exc))
                    continue
                if payload.get("status") == "1":
                    cache_put(cur, ckey, payload)

            best = pick(payload, name)
            if best is None:
                status, matched, s, lng, lat, poi = "missing", None, None, None, None, None
            else:
                matched, lng, lat, poi, s = best
                status = "ok" if s >= OK_SCORE else "ambiguous"

            stat[status] += 1
            print("  [%-9s] %s %-32s -> %s (score=%s)" % (status, t, name, matched, s))

            if dry:
                continue

            if status == "ok":
                cur.execute("UPDATE `%s` SET lng=%%s, lat=%%s, geocode_status='ok', amap_poi_id=%%s "
                            "WHERE id=%%s" % t, (lng, lat, poi, rid))
            else:
                cur.execute("UPDATE `%s` SET lng=NULL, lat=NULL, geocode_status=%%s WHERE id=%%s" % t,
                            (status, rid))
            cur.execute("""INSERT INTO geocode_log
                (target_type,target_id,provider,query,matched_name,score,status)
                VALUES (%s,%s,'amap',%s,%s,%s,%s)""",
                        (t, rid, name, matched, s, status))

        if limit and done >= limit:
            break

    if not dry:
        conn.commit()
    conn.close()

    print("\n== 结果 ==")
    print("  目标 %d 条（原本待核 %d）｜ok=%d ambiguous=%d missing=%d 错误=%d"
          % (done, total_pending, stat["ok"], stat["ambiguous"], stat["missing"], stat["error"]))
    print("  实际调用高德 %d 次，命中缓存 %d 次" % (stat["calls"], stat["cached"]))
    if stat["ambiguous"]:
        print("  ambiguous 需人工核：看 geocode_log 里 score<0.8 的行，别直接改坐标凑数")
    print("  收尾请跑：py -3 scripts\\verify_db.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
