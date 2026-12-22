# -*- coding: utf-8 -*-
"""一次性补丁：让 estimate_scope / ingest_levels 支持 2026 公众号语料出处与原文

1. estimate_scope：每个 level 条目带上 rule_text（原文）与 source_meta（出处字典），
   并在 basis 里标注是 2026 原文还是沿用 2025 对照。
2. ingest_levels：写 catchment 时优先用 source_meta 建 source（含 local_path、
   公众号名、发布年），并写 rule_text。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# ---------------- estimate_scope ----------------
p = ROOT / "scripts" / "estimate_scope.py"
s = p.read_text(encoding="utf-8")

old = """        src = corpus.get(key) or {}
        items = src.get("items") or []
        source_url = (src.get("source") or {}).get("url") or \"\""""
new = """        src = corpus.get(key) or {}
        items = src.get("items") or []
        src_meta = src.get("source") or {}
        source_url = src_meta.get("url") or ""
        rule_text = "\\n".join((it.get("raw_text") or "").strip()
                              for it in items if (it.get("raw_text") or "").strip())
        year_tag = "2026 公示" if src.get("year_2026") else "2025 公示（2026 未取得原文，沿用对照）\""""
assert old in s, "estimate_scope 头部锚点没找到"
s = s.replace(old, new)

# 每个 add_entry 里补 rule_text / source_meta
s = s.replace('"units_unlocated": units_unlocated, "source_url": source_url,',
              '"units_unlocated": units_unlocated, "source_url": source_url,\n'
              '                "rule_text": rule_text, "source_meta": src_meta if src.get("year_2026") else None,')
s = s.replace('"basis": "2026 公示四至围合（four_side_result 状态 ok/minor，未被人工复核否决）",',
              '"basis": f"{year_tag} 四至围合（four_side_result 状态 ok/minor，未被人工复核否决）",')

p.write_text(s, encoding="utf-8")
print("[ok] estimate_scope.py 补丁完成")

# ---------------- ingest_levels ----------------
p = ROOT / "scripts" / "ingest_levels.py"
s = p.read_text(encoding="utf-8")

old = """    if url:
            s = db.one("SELECT id FROM source WHERE url=:u LIMIT 1", {"u": url})"""
old = old.replace("    if url:", "        if url:")
assert old in s, "ingest_levels url 锚点没找到"

new = """        meta_src = e.get("source_meta") or {}
        if isinstance(meta_src, dict) and meta_src:
            m_title = (meta_src.get("title") or f"{name} 2026 招生/划片公示")[:200]
            m_pub = (meta_src.get("publisher") or "")[:80] or None
            m_url = (meta_src.get("url") or "")[:500]
            m_path = (meta_src.get("local_path") or "")[:300] or None
            m_kind = meta_src.get("kind") if meta_src.get("kind") in (
                "official", "media", "ranking", "map_poi", "manual") else "media"
            m_cred = 5 if m_kind == "official" else 3
            m_year = YEAR
            pub = str(meta_src.get("published") or "")
            if len(pub) >= 4 and pub[:4].isdigit():
                m_year = int(pub[:4])
            hit = None
            if m_url:
                hit = db.one("SELECT id FROM source WHERE url=:u LIMIT 1", {"u": m_url})
            if not hit:
                hit = db.one("SELECT id FROM source WHERE title=:t AND publisher<=>CAST(:p AS CHAR) LIMIT 1",
                             {"t": m_title, "p": m_pub})
            if hit:
                src_id = int(hit["id"])
                if not args.dry_run and (m_path or m_url):
                    db.execute("UPDATE source SET local_path=COALESCE(local_path,:lp), "
                               "publish_year=:y WHERE id=:i",
                               {"lp": m_path, "y": m_year, "i": src_id})
            elif not args.dry_run:
                db.execute(
                    \"\"\"INSERT INTO source (title,publisher,url,publish_year,kind,credibility,note,local_path)
                       VALUES (:t,:p,:u,:y,:k,:c,:n,:lp)\"\"\",
                    {"t": m_title, "p": m_pub, "u": m_url or None, "y": m_year,
                     "k": m_kind, "c": m_cred,
                     "n": "2026 公众号原文（本地存档）"[:500], "lp": m_path})
                src_id = int(db.one(
                    "SELECT id FROM source WHERE title=:t AND publisher<=>CAST(:p AS CHAR) "
                    "ORDER BY id DESC LIMIT 1", {"t": m_title, "p": m_pub})["id"])
        elif url:"""
s = s.replace("        if url:", new, 1)
p.write_text(s, encoding="utf-8")
print("[ok] ingest_levels.py 补丁完成")
