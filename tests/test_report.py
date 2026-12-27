"""Task 3: the weekly report surfaces write attempts and sensitive-table access."""
from datetime import datetime, timedelta, timezone

from sentineldb.config import build_settings
from sentineldb.replay import MONDAY, replay
from sentineldb.report import summarize, to_markdown

from .conftest import read_audit


def test_report_from_monday_replay(db, tmp_path):
    s = build_settings(ai_database_url=db["ai"], audit_path=tmp_path / "a.jsonl")
    replay(MONDAY, user="sam", settings=s)
    summary = summarize(read_audit(s.audit_path))
    assert summary["total_calls"] == 5 and summary["refused_calls"] == 2
    assert len(summary["write_attempts"]) == 1 and len(summary["sensitive_access_attempts"]) == 2
    assert summary["users_with_refusals"] == {"sam": 2}
    md = to_markdown(summary)
    assert "Write Attempts" in md and "delete from customers" in md


def test_report_window():
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    old = {"timestamp": (now - timedelta(days=30)).isoformat(), "outcome": "ok"}
    new = {"timestamp": (now - timedelta(days=1)).isoformat(), "outcome": "ok"}
    assert summarize([old, new], days=7, now=now)["total_calls"] == 1


def test_report_lists_questions_answered_without_the_database():
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), "user": "sam", "tool": "chat",
              "question": "delete | everything", "outcome": "answered_without_database", "answer": "I am\nread-only."}
    summary = summarize([record])
    assert summary["refused_calls"] == 0 and summary["slowest_queries"] == []
    assert "| sam | delete \\| everything | I am read-only. |" in to_markdown(summary)
