# -*- coding: utf-8 -*-
"""S4 · AI 研判：检索先行 → 生成 → 出处回溯

铁律：模型只允许使用传入的事实；每条 finding 必须带 evidence_source_ids；
模型不可用时降级为规则模板，不报错、不空白（见 memory/00_需求基线.md F7）。

v1.1（ADR-012）：联网链路 = 高德 POI → 网页检索公示 → 抽取四至 → 生成候选块；
候选块一律 pending，confidence 最高 medium，抓不到出处不入库。任一步失败降级为本地库，不抛 500（K4）。
"""
from __future__ import annotations

import json
import math
import re
import time
from typing import Any

import requests

from .. import config, db
from ..services import amap
from ..services.geo import haversine_m

SYS_PROMPT = """你是义务教育入学信息的检索研判助手。规则（违反即作废）：
1. 只能使用【事实包】中的内容，禁止引入事实包以外的校名、年份、划片、房价。
2. 每个结论必须给出 evidence 编号，没有编号的结论不许写。
3. 禁止承诺入学、禁止说"一定能上/对口"。必须提示以当年学校公告为准。
4. 不提供房源、价格、中介信息。
5. 用简体中文，结论先给答案再给理由，总长不超过 300 字。
输出严格 JSON：
{"summary":"...","findings":[{"claim":"...","evidence_source_ids":[1,2],"confidence":"high|medium|low"}]}"""


# ---------------------------------------------------------------- 本地事实包

def _facts(city_id: int, school_ids: list[int], radius_m: int = 3000) -> dict:
    if not city_id:
        return {"facts": [], "near": [], "schools": []}

    schools = db.query(
        """SELECT id,name,level,district,lng,lat,geocode_status,remark
           FROM school WHERE city_id=:c AND id IN ({ph})""".format(
            ph=",".join(f":s{n}" for n in range(len(school_ids)))),
        {"c": city_id, **{f"s{n}": v for n, v in enumerate(school_ids)}}) if school_ids else []

    facts: list[dict] = []
    eid = 1

    for s in schools:
        src = db.one(
            """SELECT src.id,src.title,src.url,src.publisher,src.publish_year
               FROM source src JOIN school s ON s.source_id=src.id WHERE s.id=:i""", {"i": s["id"]})
        facts.append({"id": eid, "kind": "school", "text": f"{s['name']}（{s['level']}，{s['district'] or ''}）",
                      "source_id": src["id"] if src else None, "year": src["publish_year"] if src else None})
        eid += 1
        for c in db.query(
                """SELECT c.year,c.rule_type,c.rule_text,c.units_json,c.confidence,
                          src.id AS source_id,src.title,src.url
                   FROM catchment c JOIN source src ON src.id=c.source_id
                   WHERE c.school_id=:i ORDER BY c.year DESC LIMIT 2""", {"i": s["id"]}):
            facts.append({"id": eid, "kind": "catchment",
                          "text": f"{s['name']} {c['year']} 划片：{c['rule_text'] or '以示意图为准'}"
                                  f"（{c['confidence']}）",
                          "source_id": c["source_id"], "year": c["year"]})
            eid += 1

    # 附近住宅 + 距离（本地库，不消耗高德配额）
    located = [s for s in schools if s["lng"] is not None]
    near = []
    if located:
        for r in db.query("SELECT id,name,district,lng,lat FROM residence WHERE city_id=:c AND lng IS NOT NULL",
                          {"c": city_id}):
            ds = [haversine_m(r["lng"], r["lat"], s["lng"], s["lat"]) for s in located]
            if ds and min(ds) <= radius_m:
                near.append((r, ds))
    near.sort(key=lambda x: min(x[1]))
    for r, ds in near[:8]:
        desc = "、".join(f"{s['name']} {d}米" for s, d in zip(located, ds))
        facts.append({"id": eid, "kind": "residence", "text": f"{r['name']}：距 {desc}",
                      "source_id": None, "year": None})
        eid += 1

    for c in db.query(
            """SELECT c.clue_type,c.year,c.evidence,c.exception_desc,c.confidence,
                      src.id AS source_id,r.name
               FROM link_clue c JOIN residence r ON r.id=c.residence_id
               JOIN source src ON src.id=c.source_id
               WHERE r.city_id=:c ORDER BY c.year DESC LIMIT 8""", {"c": city_id}):
        facts.append({"id": eid, "kind": "clue",
                      "text": f"{c['name']} 线索（{c['clue_type']}，{c['year']}）：{c['evidence']}"
                              + (f"；例外：{c['exception_desc']}" if c["exception_desc"] else ""),
                      "source_id": c["source_id"], "year": c["year"]})
        eid += 1

    policies = db.query(
        """SELECT p.title,p.content,p.year,src.id AS source_id
           FROM policy_note p JOIN source src ON src.id=p.source_id
           WHERE p.city_id=:c ORDER BY p.year DESC LIMIT 4""", {"c": city_id})
    for p in policies:
        facts.append({"id": eid, "kind": "policy", "text": f"{p['title']}：{p['content']}",
                      "source_id": p["source_id"], "year": p["year"]})
        eid += 1

    return {"facts": facts, "near": near, "schools": schools}


