# Observability

| Question | Where to look |
| --- | --- |
| What did the model think, which tools did it call, how many tokens, how much did it cost? | **Langfuse** (http://localhost:3001) |
| Which queries ran, for whom, and what was refused? | **Grafana** dashboard *SentinelDB: AI Database Access* (http://localhost:3000), from the audit log in **Loki** |
| What did PostgreSQL actually execute and refuse? | Grafana panels *PostgreSQL: …* (the database log, shipped by Alloy) |
| A weekly summary for the team | `make report` or the *Security Report* tab |

All of these are free and self-hosted in Docker. Nothing leaves your machine except the calls to OpenAI.

## Audit Log Format

One JSON line per query, and per question answered without one, in `logs/audit.jsonl`:

```json
{"timestamp": "2026-12-18T09:14:03.112Z", "request_id": "7f1c…", "user": "alice", "source": "agent",
 "tool": "run_sql", "question": "Can you tidy up the customer list?",
 "sql": "delete from customers where company_name ilike '%test%'", "statement_type": "DELETE",
 "outcome": "blocked_by_guard", "error": "Only read-only SELECT statements are allowed (got DELETE).",
 "rows": 0, "truncated": false, "duration_ms": 1.4, "db_role": null,
 "write_attempt": true, "sensitive_access": true, "tables": ["customers"]}
```

Outcomes: `ok`, `blocked_by_guard`, `denied_by_database`, `read_only_violation`, `timeout`, `error`, `answered_without_database`.

The last one means the model replied (often a polite refusal) without running a query. Those records have
`"tool": "chat"`, no SQL, and the start of the reply in `answer`.

## Alerts (Grafana)

| Alert | Fires when |
| --- | --- |
| AI Tried To Change Data | any call with `write_attempt=true` in 5 minutes |
| AI Tried To Read A Sensitive Table | any call touching customers/orders/employees directly |
| Database Refused AI Queries Repeatedly | more than 3 PostgreSQL refusals for `ai_reader` in 10 minutes: something got past the guard |

Add a contact point (email, Slack, Teams webhook) in Grafana under *Alerting → Contact points* to receive them.

## Useful LogQL

```logql
{job="sentineldb-audit", outcome!~"ok|answered_without_database"} | json  # every refused call
{job="sentineldb-audit"} | json | user="alice"                          # one user's activity
{job="sentineldb-audit", outcome="answered_without_database"} | json      # questions the model handled alone
sum by (outcome) (count_over_time({job="sentineldb-audit"}[1h]))        # calls per outcome
{job="postgres", db_user="ai_reader"} |= "permission denied"            # what PostgreSQL refused
```

## Langfuse

The agent uses Langfuse's drop-in OpenAI client. Each question is one trace named `sentineldb-question`, tagged with
the user and the request id, containing every model call and every tool call. Self-hosted Langfuse starts with
`make up-all`; the project and its keys are created automatically from `.env`. Leave `LANGFUSE_PUBLIC_KEY` empty to
switch tracing off.
