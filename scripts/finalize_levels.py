# -*- coding: utf-8 -*-
"""四级出图数据收尾：校点存疑降级 + A 级同几何别名去重 + 重生成 level_stats.csv

背景（诚实性约束，ADR-015「估算不得冒充官方」）：
- data/geo/school_coords.json 里有若干"高德回了另一所学校"的错点（如 昌华路小学 被定位到
  文兴路小学、龙源小学 被定位到龙翼第二小学）。这些点如果照画估算圆，等于把 A 校的圈挂到 B 校名下。
  处理：判为"校点存疑"，退为 缺坐标·待核（不出几何、不入库），并单独出清单给用户核。
- 蒲公英小学 / 康平小学 两条 A 级条目是同一公示块的别名变体，几何完全相同 → 只保留一条入库。

用法：py -3 scripts/finalize_levels.py
"""
from __future__ import annotations

import json
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEVELS = ROOT / "data/reports/scope_levels.json"
COORDS = ROOT / "data/geo/school_coords.json"
CSV = ROOT / "data/reports/level_stats.csv"
SUSPECT_JSON = ROOT / "data/reports/coord_suspect.json"


def norm(s: str) -> str:
    s = re.sub(r"[\s（）()·\-—]", "", s or "")
    s = re.sub(r"^河南省", "", s)
    s = re.sub(r"^郑州市", "", s)
    s = re.sub(r"^(金水区|中原区|二七区|管城回族区|管城区|惠济区|郑东新区)", "", s)
    return s


def core(s: str) -> str:
    s = norm(s)
    for t in ("小学部", "小学", "学校", "教育集团", "校区", "(建设中)", "建设中"):
        s = s.replace(t, "")
    return s


def main() -> int:
    levels_doc = json.loads(LEVELS.read_text(encoding="utf-8"))
    levels = levels_doc["levels"]
    coords = json.loads(COORDS.read_text(encoding="utf-8"))

    # 所有条目的规范校名（用于识别"POI 指向了另一所本校名单里的学校"）
    name_index: dict[str, list[str]] = defaultdict(list)
    for e in levels:
        name_index[norm(e["school"])].append(e["key"])

    suspects: list[dict] = []
    for e in levels:
        if not e.get("geometry_wgs84"):
            continue
        c = coords.get(e["key"]) or {}
        if c.get("status") != "ok":
            continue
        own = norm(e["school"])
        poi = norm(c.get("poi_name") or "")
        score = float(c.get("score") or 1)
        if not poi or poi == own:
            continue
        hit_other = [k for k in name_index.get(poi, []) if k != e["key"]]
        # 规则 a：POI 名正好等于名单里另一所学校 → 明确错点
        # 规则 b：低分且彼此核心名互不包含 → 大概率错点
        rule = None
        if hit_other:
            rule = "a"
        elif score < 0.75 and core(poi) not in core(own) and core(own) not in core(poi):
            rule = "b"
        if rule:
            suspects.append({
                "key": e["key"], "school": e["school"], "district": e["district"],
                "level_before": e["level"], "poi_name": c.get("poi_name"),
                "score": score, "lng": c.get("lng"), "lat": c.get("lat"),
                "hit_other": hit_other, "rule": rule,
            })

    print(f"校点存疑 {len(suspects)} 条（规则 a={sum(1 for s in suspects if s['rule']=='a')} "
          f"/ b={sum(1 for s in suspects if s['rule']=='b')}）")
    SUSPECT_JSON.write_text(json.dumps(suspects, ensure_ascii=False, indent=1), encoding="utf-8")

    sus_keys = {s["key"] for s in suspects}
    for e in levels:
        if e["key"] in sus_keys:
            s = next(x for x in suspects if x["key"] == e["key"])
            e["level"] = "none"
            e["geom_kind"] = None
            e["level_detail"] = None
            e["geometry_wgs84"] = None
            e["radius_m"] = None
            e["area_km2"] = None
            e["basis"] = (f"校点存疑：高德把该校定位到「{s['poi_name']}」（评分 {s['score']:.2f}），"
                          f"不出估算几何")
            e["note"] = "缺坐标·待核（校点存疑）"

    # A 级同几何别名去重
    seen: dict[tuple, str] = {}
    alias_skipped: list[str] = []
    for e in levels:
        g = e.get("geometry_wgs84")
        if e["level"] != "A" or not g:
            continue
        sig = (e["district"], round(g[0][0], 4), round(g[0][1], 4), len(g))
        if sig in seen:
            alias_skipped.append(f"{e['school']}（与 {seen[sig]} 同一公示块）")
            e["level"] = "none"
            e["geom_kind"] = None
            e["level_detail"] = None
            e["geometry_wgs84"] = None
            e["radius_m"] = None
            e["area_km2"] = None
            e["basis"] = f"与「{seen[sig]}」为同一公示四至块的别名变体，避免重复上图不单独出图"
            e["note"] = "别名变体（不重复出图）"
        else:
            seen[sig] = e["school"]

    LEVELS.write_text(json.dumps(levels_doc, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- 重生成 CSV（保留原有排版：总计 / 分区小计 / 明细）----
    by_d = defaultdict(Counter)
    coord_state = {}
    for e in levels:
        st = "ok" if e.get("level") in ("A", "B", "C", "D") else (
            "缺坐标" if e.get("note", "").startswith("缺坐标") and "存疑" not in e.get("note", "")
            else ("校点存疑" if "存疑" in (e.get("note") or "") else "缺坐标"))
        coord_state[e["key"]] = st
        by_d[e["district"]][e["level"]] += 1

    total = Counter()
    for d, c in by_d.items():
        total.update(c)

    lines = ["区,学校全称,等级,level_detail,半径m,面积km2,依据,来源URL,校点状态"]

    def summary_cell(c: Counter) -> str:
        return (f"A={c['A']} B={c['B']} C={c['C']} D={c['D']} 未出图={c['none']}")

    lines.append(f"总计,六区合计,,,,,{summary_cell(total)},,")
    for d in ("金水区", "中原区", "二七区", "管城回族区", "惠济区", "郑东新区"):
        lines.append(f"{d},小计,,,,,{summary_cell(by_d[d])},,")
    for e in levels:
        lv = e["level"] if e["level"] in ("A", "B", "C", "D") else "—"
        radius = f"{e['radius_m']:.1f}" if e.get("radius_m") else ""
        area = f"{e['area_km2']:.3f}" if e.get("area_km2") else ""
        basis = (e.get("basis") or "").replace(",", "，")
        lines.append(f"{e['district']},{e['school']},{lv},{e.get('level_detail') or ''},"
                     f"{radius},{area},{basis},{e.get('source_url') or ''},{coord_state[e['key']]}")
    CSV.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("等级分布：", dict(total))
    print(f"别名去重 {len(alias_skipped)} 条：{alias_skipped}")
    print(f"已写 {LEVELS.name} / {CSV.name} / {SUSPECT_JSON.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
