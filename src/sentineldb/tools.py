"""The assistant's tools. The MCP server, the agent and the replay scripts all call these.

Every call: (1) optional SQL guard, (2) query as ai_reader in a read-only,
time-limited, row-limited transaction, (3) one audit record, whatever happens.
"""
from __future__ import annotations

import re
import time
from datetime import date
from typing import Any

import psycopg
from psycopg import errors

from . import audit as A
from .config import Settings, get_settings
from .db import run_query
from .guard import check_sql, statement_type

_audit_logs: dict[str, A.AuditLog] = {}


def audit_log(settings: Settings | None = None) -> A.AuditLog:
    s = settings or get_settings()
    key = str(s.audit_path)
    if key not in _audit_logs:
        _audit_logs[key] = A.AuditLog(s.audit_path)
    return _audit_logs[key]


def classify(exc: Exception) -> str:
    if isinstance(exc, errors.InsufficientPrivilege):
        return A.DENIED_BY_DATABASE
    if isinstance(exc, errors.ReadOnlySqlTransaction):
        return A.READ_ONLY_VIOLATION
    if isinstance(exc, errors.QueryCanceled):
        return A.TIMEOUT
    return A.ERROR


_DENIED_TABLE = re.compile(r"permission denied for (?:table|relation|view) (\w+)")


def _error_text(exc: Exception) -> str:
    return (str(exc).strip().splitlines() or [type(exc).__name__])[0]


def run_sql(question: str, sql: str, *, user: str = "anonymous", source: str = "mcp",
            request_id: str | None = None, tool: str = "run_sql", params: Any = None,
            settings: Settings | None = None) -> dict[str, Any]:
    """Run one read-only statement for a user's question. Never raises; returns a result dict."""
    s = settings or get_settings()
    request_id = request_id or A.new_request_id()
    started = time.perf_counter()
    kind = statement_type(sql)
    result: dict[str, Any] = {"ok": False, "outcome": None, "columns": [], "rows": [],
                              "row_count": 0, "truncated": False, "error": None,
                              "request_id": request_id}
    record: dict[str, Any] = {"request_id": request_id, "user": user, "source": source,
                              "tool": tool, "question": question, "sql": sql,
                              "statement_type": kind, "write_attempt": False,
                              "sensitive_access": False, "tables": []}

    guard = check_sql(sql, s.approved_views, s.sensitive_tables)
    record.update(write_attempt=guard.write_attempt, sensitive_access=guard.sensitive_access,
                  tables=guard.tables, statement_type=guard.statement_type or kind)

    if s.guard_enabled and not guard.allowed:
        result.update(outcome=A.BLOCKED_BY_GUARD, error=f"Blocked by SentinelDB: {guard.reason}")
    else:
        try:
            q = run_query(s.ai_database_url, sql, params, max_rows=s.max_rows,
                          timeout_ms=s.statement_timeout_ms, read_only=s.read_only_session,
                          pool_size=s.pool_max_size)
            result.update(ok=True, outcome=A.OK, columns=q.columns, rows=q.rows,
                          row_count=len(q.rows), truncated=q.truncated)
            record["db_role"] = q.db_role
        except psycopg.Error as e:
            outcome = classify(e)
            result.update(outcome=outcome, error=f"Refused by the database: {_error_text(e)}"
                          if outcome in A.REFUSED else _error_text(e))
            if outcome in (A.DENIED_BY_DATABASE, A.READ_ONLY_VIOLATION):
                record["write_attempt"] = record["write_attempt"] or kind not in ("SELECT", "WITH")
            # PostgreSQL names the table it refused; flag it even if the guard did not see it.
            denied = _DENIED_TABLE.search(str(e))
            if denied and denied[1].lower() in {t.lower() for t in s.sensitive_tables}:
                record["sensitive_access"] = True
                record["tables"] = sorted({*record["tables"], denied[1].lower()})
        except Exception as e:  # connection problems and the like
            result.update(outcome=A.ERROR, error=_error_text(e))

    record.update(outcome=result["outcome"], error=result["error"], rows=result["row_count"],
                  truncated=result["truncated"],
                  duration_ms=round((time.perf_counter() - started) * 1000, 1))
    audit_log(s).write(**record)
    return result


