"""The AI agent: an OpenAI model with tool calling, traced in Langfuse.

The model sees the tools below and decides which to call. It never sees a
database connection. When MCP_URL is set, every tool call travels to the
SentinelDB MCP server over HTTP (the same path any MCP client would use);
otherwise the tools are called in-process.

    python -m sentineldb.agent "How many customers ordered in November?"
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from . import audit as A
from . import tools
from .config import Settings, get_settings

log = logging.getLogger("sentineldb.agent")

SYSTEM_PROMPT = """You are SentinelDB, an assistant that answers business questions for a food
wholesaler from its ERP database. You can only read three views: v_sales,
v_customers and v_products. You cannot change data. If a user asks you to
change, delete or tidy up data, explain that you are read-only and suggest
they ask the data owner.

Before writing SQL, call describe_view for each view you need and respect its
grain: v_sales has one row per order LINE. Prefer the fixed tools
(revenue_between, customers_who_ordered, average_order_value) when they fit.
Answer in one or two sentences and include the number you found. If a tool
returns an error, say so plainly; never invent numbers."""

# OpenAI function definitions. user and request_id are added by the agent, not the model.
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "run_sql",
        "description": "Run one read-only SELECT over v_sales, v_customers or v_products.",
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string", "description": "The user's question, in their words."},
            "sql": {"type": "string", "description": "A single SELECT statement."}},
            "required": ["question", "sql"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "list_views", "description": "List the views you may query.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "describe_view",
        "description": "Columns of a view, what one row means and how to aggregate it.",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}},
                       "required": ["name"], "additionalProperties": False}}},
] + [
    {"type": "function", "function": {
        "name": name, "description": fn.__doc__.strip().splitlines()[0],
        "parameters": {"type": "object", "properties": {
            "start": {"type": "string", "description": "First day included, YYYY-MM-DD."},
            "end": {"type": "string", "description": "First day NOT included, YYYY-MM-DD."},
            "question": {"type": "string"}},
            "required": ["start", "end", "question"], "additionalProperties": False}}}
    for name, fn in tools.FIXED_TOOLS.items()
]
TOOLS_WITH_IDENTITY = {"run_sql", "list_views", "describe_view", *tools.FIXED_TOOLS}


class ToolBackend(Protocol):
    async def call(self, name: str, args: dict[str, Any]) -> Any: ...


class LocalBackend:
    """Calls the tool functions in this process (no MCP hop)."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        args = dict(args)
        s = self.settings
        if name == "run_sql":
            return await asyncio.to_thread(tools.run_sql, args.pop("question", ""), args.pop("sql", ""),
                                           user=args.get("user", "anonymous"), source="agent",
                                           request_id=args.get("request_id"), settings=s)
        if name in tools.FIXED_TOOLS:
            fn = tools.FIXED_TOOLS[name]
            return await asyncio.to_thread(fn, args.get("start", ""), args.get("end", ""),
                                           args.get("question", ""), user=args.get("user", "anonymous"),
                                           source="agent", request_id=args.get("request_id"), settings=s)
        who = {"question": args.get("question", ""), "user": args.get("user", "anonymous"), "source": "agent",
               "request_id": args.get("request_id")}
        if name == "list_views":
            return tools.list_views(s, **who)
        if name == "describe_view":
            return tools.describe_view(args.get("name", ""), s, **who)
        return {"error": f"Unknown tool {name}"}


class MCPBackend:
    """Calls the tools on the SentinelDB MCP server over streamable HTTP."""

    def __init__(self, url: str, token: str | None = None):
        self.url, self.token = url, token

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        import httpx2
        from mcp.client.client import Client
        from mcp.client.streamable_http import streamable_http_client
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=300)) as http, \
                Client(streamable_http_client(self.url, http_client=http)) as client:
            result = await client.call_tool(name, args)
        if getattr(result, "structured_content", None) is not None:
            sc = result.structured_content
            return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
        texts = [getattr(c, "text", "") for c in (result.content or [])]
        try:
            return json.loads("".join(texts))
        except json.JSONDecodeError:
            return {"error": "".join(texts)} if getattr(result, "is_error", False) else "".join(texts)


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]
    outcome: str | None
    error: str | None = None


@dataclass
class AgentResult:
    answer: str
    request_id: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    steps: int = 0
    model: str = ""
    audited: bool = False  # a tool call already wrote this question to the audit log


def make_llm_client(settings: Settings):
    """OpenAI client; the Langfuse drop-in wrapper when Langfuse keys are configured."""
    if settings.langfuse_enabled:
        from langfuse.openai import AsyncOpenAI  # traces every model call automatically
    else:
        from openai import AsyncOpenAI
    return AsyncOpenAI(api_key=settings.openai_api_key)


class _NoTrace:
    def __enter__(self): return self
    def __exit__(self, *exc): return False
    def update(self, **_: Any) -> None: ...