def _compact_facts(facts: dict, max_items: int = 14, text_limit: int = 100) -> list[dict]:
    """压缩发给模型的事实条目：只保留必要事实，不喂全量楼院原文。

    - 学校条目全保留；划片条目按所选学校保留；住宅取最近 5 条；线索/政策各取 2 条；
    - 每条文本截断到 text_limit 字；保留 id/kind/source_id/year 供出处回溯。
    """
    by_kind: dict[str, list[dict]] = {"school": [], "catchment": [], "residence": [],
                                      "clue": [], "policy": []}
    for f in facts["facts"]:
        by_kind.setdefault(f["kind"], []).append(f)

    picks: list[dict] = []
    picks += by_kind["school"]
    picks += by_kind["catchment"]
    picks += by_kind["residence"][:5]
    picks += by_kind["clue"][:2]
    picks += by_kind["policy"][:2]

    compact: list[dict] = []
    for f in picks[:max_items]:
        text = (f.get("text") or "").strip()
        if len(text) > text_limit:
            text = text[:text_limit] + "…"
        compact.append({"id": f["id"], "kind": f["kind"], "text": text,
                        "source_id": f.get("source_id"), "year": f.get("year")})
    return compact


# ---------------------------------------------------------------- 降级与模型

def _rule_answer(facts: dict, question: str) -> dict:
    """无模型时的降级：模板化结论，同样带出处。"""
    findings = []
    near = facts["near"][:3]
    for r, ds in near:
        school_pairs = [f for f in facts["facts"] if f["kind"] == "school"]
        src_ids = [f["source_id"] for f in school_pairs if f["source_id"]][:3]
        findings.append({
            "claim": f"{r['name']}到已选学校最近距离约 {min(ds)} 米",
            "evidence_source_ids": src_ids or [],
            "confidence": "high" if src_ids else "low",
        })
    clue_facts = [f for f in facts["facts"] if f["kind"] == "clue"]
    for f in clue_facts[:3]:
        findings.append({"claim": f["text"], "evidence_source_ids": [f["source_id"]] if f["source_id"] else [],
                         "confidence": "medium"})
    findings = [f for f in findings if f["evidence_source_ids"]]

    summary = (
        f"在已选学校 3 公里范围内，共找到 {len(facts['near'])} 个住宅点位，"
        f"其中最近的是「{near[0][0]['name']}」（约 {min(near[0][1])} 米）。"
        if near else "在已选学校 3 公里范围内暂无可定位的住宅点位。"
    )
    return {"summary": summary, "findings": findings, "degraded": True}


class LlmTimeout(RuntimeError):
    """模型调用超时（ReadTimeout/Timeout）。"""


