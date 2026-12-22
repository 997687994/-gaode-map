# -*- coding: utf-8 -*-
"""微信公众号 / 外部批次人工补录 · 唯一入库通道（v1.3）

路线（人工，不写爬虫、不自动抓公众号）：
  1. 本人在浏览器打开搜狗微信（过人机验证），读文章正文；
  2a. 把文章 URL 贴进 `data/inbox/wechat_links.txt`（行尾可用 ` | 学校全称` 指定归属）；
  2b. 或把「校名 → 四至原文 → 来源 URL」整理成 CSV / JSON 放进
      `data/inbox/external_batch/`（格式见该目录 README.md）；
  3. 本脚本读两处输入，复用 `four_side_geo.py` 的四至引擎算 WGS84 多边形，
     做与引擎一致的自检（面积 0.03~40km²、校点在面内、district_ratio≥0.85），
     给出「升级到 A / 仍 C / 不达标原因」。

用法：
  py -3 scripts/ingest_wechat_links.py              # 默认 dry-run，不连库
  py -3 scripts/ingest_wechat_links.py --apply      # 自检通过才入库
  py -3 scripts/ingest_wechat_links.py --links 路径 --batch 路径

输入格式：
  - 链接文件：每行一个 URL；`#` 开头为注释；行尾 ` | 学校全称` 指定归属。
  - 外部批次 CSV 列：district, school, rule_text, source_url, doc_title, pub_date
  - 外部批次 JSON：上述字段的对象数组（见 external_batch/README.md）。

输出：
  - dry-run / 试运行结果写 `data/reports/wechat_ingest.json`（候选结果 + 每条失败原因），
    不连库、不写库；`--apply` 才把自检通过的条目 upsert 进 catchment，并在 source 表
    按 URL 去重补 official 出处（口径同 `scripts/ingest_levels.py`）。
  - 抓不到 / 抽不到四至 / 校名对不上的条目必须记录失败原因，不静默跳过。
  - 空输入（收件箱只有注释、批次目录为空）正常跑完，打印「0 条待处理」，退出码 0。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import four_side_geo as fgeo  # noqa: E402  复用 Roads/pj/build_block/text_sides/to_wgs_ring

try:  # requests 已装则用；未装则走标准库 urllib
    import requests  # type: ignore
except ImportError:  # pragma: no cover
    requests = None

LEVELS_JSON = ROOT / "data/reports/scope_levels.json"
COORDS_JSON = ROOT / "data/geo/school_coords.json"
DISTRICTS_JSON = ROOT / "data/geo/districts.json"
DEFAULT_LINKS = ROOT / "data/inbox/wechat_links.txt"
DEFAULT_BATCH = ROOT / "data/inbox/external_batch"
REPORT_JSON = ROOT / "data/reports/wechat_ingest.json"

CITY = "郑州"
YEAR = 2026
AREA_MIN, AREA_MAX = 0.03, 40.0
RATIO_MIN = 0.85
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

DIR_WORDS = ("以东", "以西", "以南", "以北")


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def norm(s: str) -> str:
    return (s or "").strip().replace(" ", "").replace("　", "").replace("（", "(").replace("）", ")")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


# --------------------------------------------------------------------------- #
# 链接收件箱解析
# --------------------------------------------------------------------------- #
def parse_links(path: Path) -> list[dict]:
    """解析 wechat_links.txt；注释/空行忽略，每行一条待处理记录。"""
    out: list[dict] = []
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "|" in line:
            url, school = [x.strip() for x in line.split("|", 1)]
        else:
            url, school = line, ""
        out.append({"source": "link", "source_url": url, "school": school,
                    "district": "", "rule_text": "", "doc_title": "", "pub_date": "",
                    "file": path.name})
    return out


# --------------------------------------------------------------------------- #
# 外部批次解析（CSV / JSON）
# --------------------------------------------------------------------------- #
REQUIRED = ("district", "school", "rule_text", "source_url")


def _batch_record(d: dict, file: str) -> dict:
    return {
        "source": "batch",
        "district": (d.get("district") or "").strip(),
        "school": (d.get("school") or "").strip(),
        "rule_text": (d.get("rule_text") or "").strip(),
        "source_url": (d.get("source_url") or "").strip(),
        "doc_title": (d.get("doc_title") or "").strip(),
        "pub_date": (d.get("pub_date") or "").strip(),
        "file": file,
    }


def parse_batch(path: Path) -> list[dict]:
    out: list[dict] = []
    if not path.exists():
        return out
    files: list[Path] = []
    if path.is_dir():
        files = sorted(list(path.glob("*.csv")) + list(path.glob("*.json")))
    else:
        files = [path]
    for f in files:
        if f.suffix.lower() == ".json":
            data = load_json(f)
            if isinstance(data, dict):
                data = data.get("records") or data.get("items") or []
            for d in data:
                out.append(_batch_record(d, f.name))
        else:
            with f.open(newline="", encoding="utf-8-sig") as fh:
                for d in csv.DictReader(fh):
                    out.append(_batch_record(d, f.name))
    return out


# --------------------------------------------------------------------------- #
# 正文抓取与四至抽取
# --------------------------------------------------------------------------- #
def fetch_article(url: str) -> tuple[str | None, str | None]:
    """返回 (正文文本, 错误原因)；HTTP 状态 / 请求异常都落到错误原因，不抛异常。"""
    if requests is not None:
        try:
            resp = requests.get(url, headers={"User-Agent": UA}, timeout=10)
            if resp.status_code != 200:
                return None, f"HTTP {resp.status_code}"
            resp.encoding = resp.apparent_encoding or "utf-8"
            return extract_text(resp.text), None
        except Exception as e:  # noqa: BLE001
            return None, f"请求异常：{type(e).__name__}: {e}"
    # 无 requests 时走标准库
    from urllib.request import Request, urlopen
    from urllib.error import URLError, HTTPError
    try:
        req = Request(url, headers={"User-Agent": UA})
        with urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            return extract_text(html), None
    except HTTPError as e:
        return None, f"HTTP {e.code}"
    except (URLError, TimeoutError, OSError) as e:
        return None, f"请求异常：{type(e).__name__}: {e}"


_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_RE = re.compile(r"<(script|style|head)[\s\S]*?</\1>", re.I)


def extract_text(html: str) -> str:
    html = _BLOCK_RE.sub(" ", html or "")
    html = _TAG_RE.sub("\n", html)
    for ent, ch in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"),
                    ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'")):
        html = html.replace(ent, ch)
    lines = [ln.strip() for ln in html.splitlines() if ln.strip()]
    return "\n".join(lines)


def match_school(text: str, entries: list[dict]) -> dict | None:
    """按邻近校名在正文里匹配清单内学校；返回命中条目或 None。"""
    t = norm(text)
    hits = []
    for e in entries:
        nm = e["norm"]
        if nm and nm in t:
            hits.append((t.count(nm), len(nm), e))
    if not hits:
        return None
    hits.sort(key=lambda h: (h[0], h[1]), reverse=True)
    return hits[0][2]


def rule_text_from_article(text: str, school_norm: str) -> str:
    """从正文截取目标学校附近的四至句；优先取校名之后含方位词的片段。"""
    t = norm(text)
    idx = t.find(school_norm) if school_norm else -1
    chunk = t[idx: idx + 400] if idx >= 0 else t[:400]
    # 只保留含方位词的句子，去掉楼院/社区清单噪声
    sents = re.split(r"[，。；;、\n]", chunk)
    sides = [s for s in sents if any(w in s for w in DIR_WORDS)]
    if sides:
        return "，".join(sides)
    return chunk


# --------------------------------------------------------------------------- #
# 引擎封装
# --------------------------------------------------------------------------- #
class IngestEngine:
    """懒加载路网 / 区界 / 校点；四至围合与自检复用 four_side_geo。"""

    def __init__(self) -> None:
        self._roads: fgeo.Roads | None = None
        self._containers: dict[str, object] = {}
        self.districts = load_json(DISTRICTS_JSON)
        self.coords = load_json(COORDS_JSON)
        levels = load_json(LEVELS_JSON)
        self.entries: list[dict] = []
        for e in levels.get("levels", []):
            self.entries.append({
                "district": e.get("district", ""),
                "school": e.get("school", ""),
                "norm": norm(e.get("school", "")),
                "level": e.get("level", ""),
                "note": e.get("note", ""),
                "basis": e.get("basis", ""),
            })
        self.by_norm = {e["norm"]: e for e in self.entries}

    def roads(self) -> fgeo.Roads:
        if self._roads is None:
            self._roads = fgeo.Roads(fgeo.OSM)
        return self._roads

    def container_for(self, district: str):
        if district not in self._containers:
            d = self.districts.get(district) or {}
            rings = d.get("rings") or []
            if rings:
                largest = max((fgeo.Polygon(r) for r in rings), key=lambda p: p.area)
                self._containers[district] = fgeo.Polygon(
                    [fgeo.pj(x, y) for x, y in largest.exterior.coords])
            else:
                b = d.get("bbox") or [113.55, 34.60, 114.05, 34.95]
                self._containers[district] = fgeo.box(*fgeo.pj(b[0], b[1]), *fgeo.pj(b[2], b[3]))
        return self._containers[district]

    def coord_for(self, district: str, school: str) -> dict:
        return self.coords.get(f"{district}|{school}") or self.coords.get(
            f"{district}|{norm(school)}") or {}

    @staticmethod
    def build_item(rule_text: str) -> dict:
        item: dict = {"raw_text": rule_text}
        for name, dirn in fgeo.text_sides(rule_text):
            item[dirn] = {"name": name}
        return item

    def evaluate(self, rec: dict) -> dict:
        """对一条记录跑四至围合 + 自检；回填 status/level_after/reason/geometry 等。"""
        district, school, rule_text = rec["district"], rec["school"], rec["rule_text"]
        base = {**rec, "level_before": "", "level_after": "", "status": "failed",
                "reason": "", "area_km2": None, "district_ratio": None,
                "geometry_wgs84": None, "review_flags": []}

        entry = self.by_norm.get(norm(school))
        if not entry:
            base["reason"] = f"校名对不上：清单内无「{school}」"
            return base
        base["level_before"] = entry["level"]
        district = entry["district"]
        base["district"] = district

        coord = self.coord_for(district, entry["school"])
        if coord.get("status") != "ok" or coord.get("lng") is None:
            base["status"] = "no_geo"
            base["level_after"] = "none"
            base["reason"] = "学校无坐标（待核），先补校点再补划片"
            return base

        if not rule_text:
            base["reason"] = "正文无四至句（未抽到以东/以西/以南/以北）"
            return base
        if not any(w in rule_text for w in DIR_WORDS):
            base["reason"] = "正文无四至句（原文缺方位词）"
            return base

        lng, lat = fgeo.gcj02_to_wgs84(float(coord["lng"]), float(coord["lat"]))
        spt = fgeo.Point(*fgeo.pj(lng, lat))
        container = self.container_for(district)
        item = self.build_item(rule_text)

        r = fgeo.build_block(self.roads(), container, spt, item)
        if r["status"] != "checked":
            base["reason"] = r["reason"]
            base["level_after"] = entry["level"]
            return base

        poly = r["polygon"]
        area_km2 = poly.area / 1e6
        ratio = 1.0
        if self.districts.get(district, {}).get("rings"):
            ratio = poly.intersection(container).area / max(poly.area, 1.0)
        flags = list(r["flags_major"])
        if not (AREA_MIN <= area_km2 <= AREA_MAX):
            flags.append(f"面积异常 {area_km2:.2f}km²（应在 {AREA_MIN}~{AREA_MAX}）")
        if ratio < RATIO_MIN:
            flags.append(f"出区面积 {100 * (1 - ratio):.0f}%（district_ratio={ratio:.2f}<{RATIO_MIN}）")
        if poly.distance(spt) > 2.0:
            flags.append("校点不在面内")

        base["area_km2"] = round(area_km2, 3)
        base["district_ratio"] = round(ratio, 3)
        base["geometry_wgs84"] = fgeo.to_wgs_ring(poly.exterior.coords)
        base["review_flags"] = flags + list(r["flags_minor"])
        if flags:
            base["status"] = "rejected"
            base["level_after"] = entry["level"]
            base["reason"] = "；".join(flags)
        else:
            base["status"] = "ok"
            base["level_after"] = "A"
            base["reason"] = "自检通过，可升级 official_four_side"
        return base


# --------------------------------------------------------------------------- #
# --apply 入库（口径同 ingest_levels.py；dry-run 不连库）
# --------------------------------------------------------------------------- #
def apply_records(records: list[dict]) -> list[dict]:
    from app import db  # noqa: WPS433

    city = db.one("SELECT id FROM city WHERE name=:n", {"n": CITY})
    if not city:
        for rec in records:
            rec["apply_status"] = "skipped：库里无城市「郑州」"
        return records
    city_id = int(city["id"])

    schools = db.query(
        "SELECT id,name,district FROM school WHERE city_id=:c AND level='primary'",
        {"c": city_id})
    by_name = {r["name"]: r for r in schools}
    by_norm = {norm(r["name"]): r for r in schools}

    for rec in records:
        if rec["status"] != "ok" or rec["level_after"] != "A":
            rec["apply_status"] = "skipped：未通过自检"
            continue
        row = by_name.get(rec["school"]) or by_norm.get(norm(rec["school"]))
        if not row:
            rec["apply_status"] = "skipped：库里无此学校档"
            continue
        sid = int(row["id"])

        url = rec["source_url"]
        src_id = None
        if url:
            s = db.one("SELECT id FROM source WHERE url=:u LIMIT 1", {"u": url})
            if s:
                src_id = int(s["id"])
        if url and src_id is None:
            db.execute(
                """INSERT INTO source (title,publisher,url,publish_year,kind,credibility,note)
                   VALUES (:t,:p,:u,:y,'official',4,:n)""",
                {"t": (rec.get("doc_title") or f"{rec['school']} 2026 招生/划片公示")[:200],
                 "p": None, "u": url[:500], "y": YEAR,
                 "n": "v1.3 微信公众号/外部批次人工补录出处"})
            src_id = int(db.one("SELECT id FROM source WHERE url=:u", {"u": url})["id"])
        if src_id is None:
            rec["apply_status"] = "skipped：缺 source_url，未补 official 出处"
            continue

        ring = rec["geometry_wgs84"] or []
        geom_json = json.dumps([[round(float(x), 6), round(float(y), 6)] for x, y in ring])
        db.execute(
            """INSERT INTO catchment (school_id,year,rule_type,rule_text,units_json,source_id,
                                      confidence,note,geometry_json,geom_kind,geom_updated_at,
                                      geom_method,est_level,est_radius_m,est_basis,
                                      est_units_total,est_units_located)
               VALUES (:s,:y,'road_box',:rule,NULL,:src,'official',:note,:geom,
                       'official_four_side',NOW(),:method,'A',NULL,:basis,NULL,NULL)
               ON DUPLICATE KEY UPDATE
                 rule_type=VALUES(rule_type), rule_text=VALUES(rule_text),
                 source_id=VALUES(source_id), confidence=VALUES(confidence),
                 note=VALUES(note), geometry_json=VALUES(geometry_json),
                 geom_kind=VALUES(geom_kind), geom_updated_at=NOW(),
                 geom_method=VALUES(geom_method), est_level=VALUES(est_level),
                 est_radius_m=VALUES(est_radius_m), est_basis=VALUES(est_basis)""",
            {"s": sid, "y": YEAR, "rule": rec["rule_text"][:16000], "src": src_id,
             "note": (rec.get("basis") or "人工补录：2026 公示四至（微信公众号/外部批次）")[:480],
             "geom": geom_json, "method": "polygonize",
             "basis": "人工补录：2026 公示四至（微信公众号/外部批次）"})
        rec["apply_status"] = "applied"
    return records


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def collect_records(links_path: Path, batch_path: Path) -> list[dict]:
    records = parse_links(links_path) + parse_batch(batch_path)
    # 批次记录先做字段完整性校验，缺字段直接记失败原因
    for rec in records:
        if rec["source"] == "batch":
            missing = [k for k in REQUIRED if not rec[k]]
            if missing:
                rec["status"] = "failed"
                rec["reason"] = "字段缺失：" + "、".join(missing)
    return records


def main() -> int:
    ap = argparse.ArgumentParser(description="微信公众号/外部批次人工补录通道")
    ap.add_argument("--links", default=str(DEFAULT_LINKS), help="链接收件箱文件路径")
    ap.add_argument("--batch", default=str(DEFAULT_BATCH), help="外部批次文件或目录路径")
    ap.add_argument("--apply", action="store_true", help="自检通过后入库（默认 dry-run，不连库）")
    ap.add_argument("--out", default=str(REPORT_JSON), help="结果 JSON 输出路径")
    args = ap.parse_args()

    records = collect_records(Path(args.links), Path(args.batch))
    print(f"待处理 {len(records)} 条" if records else "0 条待处理")
    if not records:
        REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
        REPORT_JSON.write_text(json.dumps(
            {"generated_by": "ingest_wechat_links.py", "coord_sys": "wgs84", "year": YEAR,
             "dry_run": not args.apply, "counts": {}, "records": []},
            ensure_ascii=False, indent=1), encoding="utf-8")
        return 0

    engine = IngestEngine()
    results: list[dict] = []
    for rec in records:
        # 已因字段缺失判失败的批次记录，直接保留
        if rec.get("status") == "failed" and rec.get("reason"):
            results.append(rec)
            continue

        if rec["source"] == "link":
            text, err = fetch_article(rec["source_url"])
            if err:
                rec["status"] = "failed"
                rec["reason"] = err
                results.append(rec)
                continue
            if not rec["school"]:
                hit = match_school(text, engine.entries)
                if not hit:
                    rec["status"] = "failed"
                    rec["reason"] = "校名对不上：正文未匹配到清单内学校"
                    results.append(rec)
                    continue
                rec["school"] = hit["school"]
            rec["rule_text"] = rule_text_from_article(text, norm(rec["school"]))

        results.append(engine.evaluate(rec))

    if args.apply:
        results = apply_records(results)

    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(
        {"generated_by": "ingest_wechat_links.py", "coord_sys": "wgs84", "year": YEAR,
         "dry_run": not args.apply, "counts": counts, "records": results},
        ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"结果：{counts}")
    print(f"  {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
