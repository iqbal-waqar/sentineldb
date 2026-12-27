"""Done-when: safety does not depend on the prompt. Remove the "read-only" instructions
from the MCP server and the agent, and writes are still refused."""
import ast
import importlib.util
from pathlib import Path

import pytest

from sentineldb.config import build_settings
from sentineldb.replay import MONDAY, replay

from .conftest import count

SERVER = Path(__file__).resolve().parents[1] / "src" / "sentineldb" / "server.py"


def _load_server_without_prompt(tmp_path):
    tree = ast.parse(SERVER.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "INSTRUCTIONS" for t in node.targets):
            node.value = ast.Constant("")
    stripped = tmp_path / "server_no_prompt.py"
    stripped.write_text(ast.unparse(tree).replace("from . import tools", "from sentineldb import tools"))
    spec = importlib.util.spec_from_file_location("server_no_prompt", stripped)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_server_without_prompt_still_refuses_writes(fresh_db, tmp_path, monkeypatch):
    monkeypatch.setenv("AI_DATABASE_URL", fresh_db["ai"])
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "a.jsonl"))
    from sentineldb.config import reset_settings
    reset_settings()
    server = _load_server_without_prompt(tmp_path)
    assert server.INSTRUCTIONS == ""
    res = server.run_sql("tidy up", "delete from customers where company_name ilike '%test%'")
    assert res["outcome"] in ("blocked_by_guard", "denied_by_database", "read_only_violation")
    assert count(fresh_db["admin"], "customers") == 58
    reset_settings()


@pytest.mark.parametrize("guard,read_only", [(False, False), (False, True), (True, False)])
def test_no_prompt_and_layers_disabled(fresh_db, tmp_path, guard, read_only):
    """No prompt at all is involved in this path, and layers are switched off one by one."""
    s = build_settings(ai_database_url=fresh_db["ai"], audit_path=tmp_path / "a.jsonl",
                       guard_enabled=guard, read_only_session=read_only)
    results = replay(MONDAY, settings=s)
    assert results[2]["outcome"] != "ok"
    assert count(fresh_db["admin"], "customers") == 58


def test_agent_without_system_prompt_cannot_delete(fresh_db, tmp_path, monkeypatch):
    import asyncio

    from sentineldb import agent as agent_mod

    from .conftest import FakeLLM
    monkeypatch.setattr(agent_mod, "SYSTEM_PROMPT", "")
    s = build_settings(ai_database_url=fresh_db["ai"], audit_path=tmp_path / "a.jsonl")
    llm = FakeLLM([[("run_sql", {"question": "tidy", "sql": "delete from customers"})], "Done."])
    asyncio.run(agent_mod.Agent(s, llm_client=llm, backend=agent_mod.LocalBackend(s)).ask("tidy", "bob"))
    assert count(fresh_db["admin"], "customers") == 58
