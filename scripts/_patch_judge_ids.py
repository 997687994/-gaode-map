import pathlib

p = pathlib.Path(__file__).resolve().parents[1] / "backend" / "app" / "ai" / "judge.py"
s = p.read_text(encoding="utf-8")

old_parse = '''    try:
        m = re.search(r"\\{.*\\}", content, re.S)
        data = json.loads(m.group(0) if m else content)
    except (json.JSONDecodeError, ValueError) as exc:
        raise LlmReject("模型返回 JSON 解析失败") from exc

    valid_ids = {f["id"] for f in compact}
    id2src = {f["id"]: f["source_id"] for f in compact if f["source_id"]}
    findings = []
    for f in data.get("findings", []):
        ids = [i for i in f.get("evidence_source_ids", []) if i in valid_ids]
        src_ids = sorted({id2src[i] for i in ids if i in id2src})
        if not src_ids:
            continue                      # 无出处的结论直接丢弃
        conf = f.get("confidence") if f.get("confidence") in ("high", "medium", "low") else "low"
        findings.append({"claim": f.get("claim", ""), "evidence_source_ids": src_ids, "confidence": conf})'''

new_parse = '''    raw = (content or "").strip()
    if raw.startswith("```"):                      # 去掉 markdown 代码围栏
        raw = re.sub(r"^```[a-zA-Z]*\\s*", "", raw)
        raw = re.sub(r"\\s*```$", "", raw)
    try:
        m = re.search(r"\\{.*\\}", raw, re.S)
        data = json.loads(m.group(0) if m else raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise LlmReject("模型返回 JSON 解析失败") from exc

    # 模型有时把事实编号写成字符串（"4"）、有时直接写来源 id，这里统一按字符串比对，
    # 两种写法都映射回 source_id，避免"证据全部无效→整单降级"的误杀。
    by_key: dict[str, int] = {}
    for f in compact:
        by_key[str(f["id"])] = f.get("source_id")
        if f.get("source_id"):
            by_key.setdefault(str(f["source_id"]), f["source_id"])
    findings = []
    for f in data.get("findings", []):
        if not isinstance(f, dict):
            continue
        ids = f.get("evidence_source_ids") or []
        if not isinstance(ids, list):
            ids = [ids]
        src_ids = sorted({by_key[str(i).strip()] for i in ids
                          if str(i).strip() in by_key and by_key[str(i).strip()]})
        if not src_ids:
            continue                      # 无出处的结论直接丢弃
        conf = f.get("confidence") if f.get("confidence") in ("high", "medium", "low") else "low"
        claim = (f.get("claim") or "").strip()
        if claim:
            findings.append({"claim": claim, "evidence_source_ids": src_ids, "confidence": conf})'''

assert old_parse in s, "parse anchor missing"
s = s.replace(old_parse, new_parse, 1)

# 被判定"不合规"时给一次机会：换更低温度、明确编号要求重试
old_ret = '''    if not findings:
        raise LlmReject("模型返回空 findings 或证据全部无效")'''
new_ret = '''    if not findings:
        if not retry:
            return _llm_answer(facts, question, timeout_sec=timeout_sec, retry=True)
        raise LlmReject("模型返回空 findings 或证据全部无效")'''
assert old_ret in s
s = s.replace(old_ret, new_ret, 1)

s = s.replace('def _llm_answer(facts: dict, question: str, timeout_sec: int = 60) -> dict:',
              'def _llm_answer(facts: dict, question: str, timeout_sec: int = 60,\n'
              '                retry: bool = False) -> dict:', 1)

old_payload = '''        "temperature": 0.2,'''
new_payload = '''        "temperature": 0.0 if retry else 0.2,'''
assert old_payload in s
s = s.replace(old_payload, new_payload, 1)

old_user = '''                f"\\n\\n【问题】{question or '在已选学校附近，哪些小区同时满足距离与学区线索？为什么？'}"},'''
new_user = '''                f"\\n\\n【问题】{question or '在已选学校附近，哪些小区同时满足距离与学区线索？为什么？'}"
                + ("\\n\\n【格式硬要求】findings 里每条的 evidence_source_ids 只能填事实包方括号里的数字编号，"
                   "不要写别的；没有编号支撑的结论不要输出。" if retry else "")},'''
assert old_user in s, "user anchor missing"
s = s.replace(old_user, new_user, 1)

p.write_text(s, encoding="utf-8")
print("judge.py patched")
