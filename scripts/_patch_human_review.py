import json
import pathlib

root = pathlib.Path(__file__).resolve().parents[1]
p = root / "scripts" / "build_blocks.py"
s = p.read_text(encoding="utf-8")

s = s.replace('''RESULT = ROOT / "data" / "reports" / "four_side_result.json"''',
              '''RESULT = ROOT / "data" / "reports" / "four_side_result.json"
HUMAN = ROOT / "data" / "reports" / "human_review.json"''', 1)

# 全量重建：连 official_four_side 一起清掉，以结果文件为唯一真相
s = s.replace("""               WHERE s.city_id = :cid AND c.geom_kind IN ('derived','textonly','official')\"""",
              """               WHERE s.city_id = :cid
                 AND c.geom_kind IN ('derived','textonly','official','official_four_side')\"""", 1)
s = s.replace('print(f"下架 v1.1 推演/无面块：{n} 条")',
              'print(f"清空旧块（含 v1.1 推演块）：{n} 条，随后按结果文件重建")', 1)

# 读人工复核结论
s = s.replace("""    city = db.one("SELECT id FROM city WHERE name = :n", {"n": CITY})""",
              """    human = {}
    if HUMAN.exists():
        for v in json.loads(HUMAN.read_text(encoding="utf-8")).get("verdicts", []):
            human[(v["district"], v["school"])] = v

    city = db.one("SELECT id FROM city WHERE name = :n", {"n": CITY})""", 1)

# 应用人工结论：不通过→跳过；存疑/通过→写入 note
s = s.replace("""        src = rec.get("source") or {}""",
              """        hv = human.get(key) or {}
        if hv.get("verdict") == "不通过":
            print(f"  [skip] 人工复核不通过：{rec['name']}（{hv.get('reason','')[:40]}）")
            failed_note.append(rec["name"])
            skip += 1
            continue
        src = rec.get("source") or {}""", 1)

s = s.replace('''    seen: set[tuple[str, str]] = set()
    ins = upd = skip = 0''',
              '''    seen: set[tuple[str, str]] = set()
    failed_note: list[str] = []
    ins = upd = skip = 0''', 1)

s = s.replace('''        note = f"v1.2 四至几何化（{rec.get('method')}）；" + \\
               ("；".join(rec.get("review_flags") or []) or "四边围合、方位一致")''',
              '''        note = f"v1.2 四至几何化（{rec.get('method')}）；" + \\
               ("；".join(rec.get("review_flags") or []) or "四边围合、方位一致")
        if hv:
            note += f"；人工复核{ hv['verdict'] }：{hv.get('reason','')}"''', 1)

s = s.replace('''    print(f"入库完成：新增 {ins} 条，更新 {upd} 条，跳过 {skip} 条；"''',
              '''    if failed_note:
        print("人工复核不通过、已下架：", "、".join(failed_note))
    print(f"入库完成：新增 {ins} 条，更新 {upd} 条，跳过 {skip} 条；"''', 1)

p.write_text(s, encoding="utf-8")
print("build_blocks.py patched")