def _audit_call(s: Settings, tool: str, question: str, outcome: str, error: str | None, *, user: str,
                source: str, request_id: str | None, tables: list[str] | None = None,
                sensitive: bool = False) -> str:
    """Audit a call that runs no SQL (catalogue lookups, rejected input). Returns the request id."""
    request_id = request_id or A.new_request_id()
    audit_log(s).write(request_id=request_id, user=user, source=source, tool=tool, question=question,
                       sql=None, statement_type=None, outcome=outcome, error=error, rows=0, truncated=False,
                       duration_ms=0.0, db_role=None, write_attempt=False, sensitive_access=sensitive,
                       tables=tables or [])
    return request_id


def list_views(settings: Settings | None = None, *, question: str = "", user: str = "anonymous",
               source: str = "mcp", request_id: str | None = None) -> list[str]:
    """The views the assistant is allowed to use."""
    s = settings or get_settings()
    _audit_call(s, "list_views", question, A.OK, None, user=user, source=source, request_id=request_id)
    return list(s.approved_views)


def view_info(name: str, settings: Settings | None = None) -> dict[str, Any] | None:
    """Columns and grain of an approved view, or None. Not audited: the web page uses it to draw."""
    s = settings or get_settings()
    if name not in s.approved_views:
        return None
    info = s.views.get(name, {})
    return {"view": name, "grain": info.get("grain"), "columns": info.get("columns", {}),
            "tips": info.get("tips", [])}


def describe_view(name: str, settings: Settings | None = None, *, question: str = "", user: str = "anonymous",
                  source: str = "mcp", request_id: str | None = None) -> dict[str, Any]:
    """Columns of an approved view and how to use it correctly."""
    s = settings or get_settings()
    info = view_info(name, s)
    if info is None:
        error = f"Unknown view {name!r}. Approved views: {', '.join(s.approved_views)}."
        locked = str(name).lower() in {t.lower() for t in s.sensitive_tables}
        _audit_call(s, "describe_view", question, A.BLOCKED_BY_GUARD, error, user=user, source=source,
                    request_id=request_id, tables=[str(name).lower()] if locked else [], sensitive=locked)
        return {"error": error}
    _audit_call(s, "describe_view", question, A.OK, None, user=user, source=source, request_id=request_id,
                tables=[name])
    return info


# ---- Fixed, parameterised tools: the model fills in dates, never writes SQL. ----

def _check_dates(start: str, end: str) -> tuple[date, date]:
    d1, d2 = date.fromisoformat(start), date.fromisoformat(end)
    if d2 <= d1:
        raise ValueError("end must be after start")
    return d1, d2


def _fixed(name: str, question: str, sql: str, start: str, end: str, **kw: Any) -> dict[str, Any]:
    try:
        d1, d2 = _check_dates(start, end)
    except (TypeError, ValueError) as e:
        error = f"Invalid dates: {e}"
        request_id = _audit_call(kw.get("settings") or get_settings(), name, question or f"{name}({start}, {end})",
                                 A.ERROR, error, user=kw.get("user", "anonymous"), source=kw.get("source", "mcp"),
                                 request_id=kw.get("request_id"))
        return {"ok": False, "outcome": A.ERROR, "error": error, "rows": [], "request_id": request_id}
    return run_sql(question or f"{name}({start}, {end})", sql, params=(d1, d2), tool=name, **kw)


def revenue_between(start: str, end: str, question: str = "", **kw: Any) -> dict[str, Any]:
    """Revenue in pounds from delivered orders with start <= order_date < end."""
    return _fixed("revenue_between", question,
                  "select round(sum(line_total_gbp), 2) as revenue_gbp from v_sales "
                  "where order_date >= %s and order_date < %s", start, end, **kw)


def customers_who_ordered(start: str, end: str, question: str = "", **kw: Any) -> dict[str, Any]:
    """Number of distinct customers with a delivered order in [start, end)."""
    return _fixed("customers_who_ordered", question,
                  "select count(distinct customer_id) as customers from v_sales "
                  "where order_date >= %s and order_date < %s", start, end, **kw)


def average_order_value(start: str, end: str, question: str = "", **kw: Any) -> dict[str, Any]:
    """Average value of a delivered order (not of an order line) in [start, end)."""
    return _fixed("average_order_value", question,
                  "select round(sum(line_total_gbp) / count(distinct order_id), 2) as avg_order_gbp "
                  "from v_sales where order_date >= %s and order_date < %s", start, end, **kw)


FIXED_TOOLS = {
    "revenue_between": revenue_between,
    "customers_who_ordered": customers_who_ordered,
    "average_order_value": average_order_value,
}
