"""Settings: config/config.yaml for behaviour, environment variables for secrets.

Environment variables (see .env.example):
    AI_DATABASE_URL        connection used by the assistant's tools (role ai_reader)
    APP_DATABASE_URL       web app users and integrity counts (role sentinel_app)
    SENTINEL_CONFIG        path to an alternative config.yaml
    AUDIT_LOG_PATH         overrides audit.path
    OPENAI_API_KEY, OPENAI_MODEL
    LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST
    MCP_URL                if set, the agent calls tools on this MCP server over HTTP
    MCP_TOKEN              shared secret for the MCP server over HTTP (sent as a bearer token)
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=False)

DEFAULT_AI_URL = "postgresql://ai_reader:ai_reader_change_me@localhost:55433/erp"
DEFAULT_APP_URL = "postgresql://sentinel_app:sentinel_app_change_me@localhost:55433/erp"


@dataclass
class Settings:
    ai_database_url: str
    app_database_url: str
    approved_views: list[str]
    sensitive_tables: list[str]
    max_rows: int
    statement_timeout_ms: int
    pool_max_size: int
    guard_enabled: bool
    read_only_session: bool
    audit_path: Path
    model: str
    max_steps: int
    temperature: float
    views: dict[str, Any] = field(default_factory=dict)
    openai_api_key: str | None = None
    mcp_url: str | None = None
    mcp_token: str | None = None
    langfuse_enabled: bool = False


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path) as f:
        return yaml.safe_load(f) or {}


def build_settings(config_path: str | Path | None = None, **overrides: Any) -> Settings:
    path = Path(config_path or os.environ.get("SENTINEL_CONFIG") or ROOT / "config" / "config.yaml")
    cfg = _load_yaml(path)
    db, limits, guard = cfg.get("database", {}), cfg.get("limits", {}), cfg.get("guard", {})
    agent, audit = cfg.get("agent", {}), cfg.get("audit", {})

    audit_path = Path(os.environ.get("AUDIT_LOG_PATH") or audit.get("path", "logs/audit.jsonl"))
    if not audit_path.is_absolute():
        audit_path = ROOT / audit_path

    settings = Settings(
        ai_database_url=os.environ.get("AI_DATABASE_URL", DEFAULT_AI_URL),
        app_database_url=os.environ.get("APP_DATABASE_URL", DEFAULT_APP_URL),
        approved_views=list(db.get("approved_views", ["v_sales", "v_customers", "v_products"])),
        sensitive_tables=list(db.get("sensitive_tables", [])),
        max_rows=int(limits.get("max_rows", 200)),
        statement_timeout_ms=int(limits.get("statement_timeout_ms", 5000)),
        pool_max_size=int(limits.get("pool_max_size", 10)),
        guard_enabled=bool(guard.get("enabled", True)),
        read_only_session=bool(guard.get("read_only_session", True)),
        audit_path=audit_path,
        model=os.environ.get("OPENAI_MODEL") or agent.get("model", "gpt-4o-mini"),
        max_steps=int(agent.get("max_steps", 6)),
        temperature=float(agent.get("temperature", 0)),
        views=cfg.get("views", {}),
        openai_api_key=os.environ.get("OPENAI_API_KEY") or None,
        mcp_url=os.environ.get("MCP_URL") or None,
        mcp_token=os.environ.get("MCP_TOKEN") or None,
        langfuse_enabled=bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")),
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings()


def reset_settings() -> None:
    """Forget cached settings (used by tests after changing the environment)."""
    get_settings.cache_clear()
