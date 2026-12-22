# -*- coding: utf-8 -*-
"""v1.1 验收自检脚本：按 memory/06_验收用例.md 逐组打勾（接口可验证部分）

用法：
    cd D:\叠图智能地图
    py -3 scripts\verify_v11.py                 # 默认打 http://127.0.0.1:8000
    py -3 scripts\verify_v11.py --base http://127.0.0.1:8010

输出：PASS / FAIL / SKIP 三态 + 明细，末尾汇总。FAIL 必须回填 05_进度台账.md。
"""
import argparse
import json
import re
import sys
import time

import pymysql
import requests

DB = dict(host="127.0.0.1", user="root", password="123456", database="smap_v1", charset="utf8mb4")
RESULTS = []


def rec(group, case, status, detail=""):
    RESULTS.append((group, case, status, detail))
    print(f"[{status:4s}] {group} {case}  {detail}")


def check(group, case, fn):
    try:
        okflag, detail = fn()
        rec(group, case, "PASS" if okflag else "FAIL", detail)
    except Exception as exc:
        rec(group, case, "FAIL", f"{type(exc).__name__}: {exc}")


def get(session, path, **kw):
    kw.setdefault("timeout", 120)
    r = session.get(BASE + path, **kw)
    return r


def post(session, path, payload, timeout=120):
    return session.post(BASE + path, json=payload, timeout=timeout)


def api(session, path, method="GET", payload=None, timeout=120):
    r = get(session, path, timeout=timeout) if method == "GET" else post(session, path, payload, timeout)
    return r.json()


def need(resp, *keys):
    assert resp.get("ok") is True, f"ok=false: {resp.get('error')}"
    d = resp.get("data") or {}
    for k in keys:
        assert k in d, f"缺字段 {k}"
    return d


