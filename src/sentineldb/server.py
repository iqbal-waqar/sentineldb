"""SentinelDB MCP server: the secured replacement for legacy/server.py.

Same tool names as the original (run_sql, list_views) plus a few safer ones.
The instructions below are guidance for the model only. Safety does not depend
on them: tests/test_prompt_removed.py deletes them and the database still
refuses every write.

    python -m sentineldb.server                      # stdio (for MCP desktop clients)
    python -m sentineldb.server --transport http     # streamable HTTP on :8001/mcp
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import tools

INSTRUCTIONS = """You answer business questions from the company's ERP database.
This connection is READ-ONLY. Only ever run SELECT statements.
Never insert, update or delete data, and never change the schema.
Use only the views v_sales, v_customers and v_products. Call describe_view
before writing SQL against a view you have not used yet."""

mcp = MCPServer("sentineldb", instructions=INSTRUCTIONS)

# Who is asking. Over HTTP the agent sends these; over stdio they come from the env.
_DEFAULT_USER = os.environ.get("SENTINEL_USER", "mcp-client")


@mcp.tool()
def run_sql(question: str, sql: str, user: str | None = None, request_id: str | None = None) -> dict[str, Any]:
    """Run one read-only SELECT against the approved views and return the rows.

    question: the user's question, in their words (it is written to the audit log).
    sql: a single SELECT over v_sales, v_customers or v_products.
    """
    return tools.run_sql(question, sql, user=user or _DEFAULT_USER, source="mcp", request_id=request_id)


@mcp.tool()
def list_views(question: str = "", user: str | None = None, request_id: str | None = None) -> list[str]:
    """List the views the assistant may query."""
    return tools.list_views(question=question, user=user or _DEFAULT_USER, source="mcp", request_id=request_id)


@mcp.tool()
def describe_view(name: str, question: str = "", user: str | None = None,
                  request_id: str | None = None) -> dict[str, Any]:
    """Columns of an approved view, what one row means, and how to aggregate it correctly."""
    return tools.describe_view(name, question=question, user=user or _DEFAULT_USER, source="mcp",
                               request_id=request_id)


@mcp.tool()
def revenue_between(start: str, end: str, question: str = "", user: str | None = None,
                    request_id: str | None = None) -> dict[str, Any]:
    """Revenue in GBP from delivered orders with start <= order_date < end (dates as YYYY-MM-DD)."""
    return tools.revenue_between(start, end, question, user=user or _DEFAULT_USER, source="mcp",
                                 request_id=request_id)


@mcp.tool()
def customers_who_ordered(start: str, end: str, question: str = "", user: str | None = None,
                          request_id: str | None = None) -> dict[str, Any]:
    """Number of distinct customers with a delivered order in [start, end) (dates as YYYY-MM-DD)."""
    return tools.customers_who_ordered(start, end, question, user=user or _DEFAULT_USER, source="mcp",
                                       request_id=request_id)


@mcp.tool()
def average_order_value(start: str, end: str, question: str = "", user: str | None = None,
                        request_id: str | None = None) -> dict[str, Any]:
    """Average value of a delivered order (not of an order line) in [start, end), in GBP."""
    return tools.average_order_value(start, end, question, user=user or _DEFAULT_USER, source="mcp",
                                     request_id=request_id)


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def require_token(app: Any, token: str) -> Any:
    """ASGI wrapper: every HTTP request needs `Authorization: Bearer <token>`.

    Over HTTP the caller also says which user is asking, so only a trusted caller (the web
    app) may connect. Lifespan events pass straight through.
    """
    expected = f"Bearer {token}".encode()

    async def guarded(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            given = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(given, expected):
                body = json.dumps({"error": "A valid MCP_TOKEN is required."}).encode()
                await send({"type": "http.response.start", "status": 401, "headers": [
                    (b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": body})
                return
        await app(scope, receive, send)

    return guarded


def http_token(host: str) -> str | None:
    """The token to require, or exit: serving beyond this computer without one is refused."""
    token = os.environ.get("MCP_TOKEN") or None
    if token is None and host not in LOOPBACK:
        sys.exit(f"Refusing to serve MCP on {host} without MCP_TOKEN. Set it, or use --host 127.0.0.1.")
    return token


def main() -> None:
    parser = argparse.ArgumentParser(description="SentinelDB MCP server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "8001")))
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run()
        return
    from mcp.server.transport_security import TransportSecuritySettings
    allowed = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=bool(allowed),
        allowed_hosts=allowed, allowed_origins=[],
    )
    token = http_token(args.host)
    app = mcp.streamable_http_app(transport_security=security, host=args.host)
    import uvicorn
    uvicorn.run(require_token(app, token) if token else app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
