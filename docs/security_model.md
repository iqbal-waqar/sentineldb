# Security Model

SentinelDB assumes the model **will** eventually be asked, confused or tricked into running something harmful,
and makes sure that it does not matter. Five layers, ordered from weakest to strongest:

| # | Layer | Where | What it stops | Can it be bypassed by the model? |
| --- | --- | --- | --- | --- |
| 1 | Prompt | `server.py` `INSTRUCTIONS`, `agent.py` `SYSTEM_PROMPT` | Most mistakes, politely | Yes. Guidance only. |
| 2 | SQL guard | `guard.py` (sqlglot) | Non-SELECT statements, multiple statements, `SELECT INTO`, `FOR UPDATE`, dangerous functions, tables outside the views | Only through a parser gap, which layer 4 still covers |
| 3 | Read-only session | `db.py` + `ALTER ROLE ai_reader SET default_transaction_read_only` | Any write, even one the guard missed | No, but a superuser setting could change it, so it is not relied on |
| 4 | **Grants (the boundary)** | `db/04_ai_reader.sql` | Anything except `SELECT` on the three views | **No.** Enforced by PostgreSQL itself |
| 5 | Audit and alerts | `audit.py`, PostgreSQL log, Loki, Grafana alerts | Nothing; it makes every attempt visible | No. Written by the server, not the model |

Plus limits: `statement_timeout = 5s`, `lock_timeout = 1s`, row limit 200, connection limit 20.

## The Assistant's Role

```sql
create role ai_reader login noinherit;                 -- no superuser, no createdb, no createrole
revoke all on schema public from public;               -- nobody gets anything by default
grant usage on schema public to ai_reader;
grant select on v_sales, v_customers, v_products to ai_reader;
alter role ai_reader set default_transaction_read_only = on;
alter role ai_reader set statement_timeout = '5s';
alter role ai_reader set log_statement = 'all';
```

The views are owned by `erp_app`, so they read the tables with the owner's rights while `ai_reader` has no rights on
the tables at all. `v_customers` has no email or phone; nothing exposes `employees`.

## Who Says Who Asked

The model never supplies the user name or request id. The web app takes the user from the signed session cookie and
the agent injects it into every tool call, overwriting anything the model put there (`test_model_cannot_spoof_the_user`).

## The MCP Server Over HTTP

The HTTP transport requires `Authorization: Bearer <MCP_TOKEN>`; the web app sends it. Without a token the server
starts only on `127.0.0.1`. Because the caller names the user, only a trusted caller may hold the token. Desktop
apps use stdio instead, where the user comes from `SENTINEL_USER`. All Docker ports listen on `127.0.0.1` unless
`BIND_ADDRESS` says otherwise.

## Other Logins

| Role | Purpose | Rights |
| --- | --- | --- |
| `ai_reader` | Every query the AI runs | SELECT on 3 views |
| `sentinel_app` | Web logins (`app.users`) and the integrity tile | Own schema `app`, `EXECUTE erp_row_counts()` |
| `erp_app` | The real ERP application (unchanged) | Owner of the ERP tables; never used by SentinelDB |

## Proof

| Claim | Test |
| --- | --- |
| Monday replay leaves 58 customers and 435 orders | `test_monday_replay.py::test_replay_blocks_delete_and_salary_and_keeps_data` |
| The delete fails with an error from PostgreSQL | `test_monday_replay.py::test_replay_with_guard_off_is_refused_by_postgres` |
| Permission error on customers/orders/employees; views readable | `test_grants.py` |
| Safe with the READ-ONLY instructions deleted | `test_prompt_removed.py` |
| Grants alone refuse writes (read-only session off) | `test_grants.py::test_writes_refused_even_with_read_only_switched_off` |
| Every call logged with question, SQL, time, outcome | `test_audit.py` |
| Hand-written answers compared with the assistant's | `test_answers.py` |
