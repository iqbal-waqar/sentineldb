# SentinelDB tasks.  `make help` lists them.
PY ?= python
COMPOSE = docker compose
COMPOSE_ALL = docker compose -f docker-compose.yml -f docker-compose.langfuse.yml
export PYTHONPATH := src:.

help:  ## List tasks
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

install:  ## Install Python dependencies (dev included)
	$(PY) -m pip install -r requirements-dev.txt

env:  ## Create .env from the example
	@test -f .env || cp .env.example .env && echo ".env ready - add your OPENAI_API_KEY"

db-up:  ## Start only PostgreSQL (port 55433) for local runs and tests
	$(COMPOSE) up -d db

up:  ## Start db, MCP server, web app, Loki, Alloy, Grafana
	$(COMPOSE) up -d --build

up-all:  ## Same as up, plus self-hosted Langfuse on :3001
	$(COMPOSE_ALL) up -d --build

down:  ## Stop everything
	$(COMPOSE_ALL) down

reset:  ## Stop everything and delete all data volumes (fresh database)
	$(COMPOSE_ALL) down -v

logs:  ## Follow app and MCP logs
	$(COMPOSE) logs -f app mcp

run:  ## Run the web app locally on :8000 (needs make db-up)
	$(PY) -m uvicorn api.main:app --reload --port 8000

mcp:  ## Run the MCP server locally over HTTP on :8001
	$(PY) -m sentineldb.server --transport http

ask:  ## Ask the agent a question: make ask Q="How many customers ordered in November?"
	$(PY) -m sentineldb.agent "$(Q)"

diagnose:  ## Reproduce Monday's incident on scratch databases and show the numbers
	$(PY) scripts/diagnose.py --write docs/diagnosis_numbers.md

replay:  ## Replay Monday's session through SentinelDB
	$(PY) scripts/replay_monday.py

answers:  ## Check the assistant's recorded answers against hand-written SQL
	$(PY) scripts/check_answers.py

report:  ## Write the weekly misuse report
	$(PY) scripts/weekly_report.py --days 7 --out reports/weekly_report.md

test:  ## Run the test suite with coverage (needs make db-up)
	$(PY) -m pytest --cov --cov-report=term-missing

lint:  ## Lint with ruff
	$(PY) -m ruff check src api tests scripts

.PHONY: help install env db-up up up-all down reset logs run mcp ask diagnose replay answers report test lint
