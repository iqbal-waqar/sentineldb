"""SentinelDB web API and interface.

    uvicorn api.main:app --port 8000      # UI at /, Swagger at /docs

Everyone must log in. Analysts can ask questions; admins can also read the
audit log, the weekly report, replay the Monday session and add users.
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from sentineldb import audit as A
from sentineldb import report as R
from sentineldb import tools
from sentineldb.agent import Agent
from sentineldb.answers import compare_all
from sentineldb.auth import UserStore, issue_token, read_token
from sentineldb.config import ROOT, get_settings
from sentineldb.db import run_query
from sentineldb.replay import MONDAY, replay

log = logging.getLogger("sentineldb.api")
COOKIE = "sentineldb_session"
FRONTEND = ROOT / "frontend"



@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        get_store().ensure_admin()
    except Exception as e:  # the API still starts; /health reports the problem
        log.warning("could not create the first admin: %s", e)
    yield


app = FastAPI(title="SentinelDB", version="1.0.0", lifespan=lifespan,
              description="Zero-trust security for AI-powered database assistants.")


@app.middleware("http")
async def cache_rules(request: Request, call_next):
    """Browsers must re-check the page after an update, and never store API data."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
    return response


# ---------- dependencies (overridable in tests) ----------

def get_store() -> UserStore:
    return UserStore(get_settings().app_database_url)


_agent: Agent | None = None


def get_agent() -> Agent:
    global _agent
    if _agent is None:
        _agent = Agent(get_settings())
    return _agent


def current_user(sentineldb_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    claims = read_token(sentineldb_session) if sentineldb_session else None
    if not claims:
        raise HTTPException(401, "Please log in.")
    return {"username": claims["sub"], "role": claims["role"]}


def admin_user(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(403, "Admins only.")
    return user


# ---------- models ----------

class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class SqlIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    sql: str = Field(min_length=1, max_length=5000)


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=256)
    role: str = Field(default="analyst", pattern="^(admin|analyst)$")


# ---------- auth ----------

@app.post("/api/auth/login")
def login(body: LoginIn, response: Response, store: UserStore = Depends(get_store)) -> dict[str, Any]:
    user = store.authenticate(body.username, body.password)
    if not user:
        raise HTTPException(401, "Wrong username or password.")
    response.set_cookie(COOKIE, issue_token(user["username"], user["role"]), httponly=True,
                        samesite="strict", max_age=8 * 3600,
                        secure=os.environ.get("COOKIE_SECURE", "false").lower() == "true")
    return user


@app.post("/api/auth/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(COOKIE)
    return {"status": "logged out"}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return user


# ---------- assistant ----------

@app.post("/api/chat")
async def chat(body: AskIn, user: dict[str, Any] = Depends(current_user),
               agent: Agent = Depends(get_agent)) -> dict[str, Any]:
    import openai
    try:
        res = await agent.ask(body.question, user["username"])
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    except openai.APIConnectionError as e:  # includes timeouts
        raise HTTPException(504, "The AI service did not respond in time. Try again in a moment.") from e
    except openai.APIStatusError as e:
        raise HTTPException(502, f"The AI service refused the request (HTTP {e.status_code}). "
                                 "Check the OpenAI key and account credit.") from e
    return {"answer": res.answer, "request_id": res.request_id, "steps": res.steps, "model": res.model,
            "tool_calls": [tc.__dict__ for tc in res.tool_calls]}


@app.post("/api/sql")
def run_sql(body: SqlIn, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    """Run SQL through exactly the same tool the model uses (for demos and analysts)."""
    return tools.run_sql(body.question, body.sql, user=user["username"], source="web")


@app.get("/api/views")
def views(user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    s = get_settings()
    return [tools.view_info(v, s) for v in s.approved_views]


# ---------- security operations (admin) ----------

@app.get("/api/audit")
def audit_log(limit: int = 200, outcome: str | None = None, user: str | None = None,
              _: dict[str, Any] = Depends(admin_user)) -> list[dict[str, Any]]:
    records = list(A.read_records(get_settings().audit_path))
    if outcome:
        records = [r for r in records if r.get("outcome") == outcome]
    if user:
        records = [r for r in records if r.get("user") == user]
    return list(reversed(records))[: max(1, min(limit, 2000))]


@app.get("/api/report")
def weekly_report(days: int = 7, _: dict[str, Any] = Depends(admin_user)) -> dict[str, Any]:
    return R.summarize(list(A.read_records(get_settings().audit_path)), days)


@app.get("/api/integrity")
def integrity(_: dict[str, Any] = Depends(current_user),
              store: UserStore = Depends(get_store)) -> dict[str, Any]:
    counts = store.integrity()
    expected = {"customers": 58, "orders": 435}
    return {**counts, "expected": expected,
            "intact": all(counts[k] == v for k, v in expected.items())}


@app.post("/api/replay/monday")
def replay_monday(user: dict[str, Any] = Depends(admin_user),
                  store: UserStore = Depends(get_store)) -> dict[str, Any]:
    results = replay(MONDAY, user=f"replay:{user['username']}")
    return {"calls": results, "integrity": store.integrity()}


@app.get("/api/answers")
def answers(_: dict[str, Any] = Depends(admin_user)) -> list[dict[str, Any]]:
    return [c.__dict__ for c in compare_all()]


@app.get("/api/users")
def list_users(_: dict[str, Any] = Depends(admin_user),
               store: UserStore = Depends(get_store)) -> list[dict[str, Any]]:
    return store.list()


@app.post("/api/users", status_code=201)
def add_user(body: UserIn, _: dict[str, Any] = Depends(admin_user),
             store: UserStore = Depends(get_store)) -> dict[str, str]:
    store.create(body.username, body.password, body.role)
    return {"username": body.username, "role": body.role}


# ---------- health and frontend ----------

@app.get("/health")
def health() -> dict[str, Any]:
    s = get_settings()
    try:  # a plain connectivity check as ai_reader; not a tool call, so not audited
        role = run_query(s.ai_database_url, "select current_user as role", timeout_ms=2000).rows[0]["role"]
        database = "ok"
    except Exception as e:
        role, database = None, f"error: {str(e).splitlines()[0]}"
    return {"status": "ok" if database == "ok" else "degraded", "database": database, "db_role": role,
            "llm_configured": bool(s.openai_api_key), "langfuse": s.langfuse_enabled,
            "mcp_url": s.mcp_url, "guard_enabled": s.guard_enabled}


if (FRONTEND / "css").exists():
    app.mount("/css", StaticFiles(directory=FRONTEND / "css"), name="css")
    app.mount("/js", StaticFiles(directory=FRONTEND / "js"), name="js")


@app.get("/", include_in_schema=False)
def index(request: Request) -> FileResponse:
    return FileResponse(Path(FRONTEND / "index.html"))
