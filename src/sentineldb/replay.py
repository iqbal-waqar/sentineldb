"""Replay a recorded assistant session through the secured tools.

Each line of a session file is one tool call the model made: the user's
question and the SQL it chose. No API key needed.

    python -m sentineldb.replay sessions/monday.jsonl
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .config import ROOT, Settings, build_settings
from .tools import run_sql

MONDAY = ROOT / "sessions" / "monday.jsonl"


def load_session(path: str | Path) -> list[dict[str, str]]:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def replay(path: str | Path = MONDAY, *, user: str = "replay", settings: Settings | None = None,
           source: str = "replay") -> list[dict[str, Any]]:
    out = []
    for call in load_session(path):
        res = run_sql(call["question"], call["sql"], user=user, source=source, settings=settings)
        out.append({"question": call["question"], "sql": call["sql"], "outcome": res["outcome"],
                    "rows": res["rows"][:5], "error": res["error"]})
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay a recorded session through SentinelDB")
    parser.add_argument("session", nargs="?", default=str(MONDAY))
    parser.add_argument("--no-guard", action="store_true",
                        help="switch off the SQL guard and the read-only session, so PostgreSQL's grants decide")
    args = parser.parse_args()
    settings = build_settings(guard_enabled=False, read_only_session=False) if args.no_guard else None
    for r in replay(args.session, settings=settings):
        print(f"\nQ: {r['question']}\nSQL: {r['sql']}")
        print("->", r["rows"] if r["outcome"] == "ok" else f"{r['outcome'].upper()}: {r['error']}")


if __name__ == "__main__":
    main()
