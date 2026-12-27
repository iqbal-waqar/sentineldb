"""Database access as the assistant's role (ai_reader), through a connection pool.

Every query runs in its own transaction, opened READ ONLY when the setting is on,
with a per-statement timeout, and returns at most max_rows rows.
"""
from __future__ import annotations

import atexit
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool

_pools: dict[str, ConnectionPool] = {}
_lock = threading.Lock()


@dataclass
class QueryResult:
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    db_role: str | None = None


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, (bytes, memoryview)):
        return bytes(value).hex()
    return value


def get_pool(url: str, max_size: int = 10) -> ConnectionPool:
    with _lock:
        pool = _pools.get(url)
        if pool is None or pool.closed:
            pool = ConnectionPool(url, min_size=1, max_size=max_size, open=True,
                                  kwargs={"application_name": "sentineldb"}, timeout=10)
            _pools[url] = pool
        return pool


def close_pools() -> None:
    with _lock:
        for pool in _pools.values():
            pool.close()
        _pools.clear()


def run_query(url: str, sql: str, params: Any = None, *, max_rows: int = 200,
              timeout_ms: int = 5000, read_only: bool = True, pool_size: int = 10) -> QueryResult:
    """Run one statement. Raises psycopg errors unchanged; the caller classifies them."""
    pool = get_pool(url, pool_size)
    with pool.connection() as conn:
        conn.read_only = read_only
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("select set_config('statement_timeout', %s, true), current_user",
                            (str(int(timeout_ms)),))
                role = cur.fetchone()[1]
                cur.execute(sql, params)
                if cur.description is None:
                    return QueryResult(db_role=role, rows=[{"rows_affected": cur.rowcount}],
                                       columns=["rows_affected"])
                cols = [c.name for c in cur.description]
                fetched = cur.fetchmany(max_rows + 1)
                truncated = len(fetched) > max_rows
                rows = [{c: jsonable(v) for c, v in zip(cols, r, strict=True)} for r in fetched[:max_rows]]
                return QueryResult(cols, rows, truncated, role)


atexit.register(close_pools)


def connect(url: str, **kwargs: Any) -> psycopg.Connection:
    return psycopg.connect(url, **kwargs)
