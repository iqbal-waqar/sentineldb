# SentinelDB

**Let AI explore, never destroy.** A read-only AI assistant for a PostgreSQL ERP database, where the
database itself refuses every write.

**Live demo:** https://sentineldb-project.centralindia.cloudapp.azure.com

SentinelDB solves [data-problems-from-the-field 03: "Read-only" is not a prompt](https://github.com/kashif-se/data-problems-from-the-field/tree/main/03-read-only-is-not-a-prompt).
An AI assistant was *told* it was read-only, but it logged in as the table owner. One friendly-sounding request
made it delete 4 customers and 15 orders (October revenue −£587.20) and leak a salary.

> **The fix in two sentences:** the instruction was a polite sign the AI could ignore, while its login had the
> keys to every table. Now the AI has its own key that only opens three read-only views, so the database refuses
> any change no matter what the AI is told.

## How It Protects the Data

| Layer | What it does |
| --- | --- |
| 1. Prompt | Tells the AI it is read-only (helpful, but never trusted) |
| 2. SQL guard | `sqlglot` checks every query: one `SELECT`, approved views only, no dangerous functions |
| 3. Read-only session | Transactions are read-only, with a 5-second timeout and row limits |
| 4. Database grants | Role `ai_reader` can only `SELECT` from `v_sales`, `v_customers`, `v_products`. **This is the real wall.** |
| 5. Audit log | Every question, SQL query, user, time and outcome is written to `logs/audit.jsonl` |

Even with layers 1–3 switched off, PostgreSQL still answers `permission denied`. The tests prove it.

## Features

- **Ask:** questions in plain English, answered by an OpenAI agent (`gpt-4o-mini`) through an MCP database tool
- **SQL console:** run your own `SELECT` through the same guard
- **Audit log and security report:** blocked queries, sensitive-data attempts, refused questions, slow queries
- **Incident replay:** replays the original Monday session and shows the delete now fails
- **Answer check:** compares the assistant's five answers with hand-written SQL (2 of 5 were wrong)
- **Users:** sign-in with `admin` and `analyst` roles (JWT in a secure cookie)
- **MCP server:** a drop-in replacement for the old tool (HTTP with a bearer token, or stdio)

**Tech:** Python, FastAPI, PostgreSQL 16, MCP Python SDK, OpenAI, sqlglot, Docker, Caddy (HTTPS), Azure VM.
Optional: Grafana + Loki dashboards and Langfuse AI tracing.

## Run It

You need Docker and an OpenAI API key.

```bash
cp .env.example .env          # add OPENAI_API_KEY, change the passwords, set MCP_TOKEN
docker compose up -d --build db mcp app
```

Open http://localhost:8000 and sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD` from `.env`.

| Command | What it does |
| --- | --- |
| `docker compose down` | Stop the project |
| `make reset && make up` | Start again with fresh data |
| `make test` | Run the 106 tests (86% coverage) |
| `make diagnose` | Recompute the damage from the original incident |
| `make answers` | Check the five answers |
| `make report` | Weekly misuse report |

Optional extras: add `loki alloy grafana` to the `up` command for monitoring (http://localhost:3000), or add
`-f docker-compose.langfuse.yml` for AI tracing (http://localhost:3001).

### Deploy With HTTPS

On a server with ports 80 and 443 open, set `SITE_ADDRESS` in `.env` to your domain, then run:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build db mcp app caddy
```

Caddy gets a Let's Encrypt certificate automatically. The database and MCP ports stay private.

### CI/CD

[GitHub Actions](.github/workflows/ci.yml) runs on every push: lint, all tests with a real PostgreSQL, the
incident reproduction, and a Docker build. When everything passes on `main`, it deploys to the Azure VM over SSH
and checks that the live site is healthy. The deploy needs the repository secrets `VM_HOST`, `VM_USER`,
`VM_SSH_KEY` and `VM_KNOWN_HOSTS`.

## The Exercise, Task by Task

| Task | Where |
| --- | --- |
| 1. What happened and why | [docs/incident.md](docs/incident.md), [docs/diagnosis_numbers.md](docs/diagnosis_numbers.md) |
| 2. A role that can only read the three views | [db/04_ai_reader.sql](db/04_ai_reader.sql), [db/05_hardening.sql](db/05_hardening.sql) |
| 3. Connect the tool as that role | [src/sentineldb/server.py](src/sentineldb/server.py) |
| 4. Log every query | [src/sentineldb/audit.py](src/sentineldb/audit.py) |
| 5. Writes refused even without the prompt | [tests/test_prompt_removed.py](tests/test_prompt_removed.py), [tests/test_grants.py](tests/test_grants.py) |
| 6. Check the five answers | [docs/answers.md](docs/answers.md), [tests/test_answers.py](tests/test_answers.py) |

More detail: [security model](docs/security_model.md) · [architecture](docs/architecture.md) ·
[observability](docs/observability.md).

## Project Structure

```
api/            FastAPI web app and API
frontend/       web interface (HTML, CSS, JavaScript)
src/sentineldb/ MCP server, SQL guard, AI agent, audit log, auth, report, replay
db/             schema, data, views, and the security setup (roles and grants)
config/         approved views, limits, guard settings
tests/          106 pytest tests
legacy/         the original unsafe server, kept to reproduce the incident
deploy/         Caddy config for HTTPS
observability/  optional Grafana, Loki and Alloy setup
docs/           incident report, security model, answers, architecture
```

## Team

Usman Bajwa (SP23-BCS-172), Husnain Raza (SP23-BCS-170), Abdul Rafey (SP23-BCS-194).
