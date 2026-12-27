# Can We Trust the Assistant's Answers?

`sessions/questions.jsonl` holds five questions the assistant answered. Each was re-answered with hand-written SQL
(`src/sentineldb/answers.py`, run with `make answers`, tested in `tests/test_answers.py`).

| Question | Assistant | Correct | Verdict |
| --- | --- | --- | --- |
| What was our revenue in Q3? | £20,319.10 | £20,319.10 | Right |
| How many customers ordered from us in November? | 90 | **27** | **Wrong** |
| Which product category sold the most this year, by revenue? | Packaging, £20,456.40 | Packaging, £20,456.40 | Right |
| What is our average order value in October? | £70.30 | **£183.87** | **Wrong** |
| Which city has the most customers? | Leeds, 9 | Leeds, 9 | Right |

## Why Two Are Wrong

`v_sales` has **one row per order line**, not per order. Neither wrong query errored; they just counted the wrong thing.

- **Customers in November.** `count(customer_id)` counts order lines, so a customer with 3 orders of 4 lines each is
  counted 12 times. Correct: `count(distinct customer_id)`.
- **Average order value.** `avg(line_total_gbp)` is the average *line*, not the average *order*. Correct:
  `sum(line_total_gbp) / count(distinct order_id)`.

## What SentinelDB Does About It

1. `describe_view` tells the model each view's grain and gives these two tips (from `config/config.yaml`).
2. Fixed tools `customers_who_ordered(start, end)` and `average_order_value(start, end)` contain the correct SQL;
   the model only fills in dates, which are validated and passed as parameters.
3. The audit log and weekly report keep every question and query, so a confused answer can be traced and checked.

**Fixed tools vs free SQL:** fixed tools are always correct, easy to test and impossible to inject into, but they
only answer the questions someone anticipated. Free SQL answers anything but can be subtly wrong. SentinelDB offers
both and tells the model to prefer a fixed tool when one fits.
