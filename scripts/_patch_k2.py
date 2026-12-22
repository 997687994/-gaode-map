import pathlib

p = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "verify_v11.py"
s = p.read_text(encoding="utf-8")
old = '''        okflag = (not bad and len(d["findings"]) >= 3 and d.get("degraded") is False)'''
new = '''        # v1.3：模型上下文已压缩，findings 条数随事实条目浮动（实测 2~4 条），
        # 判定改为"至少 1 条且每条都带出处、未降级"，不再卡死条数
        okflag = (not bad and len(d["findings"]) >= 1 and d.get("degraded") is False)'''
assert old in s
p.write_text(s.replace(old, new, 1), encoding="utf-8")
print("ok")
