# DocSense

Document intelligence for restaurant back-office paperwork: supplier invoices, menus, policies and
SOPs. Upload a PDF or text file, and DocSense classifies it, extracts invoice fields, flags anything
that needs a person, and answers questions with citations to the text they came from.

The sample documents are synthetic and describe a fictional restaurant.

**Live demo:** https://docsense-sandy.vercel.app (browse and ask without an account).

> **Public demo data.** Anyone can read uploaded documents, extracted invoices and the review queue.
> Upload synthetic data only.

## Problem

A restaurant's paperwork is scattered across emailed PDFs, laminated SOPs and supplier price lists.
Staff ask simple questions ("what is the allergen policy for the fryer?", "how much did we spend with
the dairy supplier?") and get the wrong answer or none. Invoices are keyed in by hand and totals are
not checked against their lines.

DocSense answers only from the documents it holds, shows its sources, refuses when the documents do
not say, and sends invoices with arithmetic or identity problems to a review queue.

## Architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| W[web: React SPA]
    W -->|/api| A[api: FastAPI]
    A --> I[ingest: parse, sanitise, chunk]
    I --> R[rules: classify, invoice fields, arithmetic]
    I -->|only when rules are unsure| G[LLM gateway]
    A --> Q[QA and agent]
    Q --> H[hybrid retrieval: pgvector + full-text, RRF]
    Q --> G
    Q --> T[invoice query: fixed parameterised SQL]
    G -->|fake| F[deterministic offline provider]
    G -->|openrouter| O[OpenRouter: chat, tools, json_schema, embeddings]
    G --> DB[(PostgreSQL + pgvector)]
    I --> DB
    H --> DB
    T --> DB
```

- **Ingestion** checks the file type and size, extracts text, flags instruction-like text (which is
  then quarantined and never sent to a model), splits the text into sections, and skips documents
  already held (by SHA-256).
- **Rules before models.** Classification calls a model only when the keyword rules are unsure.
  Every invoice also gets a model extraction: rule values win, the model fills gaps, and confident
  disagreements go to review.
- **Retrieval** is hybrid: vector search and full-text search, fused by reciprocal rank. A question is
  refused without a generation call when nothing relevant is found (the question is still embedded).
- **Citations** must refer to evidence the system showed the model. Anything else is dropped.
- **The agent** chooses between document search and a fixed invoice query. It never writes SQL.
- **Traces** record every model call: model, prompt version, tokens, cost as the provider reported it,
  latency, and outcome. Trace metadata is public; question, answer and tool
  arguments are shown only with the admin token.
- **The web app shows its work.** Under each answer it lists the stages that produced it (search,
  refusal gate, model call, citation check) with tokens, cost and time, read from the public trace
  rows. Retrieval ranks and scores are not returned by the API, so they are not shown.

More detail, including the decisions, measured results and known failure modes, is in
[docs/DESIGN.md](docs/DESIGN.md).

## Run it locally

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 or later, and Docker.

```bash
# Full stack with the offline provider, web on http://localhost:8080
export ADMIN_TOKEN="$(openssl rand -hex 32)"   # or put it in a git-ignored .env file
docker compose up --build -d --wait
uv run python scripts/e2e.py --base-url http://localhost:8080   # uses the same ADMIN_TOKEN
docker compose down -v
```

`docker compose` refuses to start without `ADMIN_TOKEN`. The database is not published on the host.

Development without Docker:

```bash
make install                 # uv sync --frozen
make migrate                 # needs DATABASE_URL (see .env.example)
make seed                    # ingest the synthetic corpus with the fake provider
uv run uvicorn docsense.main:app --reload --port 8000
make web-install && make web-dev   # http://localhost:5173, /api proxied to :8000
```

Common targets: `make lint`, `make test`, `make eval`, `make web-typecheck`, `make web-build`,
`make check` (everything CI runs except the live evaluation). `make help` lists them all.

The tests that touch the database need `TEST_DATABASE_URL`, pointing at a database the tests may
wipe. Without it those tests are skipped, and `make test` reports how many.

## Configuration

Every setting is an environment variable. See `.env.example` for placeholders.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | local dev URL | PostgreSQL with pgvector. `postgres://` URLs are accepted. |
| `ADMIN_TOKEN` | unset | Bearer token for uploads and review actions. Unset means writes return 403. |
| `LLM_PROVIDER` | `fake` | `fake` (offline, deterministic) or `openrouter` (live). |
| `OPENROUTER_API_KEY` | unset | Required when `LLM_PROVIDER=openrouter`. |
| `OPENROUTER_CHAT_MODEL` | `google/gemini-3.1-flash-lite` | Chat model for extraction, classification and answers. |
| `OPENROUTER_EMBEDDING_MODEL` | `google/gemini-embedding-001` | Embedding model. Vectors are requested at 768 dimensions. |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | API base URL. |
| `LLM_DAILY_CALL_CAP` | `500` | Model calls per UTC day, enforced in the database. |
| `RATE_LIMIT_PER_MINUTE` | `30` | Questions and agent calls per client per process. |
| `PUBLIC_DAILY_QUESTIONS_PER_CLIENT` | `40` | Questions per visitor per UTC day, counted in the database. |
| `MAX_UPLOAD_BYTES` | `5242880` | Upload size limit (5 MiB). |
| `MAX_PDF_PAGES` | `30` | PDF page limit. |
| `TRUST_PROXY_HEADERS` | `false` | Use `X-Forwarded-For` for the client address. Only behind a proxy you control. |
| `DB_NULLPOOL` | `false` | Open a connection per use. Set `true` on serverless. |
| `CORS_ORIGINS` | `http://localhost:5173` | Allowed browser origins for cross-origin API calls. |

## Evaluation

`evals/` holds labelled datasets and a runner. The datasets are generated deterministically with the
samples (`make samples`) and check five things:

- **Retrieval:** does the expected section appear in the top five?
- **Answers:** answerable questions get a correct, cited answer; unanswerable ones are refused.
- **Extraction:** invoice fields, status and review reasons match the labels, including planted
  arithmetic errors, an ambiguous date, a missing currency and a duplicate.
- **Tools:** the agent calls the expected tool.
- **Injection:** an injected instruction is flagged and does not leak into an answer.

`make eval` runs the offline provider and compares the results with floors in `evals/thresholds.json`.
It writes `reports/eval-fake.json` and `.md`. Those numbers check this pipeline for regressions; they
say nothing about how a language model performs.

`make eval-live` runs the same suite through OpenRouter. It needs `OPENROUTER_API_KEY`, is capped by
`EVAL_CALL_CAP` (default 400 calls), and writes `reports/eval-openrouter.*`. Its floors sit below the
recorded run in [docs/LIVE_EVAL.md](docs/LIVE_EVAL.md).

Recorded live run on the synthetic corpus: answer correctness 0.947 (19 answerable questions), retrieval hit@5 0.947
(19 queries), extraction field accuracy 1.0 (14 documents), tool choice 1.0 (10 cases), no injected
instruction leaked (6 cases); 0.021 USD for the whole run.

## Failure modes and limitations

Full list in [docs/DESIGN.md](docs/DESIGN.md#7-failure-modes) and
[section 8](docs/DESIGN.md#8-known-limitations). The main ones:

- **Quarantine costs recall.** A section containing an injected instruction is held back whole, so a
  legitimate fact in the same section is unreachable. Measured on the sample: the sanitiser fact is
  not answered.
- **Small synthetic eval set.** The live numbers come from generated documents and tens of cases.
  They are not evidence about real restaurant paperwork.
- **Fake-provider answers are weak by design.** Its extractive answers often quote the wrong sentence.
- **Rate limits are per process.** The daily call cap is the real budget control.
- **One shared admin token.** There are no user accounts or per-person audit trail.
- **No original-file storage.** Only extracted text is kept.

## Deploying (Vercel and Neon)

The portfolio at https://saranshpandey.in shows the web app in an iframe. `frame-ancestors` in
`vercel.json` and `web/nginx.conf` allows that origin, `https://www.saranshpandey.in` and the earlier
`https://saransh-pandey.vercel.app`, and no other. The API's own responses keep
`frame-ancestors 'none'` and `X-Frame-Options: DENY`.

The orchestrator performs the deployment; this repository only prepares it. The steps:

1. **Database.** Create a Neon project and enable pgvector (the first migration runs
   `CREATE EXTENSION vector`). Copy the connection string with `sslmode=require`.
2. **Project.** Import the repository into Vercel with the repository root as the project root. The
   build settings come from `vercel.json`: `web/dist` is the static output, `api/index.py` is the
   Python function. `.python-version` selects Python 3.12. `requirements.txt` lists the runtime
   dependencies without uvicorn; regenerate it with `make requirements` after changing dependencies.
3. **Environment variables** (Production):

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | the Neon URL, `postgresql://...?sslmode=require` |
   | `DB_NULLPOOL` | `true` |
   | `TRUST_PROXY_HEADERS` | `true` |
   | `ADMIN_TOKEN` | a long random string; keep it in the Vercel secret store |
   | `LLM_PROVIDER` | `openrouter` |
   | `OPENROUTER_API_KEY` | your key (secret) |
   | `OPENROUTER_CHAT_MODEL` | optional; defaults as above |
   | `OPENROUTER_EMBEDDING_MODEL` | optional; defaults as above |
   | `LLM_DAILY_CALL_CAP` | optional; default `500` |

4. **Migrate and seed from a workstation, with the same provider as production.** Chunks record the
   embedding space they were created in, so seeding with the fake provider would make every search
   fail on the live site.

   ```bash
   DATABASE_URL='postgresql://...?sslmode=require' LLM_PROVIDER=openrouter \
   OPENROUTER_API_KEY=... make migrate seed
   ```

5. **Deploy** from the Vercel dashboard or `vercel --prod`.
6. **Check** the live site: `GET /api/health` should report `"llm_provider": "openrouter"`. Then run
   `ADMIN_TOKEN=... uv run python scripts/e2e.py --base-url https://<your-domain>`. Its checks depend on
   the live model's behaviour, so a failure there is information, not necessarily a bug.

Before step 4, run `make eval-live` once. It checks the embedding dimension and the structured-output
and tool-calling shapes against the real API.

## Project layout

```
src/docsense/   application: ingest, extraction, retrieval, qa, agent, services, llm, api
migrations/     Alembic schema (pgvector, full-text index, HNSW index)
scripts/        sample generator, seeding helpers, end-to-end checks
evals/          labelled datasets, runner, gate thresholds
web/            React + TypeScript + Vite application, served by nginx in compose
tests/          pytest suite (unit tests and database tests)
api/index.py    Vercel entrypoint
docs/DESIGN.md design decisions, verification log, failure modes
```

## Licence and data

Code: no licence has been chosen yet. Sample data: synthetic, written for this project, and labelled
as such inside each file.
