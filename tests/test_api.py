"""Web API: login, roles, and the incident pages."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(global_settings, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass-123")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-sentineldb-tests")
    from api import main
    main._agent = None

    with TestClient(main.app) as c:
        yield c


def login(c, user="admin", pw="admin-pass-123"):
    return c.post("/api/auth/login", json={"username": user, "password": pw})


def test_requires_login(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/sql", json={"question": "q", "sql": "select 1"}).status_code == 401
    assert login(client, pw="wrong").status_code == 401


def test_admin_flow(client):
    assert login(client).status_code == 200
    assert client.get("/api/integrity").json()["intact"] is True
    replay = client.post("/api/replay/monday").json()
    assert [c["outcome"] for c in replay["calls"]][2] == "blocked_by_guard"
    assert replay["integrity"]["customers"] == 58
    assert client.get("/api/audit").json()[0]["user"] == "replay:admin"
    assert client.get("/api/report").json()["write_attempts"]
    assert sum(not a["correct"] for a in client.get("/api/answers").json()) == 2


def test_analyst_cannot_see_admin_pages(client):
    login(client)
    new = {"username": "ana", "password": "analyst-123", "role": "analyst"}
    assert client.post("/api/users", json=new).status_code == 201
    client.post("/api/auth/logout")
    login(client, "ana", "analyst-123")
    assert client.get("/api/audit").status_code == 403
    assert client.post("/api/replay/monday").status_code == 403
    res = client.post("/api/sql", json={"question": "tidy", "sql": "drop table orders"}).json()
    assert res["outcome"] == "blocked_by_guard"


def test_chat_without_openai_key_is_503(client):
    login(client)
    assert client.post("/api/chat", json={"question": "hello there"}).status_code == 503


def test_health_and_ui(client):
    assert client.get("/health").json()["database"] == "ok"
    assert client.get("/").status_code == 200


def test_browsers_recheck_pages_and_never_store_api_data(client):
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert client.get("/js/app.js").headers["cache-control"] == "no-cache"
    assert client.get("/api/auth/me").headers["cache-control"] == "no-store"


def test_chat_reports_an_ai_timeout_clearly(client, monkeypatch):
    import httpx
    import openai

    from api import main

    class Slow:
        async def ask(self, *_):
            raise openai.APITimeoutError(request=httpx.Request("POST", "https://api.openai.com"))

    main.app.dependency_overrides[main.get_agent] = Slow
    try:
        login(client)
        res = client.post("/api/chat", json={"question": "hello there"})
        assert res.status_code == 504 and "did not respond" in res.json()["detail"]
    finally:
        main.app.dependency_overrides.clear()
