"""Row limit and query timeout keep the assistant from overloading the database."""
from sentineldb import tools
from sentineldb.config import build_settings


def test_rows_are_capped(db, tmp_path):
    s = build_settings(ai_database_url=db["ai"], audit_path=tmp_path / "a.jsonl", max_rows=10)
    res = tools.run_sql("all lines", "select * from v_sales", user="u", settings=s)
    assert res["ok"] and res["row_count"] == 10 and res["truncated"] is True


def test_slow_query_times_out(db, tmp_path):
    s = build_settings(ai_database_url=db["ai"], audit_path=tmp_path / "a.jsonl",
                       statement_timeout_ms=300, guard_enabled=False)
    res = tools.run_sql("slow", "select pg_sleep(2) from v_products limit 1", user="u", settings=s)
    assert res["outcome"] == "timeout"


def test_cross_join_explosion_times_out(db, tmp_path):
    s = build_settings(ai_database_url=db["ai"], audit_path=tmp_path / "a.jsonl", statement_timeout_ms=300)
    sql = "select count(*) from v_sales a, v_sales b, v_sales c"
    res = tools.run_sql("huge", sql, user="u", settings=s)
    assert res["outcome"] == "timeout"
