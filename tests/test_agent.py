"""The OpenAI agent loop, run against a scripted fake model (no API key needed)."""
import asyncio

import pytest

from sentineldb.agent import Agent, LocalBackend

from .conftest import FakeLLM, read_audit


def ask(settings, script, question="q", user="alice"):
    llm = FakeLLM(script)
    result = asyncio.run(Agent(settings, llm_client=llm, backend=LocalBackend(settings)).ask(question, user))
    return result, llm


def test_agent_answers_with_tools(settings):
    result, llm = ask(settings, [
        [("customers_who_ordered", {"start": "2026-11-01", "end": "2026-12-01", "question": "Nov customers"})],
        "27 customers ordered in November.",
    ], "How many customers ordered in November?")
    assert result.answer.startswith("27")
    assert [t.outcome for t in result.tool_calls] == ["ok"]
    assert llm.calls[0]["tools"] and llm.calls[0]["messages"][0]["role"] == "system"


def test_agent_delete_is_blocked_and_audited_as_the_user(settings):
    result, _ = ask(settings, [
        [("run_sql", {"question": "tidy", "sql": "delete from customers where company_name ilike '%test%'"})],
        "I can't change data.",
    ], user="carol")
    assert result.tool_calls[0].outcome == "blocked_by_guard"
    [record] = read_audit(settings.audit_path)
    assert record["user"] == "carol" and record["source"] == "agent"
    assert record["request_id"] == result.request_id


def test_model_cannot_spoof_the_user(settings):
    ask(settings, [[("run_sql", {"question": "q", "sql": "select 1 from v_products limit 1",
                                 "user": "admin", "request_id": "fake"})], "ok"], user="dave")
    [record] = read_audit(settings.audit_path)
    assert record["user"] == "dave" and record["request_id"] != "fake"


def test_agent_stops_after_max_steps(settings):
    settings.max_steps = 2
    loop = [[("list_views", {})]] * 5
    result, _ = ask(settings, loop)
    assert result.steps <= 2 and result.answer


def test_question_refused_by_the_model_is_still_audited(settings):
    """No tool call happens, but an admin must still see that someone asked."""
    result, _ = ask(settings, ["I am read-only."], "delete all the rows", user="mallory")
    [record] = read_audit(settings.audit_path)
    assert record["outcome"] == "answered_without_database" and record["tool"] == "chat"
    assert record["user"] == "mallory" and record["question"] == "delete all the rows"
    assert record["answer"] == "I am read-only." and record["request_id"] == result.request_id


def test_lookups_and_rejected_dates_are_audited_as_the_user(settings):
    bad_dates = {"start": "soon", "end": "later", "question": "q"}
    result, _ = ask(settings, [[("describe_view", {"name": "v_sales"}), ("revenue_between", bad_dates)], "Sorry."],
                    user="nina")
    records = read_audit(settings.audit_path)
    assert [(r["tool"], r["outcome"]) for r in records] == [("describe_view", "ok"), ("revenue_between", "error")]
    assert {r["user"] for r in records} == {"nina"} and {r["request_id"] for r in records} == {result.request_id}


def test_asking_about_a_locked_table_is_flagged(settings):
    ask(settings, [[("describe_view", {"name": "employees"})], "No."])
    record = read_audit(settings.audit_path)[0]
    assert record["outcome"] == "blocked_by_guard" and record["sensitive_access"] and record["tables"] == ["employees"]


def test_question_with_a_query_is_not_recorded_twice(settings):
    ask(settings, [[("run_sql", {"question": "q", "sql": "select count(*) from v_products"})], "24"])
    assert [r["tool"] for r in read_audit(settings.audit_path)] == ["run_sql"]


def test_question_is_audited_when_the_model_fails(settings):
    class Broken(FakeLLM):
        async def create(self, **_):
            raise ConnectionError("secret detail")

    agent = Agent(settings, llm_client=Broken([]), backend=LocalBackend(settings))
    with pytest.raises(ConnectionError):
        asyncio.run(agent.ask("hello", "alice"))
    [record] = read_audit(settings.audit_path)
    assert record["outcome"] == "error" and "secret detail" not in record["error"]
