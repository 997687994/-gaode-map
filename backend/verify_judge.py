# -*- coding: utf-8 -*-
"""验收脚本：/api/ai/judge 降级/超时保护 + /api/blocks/{school_id} 详情。

用法：cd backend && py -3 verify_judge.py
- 正常用例打已在 127.0.0.1:8000 运行的后端；
- 无 Key / 超时用例临时起 8001 / 8002 两个 uvicorn 子进程，测完即杀；
- 超时用例挂一个"只 accept 不回包"的本地 socket 制造 read timeout。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time

import requests

BASE = "http://127.0.0.1:8000"
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))


def _spawn(port: int, env_overrides: dict[str, str]) -> subprocess.Popen:
    env = dict(os.environ)
    env.update(env_overrides)
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
        cwd=BACKEND_DIR, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_up(port: int, timeout: float = 15.0) -> None:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        try:
            requests.get(f"http://127.0.0.1:{port}/api/health", timeout=2)
            return
        except requests.RequestException:
            time.sleep(0.5)
    raise RuntimeError(f"端口 {port} 未在 {timeout}s 内就绪")


class HangSocket(threading.Thread):
    """只 accept、不回包，制造模型 read timeout。"""

    def __init__(self, port: int):
        super().__init__(daemon=True)
        self.port = port
        self._stop = threading.Event()
        self._srv: socket.socket | None = None
        self._conns: list[socket.socket] = []

    def run(self) -> None:
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", self.port))
        self._srv.listen(5)
        self._srv.settimeout(1.0)
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.settimeout(1.0)
            self._conns.append(conn)
            # 保持连接但永不回包，等客户端 read timeout（timeout_sec）兜底
            while not self._stop.is_set():
                try:
                    conn.recv(1024)
                except socket.timeout:
                    continue
                except OSError:
                    break

    def stop(self) -> None:
        self._stop.set()
        for c in self._conns:
            try:
                c.close()
            except OSError:
                pass
        if self._srv:
            self._srv.close()


def post_judge(base: str, payload: dict) -> tuple[int, dict, float]:
    t0 = time.perf_counter()
    r = requests.post(f"{base}/api/ai/judge", json=payload, timeout=90)
    elapsed = time.perf_counter() - t0
    return r.status_code, r.json(), elapsed


def main() -> None:
    judge_payload = {"city_id": 1, "school_ids": [3],
                     "question": "纬五路第一小学附近哪些小区同时满足距离与学区线索？",
                     "net": True, "timeout_sec": 60}

    # 1) 正常用例 ----------------------------------------------------------
    print("=" * 70)
    print("[1] 正常用例 → POST /api/ai/judge（8000）")
    status, body, elapsed = post_judge(BASE, judge_payload)
    d = body.get("data", {})
    findings = d.get("findings", [])
    print(f"HTTP {status}  耗时 {elapsed:.1f}s  degraded={d.get('degraded')}")
    print("summary:", (d.get("summary") or "")[:120])
    print("findings 条数:", len(findings))
    for f in findings[:3]:
        print("  -", json.dumps(f, ensure_ascii=False))
    print("notice:", d.get("notice"))
    assert status == 200 and d.get("summary"), "正常用例必须返回非空 summary"
    for f in findings:
        assert "evidence_source_ids" in f, "每条 finding 必须带 evidence_source_ids"

    # 2) 无 Key 模拟 -------------------------------------------------------
    print("=" * 70)
    print("[2] 无 Key 模拟 → 临时 8001（LLM_API_KEY 置空）")
    p1 = _spawn(8001, {"LLM_API_KEY": ""})
    try:
        wait_up(8001)
        status, body, elapsed = post_judge("http://127.0.0.1:8001", judge_payload)
        d = body.get("data", {})
        print(f"HTTP {status}  耗时 {elapsed:.1f}s  degraded={d.get('degraded')}")
        print("summary:", (d.get("summary") or "")[:120])
        print("notice:", d.get("notice"))
        assert status == 200 and d.get("degraded") is True
        assert d.get("notice") == "未配置模型 Key，已降级为规则结论"
    finally:
        p1.terminate()
        p1.wait(timeout=5)

    # 3) 超时模拟 ----------------------------------------------------------
    print("=" * 70)
    print("[3] 超时模拟 → 临时 8002 + 本地 hang socket（timeout_sec=3）")
    hang = HangSocket(8099)
    hang.start()
    p2 = _spawn(8002, {
        "LLM_BASE_URL": "http://127.0.0.1:8099/v1",
        "LLM_API_KEY": "sk-test",
        "LLM_MODEL": "deepseek-chat",
    })
    try:
        wait_up(8002)
        payload = dict(judge_payload, timeout_sec=3)
        status, body, elapsed = post_judge("http://127.0.0.1:8002", payload)
        d = body.get("data", {})
        print(f"HTTP {status}  耗时 {elapsed:.1f}s  degraded={d.get('degraded')}")
        print("summary:", (d.get("summary") or "")[:120])
        print("notice:", d.get("notice"))
        assert status == 200 and d.get("degraded") is True
        assert d.get("notice", "").startswith("模型超时（3s）"), d.get("notice")
    finally:
        p2.terminate()
        p2.wait(timeout=5)
        hang.stop()

    # 4) 新接口：有块 / 无块 / 初中 ---------------------------------------
    print("=" * 70)
    print("[4] GET /api/blocks/{school_id}")

    for sid, label in [(41, "有 official 块"), (3, "无块待核"), (31, "初中")]:
        r = requests.get(f"{BASE}/api/blocks/{sid}", timeout=10)
        body = r.json()
        d = body.get("data", {})
        print(f"--- {label}：school_id={sid}  HTTP {r.status_code}")
        print("school:", json.dumps(d.get("school"), ensure_ascii=False))
        print("notice:", d.get("notice"))
        blk = d.get("block")
        if blk:
            poly = blk.get("poly") or []
            print("block:", json.dumps({k: v for k, v in blk.items() if k != "poly"},
                                       ensure_ascii=False))
            print(f"poly 点数={len(poly)}  首点={poly[0] if poly else None}  area_km2={blk.get('area_km2')}")
        else:
            print("block: null")

    # 交叉校验：返回 poly 与 coord.wgs84_to_gcj02 逐点一致（复用同一套转换）
    from app.services import blocks as bs
    from app.services.coord import ring_wgs84_to_gcj02
    from app import db as _db
    row = _db.one("SELECT geometry_json FROM catchment WHERE school_id=41 AND year=2025 LIMIT 1")
    raw = bs._parse_poly(row["geometry_json"])
    expect = ring_wgs84_to_gcj02(raw)
    r = requests.get(f"{BASE}/api/blocks/41", timeout=10)
    got = r.json()["data"]["block"]["poly"]
    got_round = [[round(x, 6), round(y, 6)] for x, y in got]
    assert got_round == expect, "poly 必须为 GCJ-02 且复用 coord 转换"
    print("GCJ-02 交叉校验：通过（返回 poly 与 coord.wgs84_to_gcj02 逐点一致，6 位小数）")

    print("=" * 70)
    print("全部断言通过。")


if __name__ == "__main__":
    main()