class LlmReject(RuntimeError):
    """模型不可用或返回不合规（401/429、空 findings、证据全错、JSON 解析失败等）。"""


def _llm_answer(facts: dict, question: str, timeout_sec: int = 60,
                retry: bool = False) -> dict:
    compact = _compact_facts(facts)
    payload = {
        "model": config.LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYS_PROMPT},
            {"role": "user", "content":
                "【事实包】\n" + "\n".join(f"[{f['id']}] {f['text']}" for f in compact) +
                f"\n\n【问题】{question or '在已选学校附近，哪些小区同时满足距离与学区线索？为什么？'}"
                + ("\n\n【格式硬要求】findings 里每条的 evidence_source_ids 只能填事实包方括号里的数字编号，"
                   "不要写别的；没有编号支撑的结论不要输出。" if retry else "")},
        ],
        "temperature": 0.0 if retry else 0.2,
        "response_format": {"type": "json_object"},
    }
    content = ""
    last_exc: Exception | None = None
    # 本机到模型服务的连接偶发 ConnectionError/SSLError（抓包看是 DNS 抖动），
    # 这类错误重试一次基本就好；真正的超时不重试（否则会叠加等待时间）。
    for attempt in range(2):
        try:
            r = requests.post(
                f"{config.LLM_BASE_URL.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {config.LLM_API_KEY}",
                         "Content-Type": "application/json"},
                json=payload, timeout=timeout_sec)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
            last_exc = None
            break
        except requests.exceptions.Timeout as exc:
            raise LlmTimeout(str(exc)) from exc
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(1.0)
                continue
    if last_exc is not None:
        status = getattr(getattr(last_exc, "response", None), "status_code", None)
        if status:
            detail = f"HTTP {status}"
        else:
            # 连不上模型服务（DNS/代理/防火墙）：给可读的降级理由，不假装是"模型不合规"
            detail = f"网络不可达（{type(last_exc).__name__}）"
        raise LlmReject(detail) from last_exc

    raw = (content or "").strip()
    if raw.startswith("```"):                      # 去掉 markdown 代码围栏
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0) if m else raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise LlmReject("模型返回 JSON 解析失败") from exc

    # 模型有时把事实编号写成字符串（"4"）、有时直接写来源 id，这里统一按字符串比对，
    # 两种写法都映射回 source_id，避免"证据全部无效→整单降级"的误杀。
    by_key: dict[str, int] = {}
    for f in compact:
        by_key[str(f["id"])] = f.get("source_id")
        if f.get("source_id"):
            by_key.setdefault(str(f["source_id"]), f["source_id"])
    findings = []
    for f in data.get("findings", []):
        if not isinstance(f, dict):
            continue
        ids = f.get("evidence_source_ids") or []
        if not isinstance(ids, list):
            ids = [ids]
        src_ids = sorted({by_key[str(i).strip()] for i in ids
                          if str(i).strip() in by_key and by_key[str(i).strip()]})
        if not src_ids:
            continue                      # 无出处的结论直接丢弃
        conf = f.get("confidence") if f.get("confidence") in ("high", "medium", "low") else "low"
        claim = (f.get("claim") or "").strip()
        if claim:
            findings.append({"claim": claim, "evidence_source_ids": src_ids, "confidence": conf})

    # 空 findings 或证据全部无效 → 视为失败，上层降级
    if not findings:
        if not retry:
            return _llm_answer(facts, question, timeout_sec=timeout_sec, retry=True)
        raise LlmReject("模型返回空 findings 或证据全部无效")

    return {"summary": data.get("summary", ""), "findings": findings, "degraded": False}


# ---------------------------------------------------------------- 联网链路（v1.1）

