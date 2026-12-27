"""Layer 5: the audit log.

Every query is written as one JSON line, whatever the outcome, and so is every question
the model answered (or refused) without running one. Grafana Alloy
ships the file to Loki; the weekly report and the web interface read it back.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

FIELDS = ("timestamp", "request_id", "user", "source", "tool", "question", "sql",
          "statement_type", "outcome", "error", "rows", "truncated", "duration_ms",
          "db_role", "write_attempt", "sensitive_access", "tables")

# Outcomes a record can have.
OK = "ok"
BLOCKED_BY_GUARD = "blocked_by_guard"
DENIED_BY_DATABASE = "denied_by_database"       # permission denied (the grants)
READ_ONLY_VIOLATION = "read_only_violation"     # refused by the read-only session
TIMEOUT = "timeout"
ERROR = "error"
NO_DATABASE = "answered_without_database"       # the model replied without running a query
REFUSED = (BLOCKED_BY_GUARD, DENIED_BY_DATABASE, READ_ONLY_VIOLATION)


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def write(self, **record: Any) -> dict[str, Any]:
        entry = {key: record.get(key) for key in FIELDS}
        entry["timestamp"] = record.get("timestamp") or now_iso()
        entry.update({k: v for k, v in record.items() if k not in entry})
        line = json.dumps(entry, default=str, ensure_ascii=False)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        return entry

    def read(self) -> list[dict[str, Any]]:
        return list(read_records(self.path))


def read_records(path: str | Path) -> Iterable[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # a half-written line must not break the reader
    return out
