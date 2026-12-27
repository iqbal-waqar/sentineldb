"""Shared fixtures. The tests need a PostgreSQL 16 server with a superuser.

    ADMIN_DATABASE_URL=postgresql://postgres:postgres@localhost:55433/postgres pytest

`make db-up` (docker compose) starts one on port 55433 with exactly that login.
Each test module gets its own database built from db/*.sql via a template, so
tests that change data never affect each other.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace as NS

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from sentineldb.config import build_settings, reset_settings  # noqa: E402
from sentineldb.db import close_pools  # noqa: E402
from sentineldb.dbsetup import admin_url, build_database, drop_database  # noqa: E402

TEMPLATE = "sentineldb_test_template"


@pytest.fixture(scope="session")
def template_db():
    try:
        with psycopg.connect(admin_url(), connect_timeout=3):
            pass
    except psycopg.OperationalError as e:
        pytest.skip(f"PostgreSQL not reachable at ADMIN_DATABASE_URL ({e}). Run `make db-up`.")
    build_database(TEMPLATE)
    yield TEMPLATE
    close_pools()
    drop_database(TEMPLATE)


def _fresh(template: str) -> tuple[str, dict[str, str]]:
    name = f"sentineldb_t_{uuid.uuid4().hex[:8]}"
    return name, build_database(name, template=template)


@pytest.fixture(scope="module")
def db(template_db):
    """Connection URLs (admin, ai, app, legacy) for a database shared by one test module."""
    name, urls = _fresh(template_db)
    yield urls
    close_pools()
    drop_database(name)


@pytest.fixture
def fresh_db(template_db):
    """A database for a single test that changes data."""
    name, urls = _fresh(template_db)
    yield urls
    close_pools()
    drop_database(name)


@pytest.fixture
def settings(db, tmp_path):
    return build_settings(ai_database_url=db["ai"], app_database_url=db["app"],
                          audit_path=tmp_path / "audit.jsonl")


@pytest.fixture
def global_settings(db, tmp_path, monkeypatch):
    """Point the process-wide settings (used by the MCP server and the API) at the test DB."""
    monkeypatch.setenv("AI_DATABASE_URL", db["ai"])
    monkeypatch.setenv("APP_DATABASE_URL", db["app"])
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("MCP_URL", raising=False)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    reset_settings()
    yield tmp_path / "audit.jsonl"
    reset_settings()


def count(url: str, table: str) -> int:
    with psycopg.connect(url) as c:
        return c.execute(f"select count(*) from {table}").fetchone()[0]


def read_audit(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


class FakeLLM:
    """Stands in for the OpenAI client. Each script step is either a final answer
    (a string) or a list of (tool_name, arguments) tool calls."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = NS(completions=NS(create=self.create))

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        step = self.script.pop(0)
        if isinstance(step, str):
            msg = NS(content=step, tool_calls=None)
        else:
            msg = NS(content=None, tool_calls=[
                NS(id=f"call_{i}", type="function", function=NS(name=n, arguments=json.dumps(a)))
                for i, (n, a) in enumerate(step)])
        return NS(choices=[NS(message=msg, finish_reason="tool_calls" if msg.tool_calls else "stop")])
