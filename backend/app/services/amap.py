# -*- coding: utf-8 -*-
"""高德 Web 服务 API 客户端（服务端专用，Key 不出后端）

- 所有请求经 provider_cache 落库缓存，保护 5000 次/月 的搜索配额
- 无 Key 时抛 AmapNotReady，由上层转成 GEO_NOT_READY
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta
from typing import Any

import requests

from .. import config, db

BASE = "https://restapi.amap.com"

TTL = {
    "place/text": 7 * 24 * 3600,
    "place/around": 7 * 24 * 3600,
    "geocode/geo": 30 * 24 * 3600,
    "config/district": 30 * 24 * 3600,
}


class AmapError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class AmapNotReady(AmapError):
    def __init__(self):
        super().__init__("GEO_NOT_READY", "未配置 AMAP_WEB_KEY，无法调用高德检索/地理编码")


def _cache_key(endpoint: str, params: dict) -> str:
    raw = endpoint + "|" + "&".join(f"{k}={params[k]}" for k in sorted(params))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _cache_get(key: str) -> dict | None:
    row = db.one(
        "SELECT payload_json FROM provider_cache WHERE cache_key=:k AND expires_at > NOW()",
        {"k": key},
    )
    return json.loads(row["payload_json"]) if row else None


def _cache_put(key: str, endpoint: str, payload: dict) -> None:
    ttl = TTL.get(endpoint, 3600)
    db.execute(
        """REPLACE INTO provider_cache (cache_key, provider, endpoint, payload_json, created_at, expires_at)
           VALUES (:k,'amap',:e,:p,NOW(),:exp)""",
        {"k": key, "e": endpoint, "p": json.dumps(payload, ensure_ascii=False),
         "exp": datetime.now() + timedelta(seconds=ttl)},
    )


def call(endpoint: str, params: dict[str, Any], use_cache: bool = True) -> dict:
    """endpoint 形如 'place/text'；params 不含 key。"""
    if not config.AMAP_WEB_KEY:
        raise AmapNotReady()

    params = {k: v for k, v in params.items() if v not in (None, "")}
    key = _cache_key(endpoint, params)
    if use_cache:
        hit = _cache_get(key)
        if hit is not None:
            hit["_cached"] = True
            return hit

    q = dict(params, key=config.AMAP_WEB_KEY, output="JSON")
    try:
        r = requests.get(f"{BASE}/v5/{endpoint}" if endpoint.startswith("place") else f"{BASE}/v3/{endpoint}",
                         params=q, timeout=8)
        data = r.json()
    except Exception as exc:  # 网络问题
        raise AmapError("AMAP_QUOTA", f"高德接口请求失败：{exc}") from exc

    if str(data.get("status")) != "1":
        info = data.get("infocode", "")
        msg = data.get("info", "未知错误")
        if info in ("10001", "10002", "10003", "10004", "10009"):
            raise AmapError("GEO_NOT_READY", f"高德 Key 无效或无权：{msg}({info})")
        if info in ("10044", "10045", "10019"):
            raise AmapError("AMAP_QUOTA", f"高德配额/并发受限：{msg}({info})")
        raise AmapError("AMAP_QUOTA", f"高德返回错误：{msg}({info})")

    if use_cache:
        _cache_put(key, endpoint, data)
    return data


# ---------------------------------------------------------------- 语义封装

def place_text(keywords: str, region: str, types: str | None = None,
               page_size: int = 25, page_num: int = 1, city_limit: bool = True) -> dict:
    return call("place/text", {
        "keywords": keywords, "region": region, "city_limit": "true" if city_limit else "false",
        "types": types, "page_size": min(page_size, 25), "page_num": page_num,
        "show_fields": "business",
    })


def district(keywords: str) -> dict:
    """行政区划查询，返回首个匹配的 adcode/center。"""
    data = call("config/district", {"keywords": keywords, "subdistrict": 0})
    ds = data.get("districts") or []
    if not ds:
        raise AmapError("NOT_FOUND", f"未找到城市：{keywords}")
    d = ds[0]
    lng, lat = (d.get("center") or "0,0").split(",")
    return {"name": d.get("name"), "adcode": d.get("adcode"),
            "center": [float(lng), float(lat)], "level": d.get("level")}


def geocode(address: str, city: str) -> dict | None:
    """地址→坐标；无结果返回 None。"""
    data = call("geocode/geo", {"address": address, "city": city})
    gs = data.get("geocodes") or []
    if not gs:
        return None
    g = gs[0]
    lng, lat = (g.get("location") or "0,0").split(",")
    return {"lng": float(lng), "lat": float(lat), "formatted": g.get("formatted_address"),
            "level": g.get("level")}


def search_first(keywords: str, city: str, types: str | None = None) -> list[dict]:
    """关键字检索并归一化为 [{name,lng,lat,poi_id,address,typecode}]"""
    data = place_text(keywords=keywords, region=city, types=types)
    out = []
    for p in (data.get("pois") or []):
        loc = p.get("location") or ""
        if "," not in loc:
            continue
        lng, lat = loc.split(",")[:2]
        out.append({"name": p.get("name"), "lng": float(lng), "lat": float(lat),
                    "poi_id": p.get("id"), "address": p.get("address"),
                    "typecode": p.get("typecode")})
    return out
