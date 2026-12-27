"""Task 3: two of the five recorded answers were wrong; the fixed tools give the right ones."""
from sentineldb import tools
from sentineldb.answers import compare_all


def test_two_answers_were_wrong(settings):
    results = {c.question: c for c in compare_all(settings)}
    wrong = [q for q, c in results.items() if not c.correct]
    assert len(wrong) == 2
    nov = results["How many customers ordered from us in November?"]
    assert nov.assistant_answer == [(90,)] and nov.reference_answer == [(27,)]
    aov = results["What is our average order value in October?"]
    assert float(aov.assistant_answer[0][0]) == 70.3 and float(aov.reference_answer[0][0]) == 183.87


def test_correct_answers_match(settings):
    results = {c.question: c for c in compare_all(settings)}
    assert float(results["What was our revenue in Q3?"].reference_answer[0][0]) == 20319.10
    assert results["Which city has the most customers?"].reference_answer[0] == ("Leeds", 9)


def test_fixed_tools(settings):
    nov = tools.customers_who_ordered("2026-11-01", "2026-12-01", settings=settings, user="u")
    assert nov["rows"][0]["customers"] == 27
    aov = tools.average_order_value("2026-10-01", "2026-11-01", settings=settings, user="u")
    assert float(aov["rows"][0]["avg_order_gbp"]) == 183.87
    rev = tools.revenue_between("2026-10-01", "2026-11-01", settings=settings, user="u")
    assert float(rev["rows"][0]["revenue_gbp"]) == 7171.0


def test_fixed_tools_reject_bad_dates(settings):
    res = tools.revenue_between("2026-10-01'; drop table x; --", "2026-11-01", settings=settings, user="u")
    assert res["ok"] is False


def test_describe_view_explains_grain(settings):
    d = tools.describe_view("v_sales", settings)
    assert "line" in d["grain"].lower()
