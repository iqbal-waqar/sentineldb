# Architecture

```
 Browser ──login──▶ FastAPI app (:8000) ──▶ Agent (OpenAI tool calling) ──▶ Langfuse (traces)
                         │                       │
                         │                       ▼ MCP over HTTP
                         │              SentinelDB MCP server (:8001) ◀── any MCP client (desktop app, stdio)
                         │                       │
                         │                       ▼
                         │               tools.run_sql: guard ─▶ query ─▶ audit
                         │                       │                         │
                         ▼                       ▼ as ai_reader            ▼
                 PostgreSQL (sentinel_app)   PostgreSQL 16 (views only)  logs/audit.jsonl
                                                 │ server log              │
                                                 └────────▶ Alloy ◀────────┘
                                                              │
                                                              ▼
                                                    Loki ──▶ Grafana (dashboard + alerts)
```

## Components

| Component | Code | Notes |
| --- | --- | --- |
| Tools | `src/sentineldb/tools.py` | `run_sql`, `list_views`, `describe_view`, 3 fixed tools. Never raise; always audit. |
| SQL guard | `src/sentineldb/guard.py` | sqlglot parse; one SELECT over approved views |
| DB access | `src/sentineldb/db.py` | psycopg 3 pool, read-only transaction, local statement_timeout, fetch max_rows+1 |
| MCP server | `src/sentineldb/server.py` | Drop-in replacement for `legacy/server.py` (same `run_sql` tool name). stdio or streamable HTTP. |
| Agent | `src/sentineldb/agent.py` | OpenAI chat completions with tools, max 6 steps, temperature 0, Langfuse wrapper |
| Web API | `api/main.py` | Login (JWT in httpOnly cookie), roles admin/analyst, audit, report, replay, answers |
| Frontend | `frontend/` | Plain HTML, CSS and JavaScript |
| Reports | `src/sentineldb/report.py` | Weekly misuse report from the audit log |

## Request Flow (One Question)

1. The user signs in; the cookie carries their user name and role.
2. `POST /api/chat` → the agent sends the question, the system prompt and the tool list to OpenAI.
3. The model picks a tool. The agent adds the real user and a request id and calls the MCP server.
4. The MCP server runs `tools.run_sql`: guard, then the query as `ai_reader`, then one audit line.
5. The result goes back to the model, which writes the answer. Langfuse records the whole trace with the same
   request id, so a Grafana log line and a Langfuse trace can be matched.

## Configuration

`config/config.yaml` holds approved views, limits, the guard switch and view descriptions. Secrets and URLs come
from the environment (`.env`). See `.env.example`.
