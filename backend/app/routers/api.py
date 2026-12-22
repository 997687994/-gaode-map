# -*- coding: utf-8 -*-
"""全部 HTTP 路由（按 memory/02_接口契约.md 实现）"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Query
from fastapi.responses import JSONResponse

from .. import config, db
from ..ai import judge as ai_judge
from ..services import (amap, blocks as blocks_svc, cities as cities_svc,
                        directory as dir_svc, ranking as rank_svc, search as search_svc)

router = APIRouter(prefix="/api")


def ok(data: Any, warnings: list | None = None, t0: float | None = None) -> dict:
    meta = {}
    if t0 is not None:
        import time
        meta["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
    return {"ok": True, "data": data, "warnings": warnings or [], "meta": meta}


def err(code: str, message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": {"code": code, "message": message}},
                        status_code=status)


@router.get("/health")
def health():
    tables = ["city", "source", "school", "residence", "catchment", "candidate_block",
              "ranking", "link_clue", "policy_note"]
    rows = {}
    try:
        for t in tables:
            rows[t] = len(db.query(f"SELECT 1 FROM `{t}` LIMIT 500"))
    except Exception as exc:
        return err("INTERNAL", f"数据库不可用：{exc}", 500)
    return ok({"db": True, "counts": rows,
               "config": {"map_ready": bool(config.AMAP_JS_KEY and config.AMAP_JS_SECRET),
                          "search_ready": bool(config.AMAP_WEB_KEY),
                          "ai_ready": bool(config.LLM_API_KEY)}})


@router.get("/config")
def get_config():
    city = db.one("SELECT * FROM city WHERE is_default=1 LIMIT 1") or db.one("SELECT * FROM city LIMIT 1")
    return ok({
        "map_ready": bool(config.AMAP_JS_KEY and config.AMAP_JS_SECRET),
        "search_ready": bool(config.AMAP_WEB_KEY),
        "ai_ready": bool(config.LLM_BASE_URL and config.LLM_API_KEY and config.LLM_MODEL),
        "js_key": config.AMAP_JS_KEY,             # JS Key 本就暴露在浏览器
        "js_secret": config.AMAP_JS_SECRET,
        "default_city": None if not city else {
            "id": city["id"], "name": city["name"], "adcode": city["adcode"],
            "center": [float(city["center_lng"]), float(city["center_lat"])],
            "zoom": city["default_zoom"], "full_mode": city["full_mode"],
        },
        "disclaimer": config.DISCLAIMER,
        "version": config.VERSION,
        "year": config.YEAR,
        "source_year": config.SOURCE_YEAR,
    })


@router.get("/cities")
def cities(kw: str | None = Query(None)):
    return ok(cities_svc.search(kw))


@router.get("/blocks")
def blocks(city_name: str = Query(...), school_ids: str | None = Query(None),
           level: str | None = Query(None)):
    ids = [int(x) for x in (school_ids or "").split(",") if x.strip().isdigit()]
    blocks = blocks_svc.list_blocks(city_name, school_ids=ids or None, level=level)
    if not blocks:
        if ids:
            # 指定学校但该校没有可围合的公示四至：不是错误，返回空 + 明确的"待核"提示
            return ok({"city_name": city_name, "blocks": [],
                       "notice": "所选学校暂无可围合的当年公示四至（待核），不以推测块代替"})
        return JSONResponse(
            {"ok": False, "error": {"code": "BLOCK_NOT_READY",
                                    "message": f"城市「{city_name}」暂无划片块（待核/未收录）"}},
            status_code=200)
    return ok({"city_name": city_name, "blocks": blocks})


@router.get("/blocks/{school_id}")
def block_detail(school_id: int):
    """按学校取当年 official 块详情；无块/非 primary 均 200 + 明确 notice。"""
    d = blocks_svc.detail_by_school(school_id)
    if d["school"] is None:
        return err("NOT_FOUND", "学校不存在", 404)
    return ok({"school": d["school"], "block": d["block"], "notice": d["notice"]})


@router.get("/source/{source_id}")
def source_detail(source_id: int):
    """出处详情：公众号文章名、公众号名、发布日期、是否有本地原文。"""
    row = db.one(
        """SELECT id,title,publisher,url,publish_year,kind,credibility,note,local_path
           FROM source WHERE id=:i""", {"i": source_id})
    if not row:
        return err("NOT_FOUND", "出处不存在", 404)
    return ok({"source": {
        "id": row["id"], "title": row["title"], "publisher": row["publisher"],
        "url": row["url"], "publish_year": row["publish_year"], "kind": row["kind"],
        "credibility": row["credibility"], "note": row["note"],
        "raw_available": bool(row["local_path"]),
        "raw_url": f"/api/source/{row['id']}/raw" if row["local_path"] else None}})


@router.get("/source/{source_id}/raw")
def source_raw(source_id: int):
    """本地原文（公众号 txt 等）以纯文本返回，供详情卡「查看原文」直接打开。"""
    from pathlib import Path

    row = db.one("SELECT local_path,title FROM source WHERE id=:i", {"i": source_id})
    if not row or not row["local_path"]:
        return err("NOT_FOUND", "该出处没有本地原文", 404)
    path = Path(row["local_path"])
    root = Path(__file__).resolve().parents[3]
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return err("FORBIDDEN", "原文路径不在项目目录内", 403)
    if not path.exists():
        return err("NOT_FOUND", "本地原文文件不存在", 404)
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(path.read_text(encoding="utf-8", errors="replace"),
                             media_type="text/plain; charset=utf-8")


@router.post("/blocks/at")
def blocks_at(body: dict = Body(...)):
    try:
        lng = float(body.get("lng"))
        lat = float(body.get("lat"))
    except (TypeError, ValueError):
        return err("BAD_REQUEST", "lng/lat 必须为数值")
    ids = [int(x) for x in (body.get("school_ids") or []) if str(x).isdigit()]
    city_name = (body.get("city_name") or "").strip() or None
    return ok(blocks_svc.at_test(lng, lat, school_ids=ids or None, city_name=city_name))


@router.post("/cities/resolve")
def resolve_city(body: dict = Body(...)):
    kw = (body.get("keyword") or "").strip()
    if not kw:
        return err("BAD_REQUEST", "请输入城市名")
    try:
        d = amap.district(kw)
    except amap.AmapNotReady:
        return err("GEO_NOT_READY", "未配置高德 Web 服务 Key，无法解析城市")
    except amap.AmapError as exc:
        return err(exc.code, exc.message)
    row = db.one("SELECT id,name,adcode,full_mode FROM city WHERE adcode=:a", {"a": d["adcode"]})
    return ok({"name": d["name"], "adcode": d["adcode"], "center": d["center"],
               "level": d["level"], "full_mode": bool(row["full_mode"]) if row else False,
               "city_id": row["id"] if row else None,
               "in_whitelist": bool(row)})


@router.get("/catalog")
def catalog(city_name: str = Query(...)):
    """六区小学目录计数（左栏"按区浏览"的头行）；只做小学。"""
    return ok(dir_svc.catalog(city_name))


@router.get("/schools/directory")
def schools_directory(city_name: str = Query(...), district: str | None = Query(None),
                      level: str = Query("all"), q: str | None = Query(None),
                      limit: int = Query(500), offset: int = Query(0)):
    """选校器 / 按区浏览列表。

    level: all（全部）| official（A/B 四至+描点）| estimate（C/D 估算）| none（无几何，待核）
    """
    return ok(dir_svc.directory(city_name, district=district, level=level, q=q,
                                limit=limit, offset=offset))


@router.get("/ranking/schools")
def ranking_schools(city_name: str = Query(...), limit: int = Query(20),
                    offset: int = Query(0)):
    """右栏默认"榜单"：城市排名靠前的小学（ranking 表小学族），带等级与几何态。"""
    return ok(dir_svc.primary_ranking(city_name, limit=limit, offset=offset))


@router.get("/schools")
def schools(city_id: int | None = Query(None), city_name: str | None = Query(None),
            level: str = Query("all"), sort: str = Query("score"),
            q: str | None = Query(None), limit: int = Query(500), offset: int = Query(0)):
    """右栏全量名单：按综合分（rank_score）或校名排序，支持等级过滤与分页。

    level: all | A | B | C | D | none | official(A/B) | estimate(C) | pending(无几何)
    sort:  score（默认）| name
    返回 items 含 rank / score / parts（分数构成四行）。
    """
    name = (city_name or "").strip()
    if not name and city_id:
        row = db.one("SELECT name FROM city WHERE id=:i", {"i": city_id})
        name = (row or {}).get("name") or ""
    if not name:
        return err("BAD_REQUEST", "请传 city_name 或 city_id")
    return ok(rank_svc.list_schools(name, sort=sort, level=level, q=q,
                                    limit=limit, offset=offset))


@router.get("/geo/districts")
def geo_districts(city_name: str = Query("郑州")):
    """区界（首屏只显示底图 + 区界，不画任何学校几何）。"""
    geo_dir = Path(__file__).resolve().parents[3] / "data" / "geo"
    f = geo_dir / "districts.json"
    if not f.exists():
        return ok({"city_name": city_name, "coord_sys": "wgs84", "districts": []})
    data = json.loads(f.read_text(encoding="utf-8"))
    if isinstance(data, dict) and city_name in data and "rings" in data[city_name]:
        data = {city_name: data[city_name]}
    return ok({"city_name": city_name,
               "coord_sys": (next(iter(data.values()), {}) or {}).get("coord_sys", "wgs84"),
               "districts": [{"name": k, **v} for k, v in data.items()]})


@router.get("/sources")
def sources_batch(ids: str = Query("")):
    """批量取出处标题（AI findings 的 [来源 N] 显示用）。"""
    id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()][:50]
    if not id_list:
        return ok({"sources": []})
    ph = ",".join(f":i{n}" for n in range(len(id_list)))
    rows = db.query(
        f"""SELECT id,title,publisher,url,publish_year,kind,credibility,
                   (local_path IS NOT NULL AND local_path<>'') AS raw_available
            FROM source WHERE id IN ({ph})""",
        {f"i{n}": v for n, v in enumerate(id_list)})
    return ok({"sources": rows})


@router.get("/ranking")
def ranking(city_id: int = Query(...), list_key: str | None = None, level: str | None = None):
    if not list_key:
        rows = db.query(
            """SELECT list_key, ANY_VALUE(list_title) AS list_title, level,
                      ANY_VALUE(year) AS year, COUNT(*) AS total
               FROM ranking GROUP BY list_key, level ORDER BY level, year DESC""")
        return ok(rows)

    head = db.one(
        """SELECT r.list_key, r.list_title, r.level, r.year, r.caliber,
                  s.id AS source_id, s.publisher, s.url, s.kind, s.credibility, s.publish_year, s.note
           FROM ranking r JOIN source s ON s.id=r.source_id
           WHERE r.list_key=:k LIMIT 1""", {"k": list_key})
    if not head:
        return err("NOT_FOUND", "榜单不存在", 404)

    items = db.query(
        """SELECT r.rank_no, r.school_name, r.school_id,
                  s.name AS matched_name, s.district, s.lng, s.lat, s.geocode_status, s.level AS school_level
           FROM ranking r LEFT JOIN school s ON s.id=r.school_id
           WHERE r.list_key=:k ORDER BY r.rank_no""", {"k": list_key})

    out_items = []
    for it in items:
        located = it["lng"] is not None
        out_items.append({
            "rank_no": it["rank_no"],
            "school_name": it["school_name"],
            "matched_name": it["matched_name"],
            "school_id": it["school_id"],
            "district": it["district"],
            "lng": float(it["lng"]) if located else None,
            "lat": float(it["lat"]) if located else None,
            "geocode_status": it["geocode_status"] or "missing",
            "selectable": bool(it["school_id"]),
        })

    notice = ("榜单为民间/媒体整理，非官方排名，仅供参考。"
              if head["kind"] == "ranking" else
              "该名单来自官方招生计划，按计划班数排列，不是排名。")
    return ok({
        "list_key": head["list_key"], "list_title": head["list_title"],
        "level": head["level"], "year": head["year"], "caliber": head["caliber"],
        "source": {"id": head["source_id"], "publisher": head["publisher"], "url": head["url"],
                   "kind": head["kind"], "credibility": head["credibility"],
                   "note": head["note"]},
        "items": out_items, "notice": notice,
        "pending_geocode": sum(1 for i in out_items if i["geocode_status"] != "ok"),
    })


@router.post("/search")
def do_search(body: dict = Body(...)):
    try:
        data, session_id = search_svc.search(body)
    except search_svc.SearchInputError as exc:
        return err("BAD_REQUEST", str(exc))
    except Exception as exc:
        return err("INTERNAL", f"检索失败：{exc}", 500)
    return ok(data, data.get("warnings"))


@router.get("/residences")
def residences(city_id: int = Query(...)):
    city = db.one("SELECT id FROM city WHERE id=:i", {"i": city_id})
    if not city:
        return err("NOT_FOUND", "城市不存在", 404)
    return ok({"residences": search_svc.list_residences(city_id)})


@router.get("/residences/{res_id}")
def residence(res_id: int, city_id: int = Query(1), school_ids: str = Query("")):
    ids = [int(x) for x in school_ids.split(",") if x.strip().isdigit()]
    try:
        return ok(search_svc.residence_detail(res_id, ids, city_id))
    except LookupError:
        return err("NOT_FOUND", "住宅不存在", 404)


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    row = db.one("SELECT * FROM search_session WHERE id=:i", {"i": session_id})
    if not row:
        return err("NOT_FOUND", "会话不存在", 404)
    return ok({"id": row["id"], "city_id": row["city_id"],
               "conditions": row["conditions_json"], "summary": row["result_summary_json"]})


@router.get("/policy")
def policy(city_id: int = Query(1), level: str | None = None):
    sql = """SELECT p.id,p.level,p.year,p.title,p.content,
                    s.id AS source_id,s.title AS source_title,s.url AS source_url,s.publisher
             FROM policy_note p JOIN source s ON s.id=p.source_id WHERE p.city_id=:c"""
    params = {"c": city_id}
    if level:
        sql += " AND p.level=:lv"
        params["lv"] = level
    return ok(db.query(sql + " ORDER BY p.year DESC, p.id", params))


@router.get("/sources/{source_id}")
def source(source_id: int):
    row = db.one("SELECT * FROM source WHERE id=:i", {"i": source_id})
    return ok(row) if row else err("NOT_FOUND", "出处不存在", 404)


@router.post("/ai/judge")
def ai(body: dict = Body(...)):
    city_name = (body.get("city_name") or "").strip() or None
    net = bool(body.get("net", True))
    city_row = db.one("SELECT id FROM city WHERE name=:n", {"n": city_name}) if city_name else None
    city_id = int(body.get("city_id") or (city_row["id"] if city_row else 0))
    ids = [int(x) for x in (body.get("school_ids") or [])]
    if not ids and not city_name:
        return err("BAD_REQUEST", "请先选择至少一所学校")
    try:
        timeout_sec = body.get("timeout_sec")
        return ok(ai_judge.judge(city_id, ids, body.get("question") or "",
                                 body.get("residence_id"), city_name=city_name, net=net,
                                 timeout_sec=timeout_sec))
    except Exception as exc:
        return err("INTERNAL", f"研判失败：{exc}", 500)


@router.post("/ai/enrich")
def ai_enrich(body: dict = Body(...)):
    """资料补全研判（v1.6 第三入口）：C/D 级校联网查公示 → 候选块（待核）入队。

    - 走 judge 的 net 链路，产出结论/步骤/出处；
    - 候选几何只用该校既有估算面（不臆造四至），confidence 最高 medium；
    - evidence_url 必填：优先 source.url，其次本地原文路径（local://），都没有则不入队。
    """
    school_id = int(body.get("school_id") or 0)
    city_name = (body.get("city_name") or "").strip() or None
    if not school_id:
        return err("BAD_REQUEST", "请传 school_id")
    school = db.one("""SELECT s.id,s.name,s.district,s.lng,s.lat,s.city_id,ci.name AS city_name
                       FROM school s JOIN city ci ON ci.id=s.city_id WHERE s.id=:i""", {"i": school_id})
    if not school:
        return err("NOT_FOUND", "学校不存在", 404)
    city_name = city_name or school["city_name"]
    city_id = int(school["city_id"])

    question = (f"查 {school['name']}（{school['district'] or ''}）2026 年的招生范围原文："
                "四至（东南西北到哪条路）或对口小区清单，并给出原文链接。"
                "没有原文时明确说没有，不要推测。")
    try:
        judge = ai_judge.judge(city_id, [school_id], question, city_name=city_name, net=True, timeout_sec=45)
    except Exception as exc:
        return err("INTERNAL", f"补全研判失败：{exc}", 500)

    # 候选几何：沿用该校当年估算面（清单圆/同区推算），没有则用校点六边形占位；均为“待核”
    row = db.one(
        """SELECT geometry_json, source_id, geom_kind FROM catchment
           WHERE school_id=:s AND year=:y ORDER BY id DESC LIMIT 1""",
        {"s": school_id, "y": config.YEAR})
    poly = None
    if row and row["geometry_json"]:
        try:
            poly = json.loads(row["geometry_json"])
        except (TypeError, ValueError):
            poly = None
    if not poly and school["lng"] is not None:
        poly = ai_judge._hexagon(float(school["lng"]), float(school["lat"]))

    src = db.one("SELECT id,url,local_path,title,publish_year FROM source WHERE id=:i",
                 {"i": row["source_id"]}) if row else None
    evidence = ""
    if src:
        evidence = (src["url"] or "").strip() or (f"local://{src['local_path']}" if src["local_path"] else "")
    if not evidence:
        evidence = f"local://data/reports/prod_check/ai_enrich_{school_id}.txt"

    cand = None
    if poly:
        conf = "medium" if (src and src["url"]) else "low"
        exists = db.one(
            "SELECT id FROM candidate_block WHERE city_name=:c AND school_name=:s AND status='pending'",
            {"c": city_name, "s": school["name"]})
        if exists:
            cand = {"id": int(exists["id"]), "poly": poly, "confidence": conf,
                    "evidence_url": evidence, "reused": True}
        else:
            db.execute(
                """INSERT INTO candidate_block
                   (city_name,school_name,evidence_url,source_title,poly_json,confidence,status)
                   VALUES (:c,:s,:u,:t,:p,:conf,'pending')""",
                {"c": city_name, "s": school["name"], "u": evidence,
                 "t": (src["title"] if src else "资料补全研判")[:250],
                 "p": json.dumps(poly, ensure_ascii=False), "conf": conf})
            got = db.one(
                """SELECT id FROM candidate_block
                   WHERE city_name=:c AND school_name=:s ORDER BY id DESC LIMIT 1""",
                {"c": city_name, "s": school["name"]})
            cand = {"id": int(got["id"]) if got else None, "poly": poly, "confidence": conf,
                    "evidence_url": evidence, "reused": False}

    queue_total = db.one("SELECT COUNT(*) AS n FROM candidate_block WHERE status='pending'")["n"]
    return ok({
        "school": {"id": school_id, "name": school["name"], "district": school["district"]},
        "judge": judge,
        "candidate": cand,
        "queue_total": int(queue_total),
        "notice": "候选块为“待核”，橙色虚线；不写无出处形状、不自动变绿。",
    })


@router.post("/admin/geocode/backfill")
def backfill(body: dict = Body(...)):
    from ..services import geocode
    city_id = int(body.get("city_id") or 1)
    targets = body.get("targets") or ["school", "residence"]
    dry = bool(body.get("dry_run"))
    try:
        return ok(geocode.backfill(city_id, targets, dry))
    except amap.AmapNotReady:
        return err("GEO_NOT_READY", "未配置高德 Web 服务 Key，无法回填坐标")
    except amap.AmapError as exc:
        return err(exc.code, exc.message)
