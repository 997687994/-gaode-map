# -*- coding: utf-8 -*-
"""配置加载：读 backend/.env（不引入 python-dotenv 依赖）"""
import os
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def _load_env() -> None:
    if not ENV_PATH.exists():
        return
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:      # 已被真实环境变量覆盖则不动
            os.environ[k] = v


_load_env()


def get(key: str, default: str = "") -> str:
    return os.environ.get(key, default) or default


MYSQL_DSN = get("MYSQL_DSN", "mysql+pymysql://root:123456@127.0.0.1:3306/smap_v1?charset=utf8mb4")
AMAP_WEB_KEY = get("AMAP_WEB_KEY")
AMAP_JS_KEY = get("AMAP_JS_KEY")
AMAP_JS_SECRET = get("AMAP_JS_SECRET")
LLM_BASE_URL = get("LLM_BASE_URL")
LLM_API_KEY = get("LLM_API_KEY")
LLM_MODEL = get("LLM_MODEL")

APP_HOST = get("APP_HOST", "127.0.0.1")
APP_PORT = int(get("APP_PORT", "8000") or 8000)
CORS_ORIGINS = [o.strip() for o in get(
    "CORS_ORIGINS",
    "http://127.0.0.1:5500,http://localhost:5500,http://localhost:8000,http://127.0.0.1:8000",
).split(",") if o.strip()]

VERSION = "1.7.0"

# 年度口径（2026-12 起统一）：公示年度一律 2026；2025 仅作 source_year 对照保留
YEAR = 2026
SOURCE_YEAR = 2025

DISCLAIMER = {
    "catchment": "划片信息为该年度学校公示内容，仅作历史参考，不构成入学承诺；请以入学当年学校及区教育局公告为准。",
    "residence": "住宅点位为小区位置示意，用于距离测算，不代表在售房源，不含价格与交易信息。",
    "ranking": "榜单为民间/媒体整理，非官方排名，不同来源名次存在差异，仅供参考。",
    "junior": "郑州公办初中按“以家庭实际住址为准、区中招办统一分配”执行，本系统初中关联为弱参考，不代表对口。",
}

CLUE_WEIGHT = {"official": 1.0, "inferred": 0.5, "exception": 0.3, "policy": 0.2}
