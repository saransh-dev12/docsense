SHELL := /bin/bash
.DEFAULT_GOAL := help

UV ?= uv
# Local development database (dev container on host port 55433, see README).
DEV_DATABASE_URL ?= postgresql+psycopg://docsense:docsense@localhost:55433/docsense
TEST_DATABASE_URL ?= postgresql+psycopg://docsense:docsense@localhost:55433/docsense_test
EVAL_DATABASE_URL ?= postgresql+psycopg://docsense:docsense@localhost:55433/docsense_eval
EVAL_CALL_CAP ?= 400

.PHONY: help install lint format test migrate seed samples eval eval-live \
        web-install web-typecheck web-build web-dev requirements \
        up down e2e check

help: ## List targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install Python dependencies exactly as locked
	$(UV) sync --frozen

lint: ## Ruff lint and format check
	$(UV) run ruff check .
	$(UV) run ruff format --check .

format: ## Apply Ruff fixes and formatting
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

test: ## Pytest; database tests run against TEST_DATABASE_URL (a disposable database)
	TEST_DATABASE_URL=$(TEST_DATABASE_URL) $(UV) run pytest

migrate: ## Apply Alembic migrations to DATABASE_URL
	$(UV) run alembic upgrade head

seed: ## Ingest the synthetic corpus into DATABASE_URL (fake provider unless LLM_PROVIDER says otherwise)
	$(UV) run python -m docsense.cli seed --samples samples

samples: ## Regenerate the synthetic corpus and labelled eval datasets (deterministic)
	$(UV) run python scripts/generate_samples.py --seed 20260101 --out .

eval: ## Harness check with the fake provider; gated by evals/thresholds.json; writes reports/
	DATABASE_URL=$(EVAL_DATABASE_URL) $(UV) run alembic upgrade head
	DATABASE_URL=$(EVAL_DATABASE_URL) $(UV) run python -m evals.run --provider fake --reset

eval-live: ## Live evaluation through OpenRouter (needs OPENROUTER_API_KEY); capped at EVAL_CALL_CAP calls
	@test -n "$$OPENROUTER_API_KEY" || { echo "OPENROUTER_API_KEY is not set" >&2; exit 2; }
	DATABASE_URL=$(EVAL_DATABASE_URL) $(UV) run alembic upgrade head
	DATABASE_URL=$(EVAL_DATABASE_URL) LLM_PROVIDER=openrouter \
		$(UV) run python -m evals.run --provider openrouter --reset --call-cap $(EVAL_CALL_CAP)

web-install: ## Install web dependencies from the lockfile
	cd web && npm ci

web-typecheck: ## TypeScript type check of the web app
	cd web && npm run typecheck

web-build: ## Production build of the web app into web/dist
	cd web && npm run build

web-dev: ## Vite dev server on :5173; /api is proxied to :8000
	cd web && npm run dev

requirements: ## Export the runtime dependency list for Vercel (no uvicorn, no dev group)
	$(UV) export --frozen --no-dev --no-hashes --no-emit-project --no-emit-package uvicorn --no-emit-package httptools --no-emit-package watchfiles > requirements.txt

up: ## Build and start the stack with docker compose (web on http://localhost:8080)
	docker compose up --build -d --wait

down: ## Stop the stack and delete its database volume
	docker compose down -v

e2e: ## End-to-end API run against the running stack with the fake provider
	$(UV) run python scripts/e2e.py --base-url http://localhost:8080

check: lint test eval web-typecheck web-build ## Everything CI runs except the live evaluation
