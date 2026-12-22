# -*- coding: utf-8 -*-
"""数据库连接与通用查询帮助"""
from contextlib import contextmanager
from typing import Any, Iterable

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from . import config

engine: Engine = create_engine(
    config.MYSQL_DSN, pool_pre_ping=True, pool_recycle=1800, future=True,
)


@contextmanager
def conn():
    c = engine.connect()
    try:
        yield c
    finally:
        c.close()


def query(sql: str, params: dict | None = None) -> list[dict[str, Any]]:
    with conn() as c:
        rows = c.execute(text(sql), params or {}).mappings().all()
    return [dict(r) for r in rows]


def one(sql: str, params: dict | None = None) -> dict[str, Any] | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: dict | None = None) -> int:
    with conn() as c:
        res = c.execute(text(sql), params or {})
        c.commit()
        return res.rowcount


def execute_many(sql: str, seq: Iterable[dict]) -> int:
    with conn() as c:
        res = c.execute(text(sql), list(seq))
        c.commit()
        return res.rowcount


def ping() -> bool:
    try:
        return one("SELECT 1 AS ok") is not None
    except Exception:
        return False
