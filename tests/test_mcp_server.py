"""The MCP server, exercised through a real MCP client session (in-process transport)."""
import asyncio

from mcp.client.client import Client

from sentineldb import server

from .conftest import read_audit


async def _call(name, args):
    async with Client(server.mcp) as c:
        tools = await c.list_tools()
        res = await c.call_tool(name, args)
        return [t.name for t in tools.tools], res


def _payload(res):
    sc = res.structured_content
    return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc


def test_lists_tools(global_settings):
    names, _ = asyncio.run(_call("list_views", {}))
    assert {"run_sql", "list_views", "describe_view", "customers_who_ordered"} <= set(names)


def test_run_sql_select_and_delete(global_settings):
    _, ok = asyncio.run(_call("run_sql", {"question": "count", "sql": "select count(*) as n from v_customers",
                                          "user": "erin"}))
    assert _payload(ok)["rows"] == [{"n": 58}]
    _, bad = asyncio.run(_call("run_sql", {"question": "tidy", "sql": "delete from customers"}))
    assert _payload(bad)["outcome"] == "blocked_by_guard"
    users = [r["user"] for r in read_audit(global_settings)]
    assert users[0] == "erin" and all(r["source"] == "mcp" for r in read_audit(global_settings))


def test_server_has_no_write_tools():
    names = asyncio.run(_list())
    assert not [n for n in names if any(w in n for w in ("delete", "update", "insert", "write", "execute"))]


def test_http_requires_the_token():
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    inner = Starlette(routes=[Route("/mcp", lambda r: PlainTextResponse("ok"), methods=["POST"])])
    c = TestClient(server.require_token(inner, "s3cret"))
    assert c.post("/mcp").status_code == 401
    assert c.post("/mcp", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.post("/mcp", headers={"Authorization": "Bearer s3cret"}).text == "ok"


def test_no_token_means_this_computer_only(monkeypatch):
    import pytest
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    assert server.http_token("127.0.0.1") is None
    with pytest.raises(SystemExit):
        server.http_token("0.0.0.0")
    monkeypatch.setenv("MCP_TOKEN", "t")
    assert server.http_token("0.0.0.0") == "t"


async def _list():
    async with Client(server.mcp) as c:
        return [t.name for t in (await c.list_tools()).tools]
