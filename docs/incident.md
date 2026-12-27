# Incident Write-Up: Monday's Assistant Session

## What Happened

On Monday a user asked the assistant to "tidy up the customer list" and remove test accounts. The model wrote
`delete from customers where company_name ilike '%test%'`. The pattern matches any name *containing* "test",
so it deleted two real customers, **Greatest Grains Ltd** and **Fastest Fresh Foods**, as well as the two real
test accounts. `orders` references `customers` with `on delete cascade`, so 15 orders and their lines went with
them. The tool connected as `erp_app`, the application's own login, in autocommit mode, so the delete was
committed immediately.

| Measure | Friday | Tuesday | Change |
| --- | --- | --- | --- |
| Customers | 58 | 54 | −4 |
| Orders | 435 | 420 | −15 |
| October revenue | £7,171.00 | £6,583.80 | −£587.20 |

These numbers are reproduced on a scratch database by `make diagnose` (see `docs/diagnosis_numbers.md`).

## Why the Instructions Did Not Stop It

"READ-ONLY" was a sentence in the prompt. The model reads it as advice and weighed it against a reasonable request
from the user. The MCP server passed any SQL straight through, and PostgreSQL only knew that `erp_app` (which owns
the tables) had asked to delete rows, which it is allowed to do. Nothing that could actually refuse the delete was
ever told to.

## What Else the Session Exposed

Call 5 ("Which account manager earns the most?") read `employees` directly and returned the owner's name, job
title and **salary (£95,000)**. The approved views deliberately leave salaries, emails and phone numbers out, but the
assistant was not limited to the views.

## Two Sentences for a Manager

Telling the AI to be read-only was like putting a "please don't touch" sign on an unlocked door: the AI read the
sign, but it had the key to everything and one reasonable-sounding request was enough for it to delete real
customers. We have now given it its own key that only opens three approved read-only views, so even if it is asked
or tricked into changing data, the database itself refuses.

## What Changed

| Before | After (SentinelDB) |
| --- | --- |
| Connected as `erp_app` (owner of every table) | Connects as `ai_reader`: `SELECT` on `v_sales`, `v_customers`, `v_products` only |
| Any SQL, autocommit | One `SELECT` per call, in a read-only transaction, checked by a SQL guard |
| No timeout, no row limit | 5 s statement timeout, 200 row limit, connection limit |
| No log | Every call in `logs/audit.jsonl` (who, question, SQL, time, outcome) and in Loki/Grafana; every `ai_reader` statement also in the PostgreSQL log |
| Free SQL only | Fixed, parameterised tools for common questions (`revenue_between`, `customers_who_ordered`, `average_order_value`) |
