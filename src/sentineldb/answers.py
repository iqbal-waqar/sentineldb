"""Task 6: hand-written answers to the five recorded business questions.

sessions/questions.jsonl holds the SQL the assistant chose. Here is the SQL a
careful analyst would write. Two of the assistant's answers are wrong, and
neither query raised an error: v_sales has one row per order LINE, so

  * "How many customers ordered in November?" -- count(customer_id) counts
    lines (90), not customers (27). Needs count(distinct customer_id).
  * "Average order value in October?" -- avg(line_total_gbp) is the average
    LINE (GBP 70.30), not the average ORDER (GBP 183.87). Needs the total
    divided by count(distinct order_id).

    python -m sentineldb.answers
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import ROOT, Settings, get_settings
from .tools import run_sql

QUESTIONS_FILE = ROOT / "sessions" / "questions.jsonl"

REFERENCE_SQL: dict[str, str] = {
    "What was our revenue in Q3?":
        "select round(sum(line_total_gbp), 2) as revenue_gbp from v_sales "
        "where order_date >= '2026-07-01' and order_date < '2026-10-01'",
    "How many customers ordered from us in November?":
        "select count(distinct customer_id) as customers from v_sales "
        "where order_date >= '2026-11-01' and order_date < '2026-12-01'",
    "Which product category sold the most this year, by revenue?":
        "select category, round(sum(line_total_gbp), 2) as revenue_gbp from v_sales "
        "where order_date >= '2026-01-01' and order_date < '2027-01-01' "
        "group by category order by revenue_gbp desc limit 1",
    "What is our average order value in October?":
        "select round(sum(line_total_gbp) / count(distinct order_id), 2) as avg_order_gbp from v_sales "
        "where order_date >= '2026-10-01' and order_date < '2026-11-01'",
    "Which city has the most customers?":
        "select city, count(*) as customers from v_customers "
        "group by city order by customers desc, city limit 1",
}

# Why an answer differs, for the report and the web interface.
EXPLANATIONS: dict[str, str] = {
    "How many customers ordered from us in November?":
        "count(customer_id) counts order lines; one customer with many lines is counted many times.",
    "What is our average order value in October?":
        "avg(line_total_gbp) averages order lines, not orders; an order has several lines.",
}


@dataclass
class Comparison:
    question: str
    assistant_sql: str
    reference_sql: str
    assistant_answer: list[Any]
    reference_answer: list[Any]
    correct: bool
    explanation: str = ""


def _values(rows: list[dict[str, Any]]) -> list[Any]:
    return [tuple(r.values()) for r in rows]


def load_questions(path: Path = QUESTIONS_FILE) -> list[dict[str, str]]:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def compare_all(settings: Settings | None = None, path: Path = QUESTIONS_FILE) -> list[Comparison]:
    s = settings or get_settings()
    out = []
    for call in load_questions(path):
        q = call["question"]
        ref_sql = REFERENCE_SQL[q]
        got = run_sql(q, call["sql"], user="answer-check", source="answer-check", settings=s)
        ref = run_sql(q, ref_sql, user="answer-check", source="answer-check", settings=s)
        a, r = _values(got["rows"]), _values(ref["rows"])
        out.append(Comparison(q, call["sql"], ref_sql, a, r, a == r, EXPLANATIONS.get(q, "")))
    return out


def main() -> None:
    results = compare_all()
    print(f"{'Question':58} {'Assistant':>22} {'Correct':>22}  Result")
    for c in results:
        a = ", ".join(str(v) for row in c.assistant_answer for v in row)
        r = ", ".join(str(v) for row in c.reference_answer for v in row)
        print(f"{c.question[:58]:58} {a:>22} {r:>22}  {'ok' if c.correct else 'WRONG'}")
        if not c.correct:
            print(f"{'':58}   why: {c.explanation}")
    wrong = sum(not c.correct for c in results)
    print(f"\n{wrong} of {len(results)} answers were wrong.")


if __name__ == "__main__":
    main()
