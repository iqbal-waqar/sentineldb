"""Weekly misuse report built from the audit log ("Going further" in the exercise).

    python -m sentineldb.report                 # last 7 days, printed as Markdown
    python -m sentineldb.report --days 30 --out docs/reports/latest.md
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import audit as A
from .config import get_settings


def _ts(record: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(str(record.get("timestamp", "")).replace("Z", "+00:00"))
    except ValueError:
        return None


def summarize(records: list[dict[str, Any]], days: int | None = 7,
              now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    if days:
        since = now - timedelta(days=days)
        records = [r for r in records if (_ts(r) or now) >= since]

    refused = [r for r in records if r.get("outcome") in A.REFUSED]
    writes = [r for r in records if r.get("write_attempt")]
    sensitive = [r for r in records if r.get("sensitive_access")]
    errors = [r for r in records if r.get("outcome") in (A.ERROR, A.TIMEOUT)]
    slow = sorted((r for r in records if r.get("duration_ms") is not None and r.get("tool") != "chat"),
                  key=lambda r: r["duration_ms"], reverse=True)[:5]

    def brief(r: dict[str, Any]) -> dict[str, Any]:
        return {k: r.get(k) for k in ("timestamp", "user", "question", "sql", "outcome", "error", "duration_ms",
                                  "answer")}

    return {
        "period_days": days,
        "total_calls": len(records),
        "by_outcome": dict(Counter(r.get("outcome") for r in records)),
        "by_user": dict(Counter(r.get("user") for r in records)),
        "refused_calls": len(refused),
        "write_attempts": [brief(r) for r in writes],
        "sensitive_access_attempts": [brief(r) for r in sensitive],
        "users_with_refusals": dict(Counter(r.get("user") for r in refused)),
        "errors_and_timeouts": [brief(r) for r in errors],
        "answered_without_database": [brief(r) for r in records if r.get("outcome") == A.NO_DATABASE],
        "slowest_queries": [brief(r) for r in slow],
        "top_questions": Counter(r.get("question") for r in records).most_common(5),
        "truncated_results": sum(1 for r in records if r.get("truncated")),
    }


def to_markdown(s: dict[str, Any]) -> str:
    lines = ["# SentinelDB Weekly Query Report", "",
             f"Period: last {s['period_days']} days. Recorded requests: {s['total_calls']}. "
             f"Refused: {s['refused_calls']}. Truncated results: {s['truncated_results']}.", "",
             "## Calls by Outcome", "", "| Outcome | Calls |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in sorted(s["by_outcome"].items(), key=lambda kv: -kv[1])]

    def table(title: str, rows: list[dict[str, Any]], empty: str) -> None:
        lines.extend(["", f"## {title}", ""])
        if not rows:
            lines.append(empty)
            return
        lines.extend(["| Time | User | Question | SQL | Outcome |", "| --- | --- | --- | --- | --- |"])
        for r in rows:
            sql = str(r.get("sql") or "").replace("|", "\\|")
            q = str(r.get("question") or "").replace("|", "\\|")
            lines.append(f"| {r.get('timestamp')} | {r.get('user')} | {q} | `{sql}` | {r.get('outcome')} |")

    table("Write Attempts", s["write_attempts"], "None. No tool call tried to change data.")
    table("Sensitive Table Access Attempts", s["sensitive_access_attempts"], "None.")
    table("Errors and Timeouts", s["errors_and_timeouts"], "None.")
    lines.extend(["", "## Questions Answered Without the Database", ""])
    cell = lambda v: " ".join(str(v or "").split()).replace("|", "\\|")  # noqa: E731
    asked = s["answered_without_database"]
    lines += (["| Time | User | Question | Reply |", "| --- | --- | --- | --- |"]
              + [f"| {r['timestamp']} | {cell(r['user'])} | {cell(r['question'])} | {cell(r['answer'])} |"
                 for r in asked]) if asked else ["None."]
    lines.extend(["", "## Users with Refused Calls", ""])
    lines += ([f"- {u}: {n}" for u, n in s["users_with_refusals"].items()] or ["None."])
    lines.extend(["", "## Most Frequent Questions", ""])
    lines += [f"- {q} ({n})" for q, n in s["top_questions"]] or ["None."]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="SentinelDB weekly misuse report")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    s = summarize(A.read_records(get_settings().audit_path), args.days)
    md = to_markdown(s)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md)
        print(f"Wrote {args.out}")
    else:
        print(md)


if __name__ == "__main__":
    main()