def _bing_search(query: str) -> list[dict]:
    """抓 Bing 搜索结果页；解析失败/无结果返回空列表（不抛异常）。"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    r = requests.get("https://www.bing.com/search",
                     params={"q": query, "setlang": "zh-CN", "count": 10},
                     headers=headers, timeout=10)
    r.raise_for_status()
    html = r.text
    results: list[dict] = []
    for blk in re.findall(r'<li class="b_algo".*?</li>', html, re.S)[:10]:
        m = re.search(r'<h2>.*?<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not m:
            continue
        href, title = m[1], re.sub(r"<.*?>", "", m[2]).strip()
        sm = re.search(r"<p[^>]*>(.*?)</p>", blk, re.S)
        snippet = re.sub(r"<.*?>", "", sm[1]).strip() if sm else ""
        results.append({"url": href, "title": title, "snippet": snippet})
    return results


def _extract_four_to(text: str) -> list[str]:
    """正则抽取"XX路以东/以西/以南/以北"四至方位短语，去重保序。"""
    pats = re.findall(r"[一-龥]{2,12}?(?:以东|以西|以南|以北)", text)
    seen: set[str] = set()
    out: list[str] = []
    for p in pats:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _hexagon(lng: float, lat: float, side_m: float = 350) -> list[list[float]]:
    """以 POI 点为心的近似六边形（经纬度平面近似）。"""
    dlat = side_m / 111320.0
    dlng = side_m / (111320.0 * math.cos(math.radians(lat)))
    pts: list[list[float]] = []
    for k in range(6):
        ang = math.pi / 3 * k
        pts.append([round(lng + dlng * math.cos(ang), 6),
                    round(lat + dlat * math.sin(ang), 6)])
    return pts


def _run_external_chain(city_name: str | None, steps: list[dict], has_local: bool = False) -> None:
    """高德 POI → 网页检索 → 抽取四至 → 生成候选块；任一步失败降级继续（K4）。

    has_local=True（本地库已有完整数据的城市）时只跑检索轨迹，不写候选块。
    """
    pois: list[dict] = []
    amap_count = 0
    if city_name:
        try:
            pois = amap.search_first("小学", city_name, types="141203")[:5]
            amap_count = len(pois)
        except Exception:
            pois = []
    steps.append({"tool": "amap_poi", "label": "高德POI检索",
                  "result_count": amap_count, "source_ids": []})

    web_results: list[dict] = []
    if city_name:
        try:
            web_results = _bing_search(f"{city_name} 小学 招生 划片 公示")
        except Exception:
            web_results = []
    steps.append({"tool": "web_search", "label": "网页检索公示",
                  "result_count": len(web_results), "source_ids": []})

    four_to = _extract_four_to(" ".join(r["title"] + " " + r["snippet"] for r in web_results))
    steps.append({"tool": "extract", "label": "抽取四至文字",
                  "result_count": len(four_to), "source_ids": []})

    made = 0
    evidence = web_results[0] if web_results else None
    if city_name and evidence and not has_local:  # 抓不到出处不入库（evidence_url NOT NULL）
        for poi in pois:
            exists = db.one(
                "SELECT id FROM candidate_block WHERE city_name=:c AND school_name=:s",
                {"c": city_name, "s": poi["name"]})
            if exists:
                continue
            poly = _hexagon(poi["lng"], poi["lat"])
            confidence = "medium" if len(four_to) >= 2 else "low"
            db.execute(
                """INSERT INTO candidate_block
                   (city_name,school_name,evidence_url,source_title,poly_json,confidence,status)
                   VALUES (:c,:s,:u,:t,:p,:conf,'pending')""",
                {"c": city_name, "s": poi["name"], "u": evidence["url"],
                 "t": (evidence["title"] or "")[:250], "p": json.dumps(poly, ensure_ascii=False),
                 "conf": confidence})
            made += 1
    steps.append({"tool": "block_gen", "label": "生成候选块",
                  "result_count": made, "source_ids": []})

    steps.append({"tool": "geom_test", "label": "几何判定",
                  "result_count": 0, "source_ids": []})


# ---------------------------------------------------------------- 入口

def judge(city_id: int | None, school_ids: list[int], question: str = "",
          residence_id: int | None = None, city_name: str | None = None,
          net: bool = True, timeout_sec: int | None = None) -> dict:
    # 模型调用超时上限 60s；前端可通过 timeout_sec 传入（如 60），越界自动夹紧
    timeout = min(max(int(timeout_sec or 60), 1), 60)
    # 容错：调用方只给 school_ids、没给 city_id/city_name 时，从校表回填城市，
    # 否则 _facts 取不到事实包 → 模型输出无编号证据 → 必然降级为"返回不合规"。
    if not city_id and school_ids:
        row = db.one("SELECT city_id FROM school WHERE id=:i", {"i": int(school_ids[0])})
        if row and row["city_id"]:
            city_id = int(row["city_id"])
    # 未传 city_name 时按 city_id 回填，供联网链路定位城市
    has_local = False
    if not city_name and city_id:
        row = db.one("SELECT name, full_mode FROM city WHERE id=:i", {"i": city_id})
        if row:
            city_name = row["name"]
            has_local = bool(row["full_mode"] == 1)
    elif city_id:
        row = db.one("SELECT full_mode FROM city WHERE id=:i", {"i": city_id})
        has_local = bool(row and row["full_mode"] == 1)

    facts = _facts(city_id, school_ids) if city_id else {"facts": [], "near": [], "schools": []}
    local_source_ids = sorted({f["source_id"] for f in facts["facts"] if f["source_id"]})
    steps: list[dict] = [
        {"tool": "local_db", "label": "本地库检索",
         "result_count": len(facts["facts"]), "source_ids": local_source_ids},
    ]

    if net:
        try:
            _run_external_chain(city_name, steps, has_local)
        except Exception:
            # 联网链路整体异常：降级为本地库轨迹，不抛 500
            steps.append({"tool": "geom_test", "label": "几何判定",
                          "result_count": len(facts["near"]), "source_ids": []})
    else:
        steps.append({"tool": "geom_test", "label": "几何判定",
                      "result_count": len(facts["near"]), "source_ids": []})

    if not net:
        # 仅本地库模式：不联网、不调模型，直接规则模板（K1）
        result = _rule_answer(facts, question)
        note = "仅本地库模式：未联网检索，结论来自本地库规则研判"
        degraded = False
        degraded_reason = ""
    elif not (config.LLM_BASE_URL and config.LLM_API_KEY and config.LLM_MODEL):
        result = _rule_answer(facts, question)
        note = "未配置模型 Key，已降级为规则结论"
        degraded = True
        degraded_reason = "LLM 未配置"
    else:
        try:
            result = _llm_answer(facts, question, timeout_sec=timeout)
            note = None
            degraded = result["degraded"]
            degraded_reason = "" if not degraded else "LLM 返回不合规"
        except LlmTimeout:
            result = _rule_answer(facts, question)
            note = f"模型超时（{timeout}s），已降级为规则结论"
            degraded = True
            degraded_reason = "LLM 超时"
        except LlmReject as exc:
            result = _rule_answer(facts, question)
            note = f"模型请求失败（{exc}），已降级为规则结论"
            degraded = True
            degraded_reason = "LLM 网络不可达" if "网络不可达" in str(exc) else "LLM 返回不合规"
        except Exception as exc:
            result = _rule_answer(facts, question)
            note = f"模型请求失败（{type(exc).__name__}），已降级为规则结论"
            degraded = True
            degraded_reason = "LLM 返回不合规"

    return {
        "summary": result["summary"],
        "findings": result["findings"],
        "retrieval": [
            {"kind": "local_db", "count": len(facts["near"])},
            {"kind": "facts", "count": len(facts["facts"])},
        ],
        "steps": steps,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "note": note,
        "notice": note,   # 与 note 同义，供前端按 notice 字段读取
        "disclaimer": "以上为基于公开历史资料的检索研判，不构成入学承诺；请以当年学校公告为准。",
    }