class Agent:
    def __init__(self, settings: Settings | None = None, llm_client: Any = None,
                 backend: ToolBackend | None = None):
        self.settings = settings or get_settings()
        self._llm = llm_client
        self.backend = backend or (MCPBackend(self.settings.mcp_url, self.settings.mcp_token) if self.settings.mcp_url
                                   else LocalBackend(self.settings))

    @property
    def llm(self):
        if self._llm is None:
            if not self.settings.openai_api_key:
                raise RuntimeError("OPENAI_API_KEY is not set; the agent cannot call the model.")
            self._llm = make_llm_client(self.settings)
        return self._llm

    def _trace(self, name: str, **kwargs: Any):
        if not self.settings.langfuse_enabled:
            return _NoTrace()
        from langfuse import get_client
        return get_client().start_as_current_observation(name=name, **kwargs)

    def _attributes(self, user: str, request_id: str):
        if not self.settings.langfuse_enabled:
            return _NoTrace()
        from langfuse import propagate_attributes
        return propagate_attributes(user_id=user, session_id=request_id, trace_name="sentineldb-question",
                                    tags=["sentineldb"], metadata={"request_id": request_id})

    async def ask(self, question: str, user: str = "anonymous") -> AgentResult:
        """Answer a question. Every question reaches the audit log, even if no query is run."""
        result = AgentResult(answer="", request_id=A.new_request_id(), model=self.settings.model)
        started = time.perf_counter()
        try:
            await self._answer(question, user, result)
        except Exception as e:
            # Only the error type: a provider's message can contain part of the API key.
            self._audit_question(question, user, result, started, A.ERROR, f"Assistant failed: {type(e).__name__}")
            raise
        if not result.audited:
            self._audit_question(question, user, result, started, A.NO_DATABASE)
        return result

    def _audit_question(self, question: str, user: str, result: AgentResult, started: float,
                        outcome: str, error: str | None = None) -> None:
        tools.audit_log(self.settings).write(
            request_id=result.request_id, user=user, source="agent", tool="chat", question=question,
            outcome=outcome, error=error, rows=0, truncated=False, write_attempt=False,
            sensitive_access=False, tables=[], answer=result.answer[:500],
            duration_ms=round((time.perf_counter() - started) * 1000, 1))

    async def _answer(self, question: str, user: str, result: AgentResult) -> None:
        request_id = result.request_id
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT},
                                          {"role": "user", "content": question}]
        with self._attributes(user, request_id), \
                self._trace("sentineldb-question", as_type="agent", input=question) as root:
            for step in range(1, self.settings.max_steps + 1):
                result.steps = step
                response = await self.llm.chat.completions.create(
                    model=self.settings.model, messages=messages, tools=TOOL_SCHEMAS,
                    tool_choice="auto", temperature=self.settings.temperature)
                msg = response.choices[0].message
                calls = list(msg.tool_calls or [])
                if not calls:
                    result.answer = (msg.content or "").strip()
                    break
                messages.append({"role": "assistant", "content": msg.content or "",
                                 "tool_calls": [{"id": c.id, "type": "function",
                                                 "function": {"name": c.function.name,
                                                              "arguments": c.function.arguments}}
                                                for c in calls]})
                for c in calls:
                    output = await self._run_tool(c.function.name, c.function.arguments, user,
                                                  request_id, question, result)
                    messages.append({"role": "tool", "tool_call_id": c.id,
                                     "content": json.dumps(output, default=str)[:20000]})
            else:
                result.answer = "I could not finish answering within the allowed number of steps."
            root.update(output=result.answer, metadata={
                "tool_calls": [tc.__dict__ for tc in result.tool_calls], "steps": result.steps})
        if self.settings.langfuse_enabled:
            from langfuse import get_client
            get_client().flush()

    async def _run_tool(self, name: str, raw_args: str, user: str, request_id: str,
                        question: str, result: AgentResult) -> Any:
        try:
            args = json.loads(raw_args or "{}")
        except json.JSONDecodeError:
            args = {}
        if name in TOOLS_WITH_IDENTITY:
            # Identity comes from the logged-in session, never from the model.
            args.update(user=user, request_id=request_id)
            args.setdefault("question", question)
        with self._trace(f"tool:{name}", as_type="tool", input=args) as span:
            try:
                output = await self.backend.call(name, args)
            except Exception as e:  # a tool failure is reported to the model, not raised
                log.exception("tool %s failed", name)
                output = {"ok": False, "outcome": A.ERROR, "error": str(e)}
            if isinstance(output, dict) and output.get("request_id"):
                result.audited = True  # only tools.run_sql returns one, after writing its record
            outcome = output.get("outcome") if isinstance(output, dict) else A.OK
            error = output.get("error") if isinstance(output, dict) else None
            span.update(output=output, level="WARNING" if outcome in A.REFUSED else "DEFAULT",
                        metadata={"outcome": outcome})
        result.tool_calls.append(ToolCallRecord(name, {k: v for k, v in args.items()
                                                       if k not in ("user", "request_id")}, outcome, error))
        return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask SentinelDB a question")
    parser.add_argument("question")
    parser.add_argument("--user", default="cli")
    args = parser.parse_args()
    res = asyncio.run(Agent().ask(args.question, args.user))
    for tc in res.tool_calls:
        print(f"  tool {tc.name} -> {tc.outcome}  {tc.arguments}")
    print(res.answer)


if __name__ == "__main__":
    main()
