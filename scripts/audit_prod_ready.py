# -*- coding: utf-8 -*-
"""上线就绪自查：静态资源头 / 404 / 元信息 / config 字段 / 版本一致性。"""
import json
import re
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[1]


def get(path):
    try:
        r = urllib.request.urlopen(BASE + path, timeout=20)
        return r.status, r.headers, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode("utf-8", "replace")


print("== 响应头 ==")
for p in ("/assets/app.js?v=3.0", "/assets/theme.css?v=3.0", "/", "/zzz-not-found"):
    st, h, b = get(p)
    print(f"{p:28s} {st} cache={h.get('Cache-Control')} ctype={h.get('Content-Type','')[:28]} nosniff={h.get('X-Content-Type-Options')}")

print("\n== 404 ==")
st, h, b = get("/zzz-not-found")
print("html 404 ->", st, "含404页标记:", "404" in b[:4000], "长度", len(b))
st, h, b = get("/api/zzz")
print("api 404 ->", st, b[:120])
print("html404 内容首行:", [ln.strip() for ln in b.splitlines() if "<title" in ln][:1])
st, h, b = get("/zzz-not-found")
print("页面 title:", re.findall(r"<title>(.*?)</title>", b)[:1])

print("\n== 元信息 ==")
st, h, b = get("/")
print("status", st)
print("lang:", re.findall(r'<html[^>]*lang="([^"]+)"', b)[:1])
print("title:", re.findall(r"<title>(.*?)</title>", b)[:1])
print("description:", re.findall(r'<meta name="description" content="([^"]{0,60})', b)[:1])
print("favicon:", re.findall(r'<link rel="icon"[^>]{0,40}', b)[:1])
print("app.js 版本串:", re.findall(r"assets/app\.js\?v=[\d.]+", b)[:2])

print("\n== /api/config ==")
st, h, b = get("/api/config")
raw = json.loads(b)
cfg = raw.get("data", raw)
print("envelope keys:", sorted(raw.keys()))
print("data keys:", sorted(cfg.keys()))
print("version:", cfg.get("version"), "year:", cfg.get("year"), "source_year:", cfg.get("source_year"))
print("无 Web Key:", not any("WEB" in k.upper() for k in cfg))

print("\n== 版本一致性 ==")
cfgpy = (ROOT / "backend/app/config.py").read_text(encoding="utf-8")
print("config.py VERSION:", re.findall(r'VERSION\s*=\s*"([^"]+)"', cfgpy))
print("前端 api 版本变量:", re.findall(r'v=([\d.]+)"', (ROOT / "frontend/index.html").read_text(encoding="utf-8"))[:2])

print("\n== 调试残留 ==")
for f in list((ROOT / "frontend/assets").glob("*.js")) + [ROOT / "frontend/index.html"]:
    t = f.read_text(encoding="utf-8")
    print(f"{f.name:12s} console.log={t.count('console.log')} console.debug={t.count('console.debug')} "
          f"debugger={t.count('debugger')} data-testid={t.count('data-testid')} window.__={t.count('window.__')}")

print("\n== 上线文件 ==")
for f in ("start.ps1", ".gitignore", "frontend/404.html", "v1.7_交付说明.md",
          "data/reports/prod_check/上线就绪清单.md", "data/reports/prod_check/真人调试记录.md"):
    p = ROOT / f
    print(f"{f:52s} {'OK' if p.exists() else '缺失'} {p.stat().st_size if p.exists() else ''}")
gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
print(".gitignore 覆盖 env:", [ln for ln in gi.splitlines() if "env" in ln])
