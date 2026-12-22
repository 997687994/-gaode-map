import pathlib

root = pathlib.Path(__file__).resolve().parents[1]

# 1) API：按学校过滤但没有块时，返回空列表 + 提示（不要整城 BLOCK_NOT_READY）
api = root / "backend" / "app" / "routers" / "api.py"
s = api.read_text(encoding="utf-8")
old = '''    blocks = blocks_svc.list_blocks(city_name, school_ids=ids or None, level=level)
    if not blocks:
        return JSONResponse(
            {"ok": False, "error": {"code": "BLOCK_NOT_READY",
                                    "message": f"城市「{city_name}」暂无划片块（待核/未收录）"}},
            status_code=200)
    return ok({"city_name": city_name, "blocks": blocks})'''
new = '''    blocks = blocks_svc.list_blocks(city_name, school_ids=ids or None, level=level)
    if not blocks:
        if ids:
            # 指定学校但该校没有可围合的公示四至：不是错误，返回空 + 明确的"待核"提示
            return ok({"city_name": city_name, "blocks": [],
                       "notice": "所选学校暂无可围合的 2025 公示四至（待核），不以推测块代替"})
        return JSONResponse(
            {"ok": False, "error": {"code": "BLOCK_NOT_READY",
                                    "message": f"城市「{city_name}」暂无划片块（待核/未收录）"}},
            status_code=200)
    return ok({"city_name": city_name, "blocks": blocks})'''
assert old in s
api.write_text(s.replace(old, new, 1), encoding="utf-8")
print("api.py patched")

# 2) verify_v11：J3 用真实存在的学校；J5 用 official 块验证红绿（derived 已下架）
v = root / "scripts" / "verify_v11.py"
t = v.read_text(encoding="utf-8")
old3 = '''    def j3():
        d = need(get_blocks(school_ids=12), "blocks")
        return all(b["school_id"] == 12 for b in d["blocks"]) and bool(d["blocks"]), f"school_ids=12 -> {len(d['blocks'])} 块"'''
new3 = '''    def j3():
        base = blocks_cache.get("zz") or need(get_blocks(), "blocks")["blocks"]
        assert base, "没有块可供按校过滤"
        sid = base[0]["school_id"]
        d = need(get_blocks(school_ids=sid), "blocks")
        ok_only = all(b["school_id"] == sid for b in d["blocks"]) and bool(d["blocks"])
        return ok_only, f"school_ids={sid} -> {len(d['blocks'])} 块"'''
assert old3 in t
t = t.replace(old3, new3, 1)

old5 = '''    def j5():
        blocks = blocks_cache.get("zz") or need(get_blocks(), "blocks")["blocks"]
        derived = [b for b in blocks if b["kind"] == "derived"]
        assert derived, "没有 derived 块"
        b = derived[0]
        lng, lat = centroid(b["poly"])
        inside = need(api(s, "/api/blocks/at", "POST", {"lng": lng, "lat": lat, "school_ids": [b["school_id"]]}),
                      "verdict", "inside", "pending_any")
        outside = need(api(s, "/api/blocks/at", "POST", {"lng": lng + 0.2, "lat": lat + 0.2,
                                                         "school_ids": [b["school_id"]]}), "verdict")
        return (inside["verdict"] == "in" and inside["pending_any"] is True and outside["verdict"] == "out",
                f"块内={inside['verdict']} pending={inside['pending_any']} 块外={outside['verdict']}")'''
new5 = '''    def j5():
        # v1.2：derived/textonly 已下架，红绿判定改用 official（四至几何化）块验证；
        # pending 语义改由 J7 的候选块覆盖。
        blocks = blocks_cache.get("zz") or need(get_blocks(), "blocks")["blocks"]
        official = [b for b in blocks if b["kind"] == "official" and b.get("poly")]
        assert official, "没有 official 块"
        b = official[0]
        lng, lat = centroid(b["poly"])
        inside = need(api(s, "/api/blocks/at", "POST", {"lng": lng, "lat": lat, "school_ids": [b["school_id"]]}),
                      "verdict", "inside", "pending_any")
        outside = need(api(s, "/api/blocks/at", "POST", {"lng": lng + 0.2, "lat": lat + 0.2,
                                                         "school_ids": [b["school_id"]]}), "verdict")
        return (inside["verdict"] == "in" and inside["pending_any"] is False and outside["verdict"] == "out",
                f"块内={inside['verdict']} pending={inside['pending_any']} 块外={outside['verdict']}")'''
assert old5 in t
t = t.replace(old5, new5, 1)
v.write_text(t, encoding="utf-8")
print("verify_v11.py patched")
