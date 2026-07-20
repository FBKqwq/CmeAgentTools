from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterator

import pymysql
from pymysql.cursors import DictCursor

from app.config import get_settings


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _serialize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _jsonable(v) for k, v in row.items()}


@contextmanager
def get_connection() -> Iterator[pymysql.Connection]:
    settings = get_settings()
    conn = pymysql.connect(
        **settings.db_config,
        cursorclass=DictCursor,
        autocommit=False,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def get_readonly_connection() -> Iterator[pymysql.Connection]:
    """创建只读知识查询连接，事务结束时始终回滚。"""
    settings = get_settings()
    conn = pymysql.connect(
        **settings.knowledge_db_config,
        cursorclass=DictCursor,
        autocommit=False,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SET SESSION TRANSACTION READ ONLY")
        yield conn
    finally:
        conn.rollback()
        conn.close()


def query_list(sql: str, params: tuple | list | dict | None = None) -> list[dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            rows = cur.fetchall()
            return [_serialize_row(dict(r)) for r in (rows or [])]


def query_list_readonly(
    sql: str,
    params: tuple | list | dict | None = None,
) -> list[dict[str, Any]]:
    with get_readonly_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            rows = cur.fetchall()
            return [_serialize_row(dict(r)) for r in (rows or [])]


def execute(sql: str, params: tuple | list | dict | None = None) -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            affected = cur.execute(sql, params or ())
            return int(affected or 0)


def execute_insert(sql: str, params: tuple | list | dict | None = None) -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            return int(cur.lastrowid or 0)
