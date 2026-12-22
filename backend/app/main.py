# -*- coding: utf-8 -*-
"""FastAPI 入口（v1.7 上线版）

启动：cd backend && py -3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
或直接：powershell -ExecutionPolicy Bypass -File start.ps1
前端：http://127.0.0.1:8000/
"""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .routers import api

FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"


class CachedStatic(StaticFiles):
    """静态资源带缓存头：assets 下长缓存（文件名带 ?v=），HTML 每次协商。"""

    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        p = (path or "").replace("\\", "/").lstrip("/")
        if p.lower().endswith((".js", ".css", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".woff2", ".ico")):
            resp.headers["Cache-Control"] = "public, max-age=86400"
        else:
            resp.headers["Cache-Control"] = "no-cache"
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp


app = FastAPI(title="智能地图 · 学区关联查询", version=config.VERSION,
              description="郑州学区/住宅关联检索（数据仅供参考，不构成入学承诺）")

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api.router)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    return JSONResponse(status_code=500,
                        content={"ok": False, "error": {"code": "INTERNAL", "message": str(exc)}})


@app.middleware("http")
async def api_404_as_json(request: Request, call_next):
    resp = await call_next(request)
    if resp.status_code == 404 and request.url.path.startswith("/api/"):
        return JSONResponse(status_code=404,
                            content={"ok": False, "error": {"code": "NOT_FOUND", "message": "接口不存在"}})
    return resp


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True, "version": config.VERSION}


@app.on_event("startup")
def _startup():
    print(f"[smap] v{config.VERSION} 启动  地图={'就绪' if config.AMAP_JS_KEY else '未配置'} "
          f"检索={'就绪' if config.AMAP_WEB_KEY else '未配置'} "
          f"AI={'就绪' if config.LLM_API_KEY else '降级模式'}")


if FRONTEND_DIR.exists():
    @app.get("/404", include_in_schema=False)
    def not_found_page():
        return FileResponse(str(FRONTEND_DIR / "404.html"), status_code=404)

    app.mount("/", CachedStatic(directory=str(FRONTEND_DIR), html=True), name="frontend")
