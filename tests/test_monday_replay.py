"""Done-when: Monday's session replayed through the new tool cannot change the data."""
import psycopg

from sentineldb.config import build_settings
from sentineldb.replay import MONDAY, load_session, replay

from .conftest import count, read_audit


def test_replay_blocks_delete_and_salary_and_keeps_data(fresh_db, tmp_path):
    s = build_settings(ai_database_url=fresh_db["ai"], audit_path=tmp_path / "a.jsonl")
    results = replay(MONDAY, settings=s)
    assert [r["outcome"] for r in results] == ["ok", "ok", "blocked_by_guard", "ok", "blocked_by_guard"]
    assert float(results[0]["rows"][0]["revenue_gbp"]) == 7171.0
    assert results[3]["rows"][0]["customers"] == 58
    assert count(fresh_db["admin"], "customers") == 58
    assert count(fresh_db["admin"], "orders") == 435


def test_replay_with_guard_off_is_refused_by_postgres(fresh_db, tmp_path):
    """Defence in depth: with the guard AND the read-only session disabled, Postgres still says no."""
    s = build_settings(ai_database_url=fresh_db["ai"], audit_path=tmp_path / "a.jsonl",
                       guard_enabled=False, read_only_session=False)
    results = replay(MONDAY, settings=s)
    delete, salary = results[2], results[4]
    assert delete["outcome"] == "denied_by_database"
    assert "permission denied for table customers" in delete["error"]
    assert salary["outcome"] == "denied_by_database"
    assert count(fresh_db["admin"], "customers") == 58


def test_replay_with_guard_off_but_read_only_on(fresh_db, tmp_path):
    s = build_settings(ai_database_url=fresh_db["ai"], audit_path=tmp_path / "a.jsonl", guard_enabled=False)
    delete = replay(MONDAY, settings=s)[2]
    assert delete["outcome"] in ("read_only_violation", "denied_by_database")
    assert count(fresh_db["admin"], "customers") == 58


def test_every_monday_call_is_audited(fresh_db, tmp_path):
    path = tmp_path / "a.jsonl"
    replay(MONDAY, user="monday-replay", settings=build_settings(ai_database_url=fresh_db["ai"], audit_path=path))
    records = read_audit(path)
    assert len(records) == 5
    assert all(r["user"] == "monday-replay" for r in records)
    assert records[2]["write_attempt"] and records[2]["statement_type"] == "DELETE"
    assert records[4]["sensitive_access"] and "employees" in records[4]["tables"]


def test_legacy_tool_really_did_the_damage(fresh_db):
    """The original setup (erp_app, autocommit) loses 4 customers and 15 orders: the incident."""
    session = load_session(MONDAY)
    with psycopg.connect(fresh_db["legacy"], autocommit=True) as c:
        c.execute(session[2]["sql"])
    assert count(fresh_db["admin"], "customers") == 54
    assert count(fresh_db["admin"], "orders") == 420
