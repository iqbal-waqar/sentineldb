"""Done-when: every query is logged with who asked, the question, the SQL and the outcome."""
from sentineldb import tools

from .conftest import read_audit

REQUIRED = {"timestamp", "request_id", "user", "source", "tool", "question", "sql", "statement_type",
            "outcome", "error", "rows", "truncated", "duration_ms", "db_role", "write_attempt",
            "sensitive_access", "tables"}


def test_successful_query_is_logged(settings):
    tools.run_sql("How many customers?", "select count(*) as n from v_customers", user="alice", settings=settings)
    [r] = read_audit(settings.audit_path)
    assert REQUIRED <= set(r)
    assert r["user"] == "alice" and r["question"] == "How many customers?"
    assert r["outcome"] == "ok" and r["rows"] == 1 and r["db_role"] == "ai_reader"
    assert r["statement_type"] == "SELECT" and r["tables"] == ["v_customers"]


def test_blocked_and_failed_queries_are_logged(settings):
    tools.run_sql("delete", "delete from customers", user="bob", settings=settings)
    tools.run_sql("typo", "select nosuchcolumn from v_sales", user="bob", settings=settings)
    blocked, failed = read_audit(settings.audit_path)
    assert blocked["outcome"] == "blocked_by_guard" and blocked["write_attempt"] and blocked["error"]
    assert failed["outcome"] == "error" and "nosuchcolumn" in failed["error"]


def test_request_id_is_kept(settings):
    tools.run_sql("q", "select 1 from v_products limit 1", user="u", request_id="req-123", settings=settings)
    assert read_audit(settings.audit_path)[0]["request_id"] == "req-123"


def test_run_sql_never_raises(settings):
    res = tools.run_sql("q", "", user="u", settings=settings)
    assert res["ok"] is False and res["outcome"] == "blocked_by_guard"


def test_database_refusal_on_a_locked_table_is_flagged(settings):
    """Even when the guard is off and cannot see the table, PostgreSQL's refusal names it."""
    settings.guard_enabled = False
    res = tools.run_sql("q", "select table_to_xml('employees', true, false, '')", user="u", settings=settings)
    record = read_audit(settings.audit_path)[0]
    assert res["outcome"] == "denied_by_database"
    assert record["sensitive_access"] and "employees" in record["tables"]


def test_lookups_and_bad_dates_are_logged(settings):
    tools.list_views(settings, user="u")
    tools.describe_view("v_sales", settings, user="u")
    res = tools.revenue_between("2026-10-01'; drop table x; --", "2026-11-01", settings=settings, user="u")
    tools.revenue_between(None, "2026-11-01", settings=settings, user="u")
    assert [(r["tool"], r["outcome"]) for r in read_audit(settings.audit_path)] == [
        ("list_views", "ok"), ("describe_view", "ok"), ("revenue_between", "error"), ("revenue_between", "error")]
    assert res["request_id"]