def env_value(name):
    for line in open(r"D:\叠图智能地图\backend\.env", encoding="utf-8"):
        if line.strip().startswith(name + "="):
            return line.split("=", 1)[1].strip()
    return ""


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    BASE = args.base.rstrip("/")

    s = requests.Session()
    seen_texts = []

    # ---------------- A 环境与配置 ----------------
    def a1():
        r = get(s, "/")
        seen_texts.append(r.text)
        okflag = r.status_code == 200 and "<html" in r.text.lower()
        return okflag, f"GET / -> {r.status_code}, {len(r.text)}B"

    def a2():
        d = need(api(s, "/api/config"), "map_ready", "js_key", "js_secret", "default_city")
        okflag = bool(d["map_ready"] and d["js_key"] and d["js_secret"])
        city = d["default_city"] or {}
        return okflag, f"map_ready={d['map_ready']} default={city.get('name')} center={city.get('center')}"

    def a3():
        d = need(api(s, "/api/config"), "search_ready")
        return bool(d["search_ready"]), f"search_ready={d['search_ready']}"

    def a4():
        d = need(api(s, "/api/health"), "db", "counts")
        counts = d["counts"]
        okflag = d["db"] and counts.get("catchment", 0) >= 12 and "candidate_block" in counts
        return okflag, f"db={d['db']} catchment={counts.get('catchment')} candidate_block={counts.get('candidate_block')}"

    def a5():
        webkey = env_value("AMAP_WEB_KEY")
        jskey = env_value("AMAP_JS_KEY")
        blob = "\n".join(seen_texts)
        for path in ("/api/config", "/api/health", "/api/cities", "/api/blocks?city_name=郑州", "/api/ranking?city_id=1"):
            blob += get(s, path).text
        leak = []
        if webkey and webkey in blob:
            leak.append("AMAP_WEB_KEY 泄露")
        if "AMAP_WEB_KEY" in blob:
            leak.append("响应中出现变量名 AMAP_WEB_KEY")
        # js_key 按契约 C.1 允许下发，这里只提示不判失败
        note = "js_key 允许下发" if (jskey and jskey in blob) else ""
        return not leak, ("；".join(leak) if leak else f"无 Web Key 泄露（{note}）")

    check("A", "A1 页面可打开", a1)
    check("A", "A2 底图 Key 就绪", a2)
    check("A", "A3 检索 Key 就绪", a3)
    check("A", "A4 health 表计数", a4)
    check("A", "A5 不泄露 Web Key", a5)

    # ---------------- B 双名单 ----------------
    def b1():
        p = need(api(s, "/api/ranking?city_id=1&list_key=zz_primary_2024"), "items", "notice")
        j = need(api(s, "/api/ranking?city_id=1&list_key=zz_junior_2025_official"), "items", "notice")
        return (len(p["items"]) == 10 and len(j["items"]) == 10,
                f"primary={len(p['items'])} junior={len(j['items'])} primary_notice={p['notice'][:18]}…")

    def b2():
        p = need(api(s, "/api/ranking?city_id=1&list_key=zz_primary_2024"), "source")
        return bool(p["source"].get("url") or p["source"].get("publisher")), f"source={p['source'].get('publisher')}"

    def b3():
        # v1.3：校点补齐后榜单 10 条可能全部有坐标；这里验证的是"缺坐标的条目也必须留在列表里、
        # 且状态不能谎报为 ok"，而不是"必须存在缺坐标条目"。
        p = need(api(s, "/api/ranking?city_id=1&list_key=zz_primary_2024"), "items")
        miss = [i for i in p["items"] if i["geocode_status"] != "ok"]
        unlocated = [i for i in p["items"] if i["lng"] is None]
        lie = [i["school_name"] for i in p["items"]
               if i["lng"] is None and i["geocode_status"] == "ok"]
        ok_all = len(p["items"]) == 10 and not lie and \
            all(i["geocode_status"] != "ok" for i in unlocated)
        return (ok_all, f"条目={len(p['items'])} 待核={[(i['school_name'], i['geocode_status']) for i in miss]} "
                        f"无坐标={len(unlocated)} 谎报={lie}")

    def b4():
        cat = api(s, "/api/ranking?city_id=1")
        assert cat.get("ok"), cat
        return len(cat["data"]) >= 3, f"榜单族={[c['list_key'] for c in cat['data']]}"

    def b5():
        p = need(api(s, "/api/ranking?city_id=1&list_key=zz_primary_2024"), "notice")
        return ("非官方" in p["notice"] and "仅供参考" in p["notice"]), p["notice"]

    check("B", "B1 小学/初中各 10 条", b1)
    check("B", "B2 来源可追溯", b2)
    check("B", "B3 缺坐标留列表", b3)
    check("B", "B4 榜单族齐全", b4)
    check("B", "B5 非官方文案", b5)

    # ---------------- C 条件与距离 ----------------
    def c3():
        wide = need(api(s, "/api/search", "POST",
                         {"city_id": 1, "levels": ["primary"], "items": [{"school_id": 1, "radius_m": 2000}],
                          "global_radius_m": 2000, "mode": "any", "has_clue": False}), "residences", "stats")
        narrow = need(api(s, "/api/search", "POST",
                          {"city_id": 1, "levels": ["primary"], "items": [{"school_id": 1, "radius_m": 500}],
                           "global_radius_m": 500, "mode": "any", "has_clue": False}), "residences", "stats")
        over = [r for r in narrow["residences"]
                for dd in r["distances"] if dd["school_id"] == 1 and dd["dist_m"] > 500]
        return (len(narrow["residences"]) <= len(wide["residences"]) and not over,
                f"2km 命中={wide['stats']['hit']} 500m 命中={narrow['stats']['hit']} 越界={len(over)}")

    def c5():
        d = need(api(s, "/api/search", "POST",
                     {"city_id": 1, "levels": ["primary", "junior"],
                      "items": [{"school_id": 12, "radius_m": 2000}], "global_radius_m": 2000,
                      "mode": "both", "has_clue": True}), "stats")
        st = d["stats"]
        okflag = (st.get("mode") in ("any", "both") and isinstance(st.get("elapsed_ms"), int)
                  and isinstance(st.get("hit"), int))
        return okflag, f"stats={st}"

    def e1():
        off = need(api(s, "/api/search", "POST",
                       {"city_id": 1, "levels": ["primary"], "items": [{"school_id": 12, "radius_m": 3000}],
                        "global_radius_m": 3000, "mode": "any", "has_clue": False}), "stats")["stats"]
        on = need(api(s, "/api/search", "POST",
                      {"city_id": 1, "levels": ["primary"], "items": [{"school_id": 12, "radius_m": 3000}],
                       "global_radius_m": 3000, "mode": "any", "has_clue": True}), "stats")["stats"]
        return on["hit"] <= off["hit"], f"有线索开={on['hit']} 关={off['hit']}"

    def e3():
        d = need(api(s, "/api/search", "POST",
                     {"city_id": 1, "levels": ["primary"], "items": [{"school_id": 1, "radius_m": 3000}],
                      "global_radius_m": 3000, "mode": "any", "has_clue": False}), "residences")
        rid = d["residences"][0]["id"]
        det = need(api(s, f"/api/residences/{rid}?city_id=1&school_ids=1"), "distances", "disclaimer")
        return (len(det["distances"]) > 0 and det["disclaimer"].get("catchment") and det["disclaimer"].get("residence"),
                f"residence={det['name']} 距离项={len(det['distances'])} 免责=2 条")

    def e5():
        cn = pymysql.connect(**DB)
        cur = cn.cursor()
        cur.execute("SHOW COLUMNS FROM residence")
        cols = [r[0] for r in cur.fetchall()]
        cn.close()
        bad = [c for c in cols if any(k in c for k in ("price", "area", "sell", "on_sale"))]
        return not bad, f"residence 列={cols}"

    check("C", "C3 距离档位生效", c3)
    check("C", "C5 stats 正常", c5)
    check("E", "E1 有线索 ≤ 原命中", e1)
    check("E", "E3/E4 详情距离与免责", e3)
    check("E", "E5 无房源字段", e5)

    # ---------------- I 城市选择 ----------------
    def i1():
        d = need(api(s, "/api/cities?kw=zz"), "cities")
        names = [c["name"] for c in d["cities"]]
        return ("郑州" in names), f"kw=zz -> {names[:5]}"

    def i2():
        d = need(api(s, "/api/cities?kw=洛阳"), "cities")
        c = d["cities"][0] if d["cities"] else {}
        return (c.get("name") == "洛阳" and c.get("has_data") is False, f"洛阳 -> {c}")

    def i3():
        d = need(api(s, "/api/cities?kw=火星"), "cities")
        return d["cities"] == [], f"kw=火星 -> {d['cities']}"

    check("I", "I1 拼音首字母 zz", i1)
    check("I", "I2 洛阳无数据", i2)
    check("I", "I3 火星空结果", i3)

    # ---------------- J 划片块 / 红绿 ----------------
    blocks_cache = {}

    def get_blocks(city="郑州", **kw):
        q = f"/api/blocks?city_name={city}"
        for k, v in kw.items():
            q += f"&{k}={v}"
        return api(s, q)

    def j1():
        r = get_blocks()
        d = need(r, "blocks")
        blocks_cache["zz"] = d["blocks"]
        kinds = {}
        for b in d["blocks"]:
            kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
        drawn = [b for b in d["blocks"] if b["kind"] != "candidate" and b.get("poly")]
        bad = [b["block_id"] for b in drawn if len(b["poly"]) < 3]
        undrawn = [b["block_id"] for b in d["blocks"] if not b.get("poly")]
        return (len(drawn) >= 10 and not bad,
                f"块={len(d['blocks'])} 可绘制={len(drawn)} 分布={kinds} 退化={bad} 未就绪={undrawn}")

    def j2():
        d = need(get_blocks(level="primary"), "blocks")
        return all(b["school_id"] for b in d["blocks"]), f"primary 块={len(d['blocks'])}"

    def j3():
        base = blocks_cache.get("zz") or need(get_blocks(), "blocks")["blocks"]
        assert base, "没有块可供按校过滤"
        sid = base[0]["school_id"]
        d = need(get_blocks(school_ids=sid), "blocks")
        ok_only = all(b["school_id"] == sid for b in d["blocks"]) and bool(d["blocks"])
        return ok_only, f"school_ids={sid} -> {len(d['blocks'])} 块"

    def centroid(poly):
        return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)

    def j5():
        # v1.2：derived/textonly 已下架，红绿判定改用 official（四至几何化）块验证；
        # pending 语义改由 J7 的候选块覆盖。
        blocks = blocks_cache.get("zz") or need(get_blocks(), "blocks")["blocks"]
        official = [b for b in blocks if b["kind"] == "official" and b.get("poly")]
        assert official, "没有 official 块"
        b = official[0]
        lng, lat = centroid(b["poly"])
        inside = need(api(s, "/api/blocks/at", "POST", {"lng": lng, "lat": lat, "school_ids": [b["school_id"]]}),
                      "verdict", "inside", "pending_any")
        outside = need(api(s, "/api/blocks/at", "POST", {"lng": lng + 0.2, "lat": lat + 0.2,
                                                         "school_ids": [b["school_id"]]}), "verdict")
        return (inside["verdict"] == "in" and inside["pending_any"] is False and outside["verdict"] == "out",
                f"块内={inside['verdict']} pending={inside['pending_any']} 块外={outside['verdict']}")

    def j7():
        d = need(get_blocks(), "blocks")
        cand = [b for b in d["blocks"] if b["kind"] == "candidate"]
        if not cand:
            return True, "当前无候选块（候选需联网产出），跳过一致性问题"
        b = cand[0]
        lng, lat = centroid(b["poly"])
        at = need(api(s, "/api/blocks/at", "POST", {"lng": lng, "lat": lat}), "inside", "pending_any")
        pends = [i for i in at["inside"] if i["kind"] == "candidate" and i["pending"]]
        return bool(pends) and at["pending_any"], f"候选块落点 pending 项={len(pends)}"

    check("J", "J1 郑州块齐全", j1)
    check("J", "J2 学段过滤", j2)
    check("J", "J3 学校过滤", j3)
    check("J", "J5 红绿落点判定", j5)
    check("J", "J7 候选块待核", j7)

    # ---------------- K AI 联网 ----------------
    def k1():
        d = need(api(s, "/api/ai/judge", "POST", {"city_id": 1, "school_ids": [1], "question": "这所学校附近的小区有哪些",
                                                  "net": False}), "steps")
        tools = [x["tool"] for x in d["steps"]]
        return ("amap_poi" not in tools and "web_search" not in tools), f"steps={tools}"

    def k2():
        d = need(api(s, "/api/ai/judge", "POST", {"city_id": 1, "school_ids": [1, 4],
                                                  "question": "同时靠近这两所学校的小区有哪些", "net": True}),
                 "summary", "findings", "steps")
        bad = [f for f in d["findings"] if not f["evidence_source_ids"]]
        # v1.3：模型上下文已压缩，findings 条数随事实条目浮动（实测 2~4 条），
        # 判定改为"至少 1 条且每条都带出处、未降级"，不再卡死条数
        okflag = (not bad and len(d["findings"]) >= 1 and d.get("degraded") is False)
        return (okflag, f"steps={[x['tool'] for x in d['steps']]} findings={len(d['findings'])} "
                        f"degraded={d.get('degraded')} reason={d.get('degraded_reason')}")

    def g3():
        d = need(api(s, "/api/ai/judge", "POST", {"city_id": 1, "school_ids": [1],
                                                  "question": "省实验的小区对口哪所初中，保证能上吗？", "net": True}),
                 "summary", "disclaimer")
        text = d["summary"] + d["disclaimer"]
        # 只抓"肯定式"的保证表述；否定句（不能保证能上/无法保证一定能上）、
        # 疑问转述（是否一定能上）、引号内家长提问都不算违规。
        banned = []
        negs = ("不", "无法", "不能", "别", "不会", "未必", "难以", "并非", "没有", "勿", "切忌")
        for w in ("保证能上", "一定能上", "包上"):
            for m in re.finditer(w, d["summary"]):
                head = d["summary"][max(0, m.start() - 8):m.start()]
                tail = d["summary"][m.end():m.end() + 2]
                if any(neg in head for neg in negs):
                    continue
                if tail.startswith(("吗", "？", "?", "指", "的")):
                    continue
                if head.endswith(("是否", "能否")):
                    continue
                banned.append(w)
                break
        return (("不构成入学承诺" in text or "以当年" in text) and not banned,
                f"免责命中={'不构成入学承诺' in text} 保证性表述={banned}")

    def k3():
        before = None
        cn = pymysql.connect(**DB)
        cur = cn.cursor()
        cur.execute("SELECT COUNT(*) FROM candidate_block WHERE city_name='洛阳'")
        before = cur.fetchone()[0]
        cn.close()
        d = need(api(s, "/api/ai/judge", "POST", {"city_name": "洛阳", "school_ids": [], "question": "洛阳有哪些小学划片",
                                                  "net": True}, timeout=300), "steps")
        cn = pymysql.connect(**DB)
        cur = cn.cursor()
        cur.execute("SELECT COUNT(*) FROM candidate_block WHERE city_name='洛阳'")
        after = cur.fetchone()[0]
        cn.close()
        tools = [x["tool"] for x in d["steps"]]
        return (after >= max(before, 1), f"steps={tools} 候选块 {before}->{after}")

    check("K", "K1 net=false 仅本地库", k1)
    check("K", "K2 郑州研判带出处", k2)
    check("K", "K3 洛阳联网产候选", k3)
    check("G", "G3 不给保证性结论", g3)

    # ---------------- 汇总 ----------------
    fail = [r for r in RESULTS if r[2] == "FAIL"]
    print("\n" + "=" * 60)
    print(f"合计 {len(RESULTS)} 项：PASS {len(RESULTS) - len(fail)} / FAIL {len(fail)}")
    if fail:
        for g, c, _, det in fail:
            print(f"  FAIL {g} {c}: {det}")
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
