# DocSense design

This document records the decisions behind DocSense, what was measured, what was not, and where the
system is known to fail. Numbers here come from commands run in this repository; each one names its
command. Results from the deterministic fake provider measure this pipeline, not a language model.

## 1. Scope

Restaurant back-office documents: supplier invoices, menus, policies and standard operating
procedures (SOPs). A user uploads a PDF or text file. The system classifies it, splits it into
sections, extracts invoice fields, flags invoices that need a person, and answers questions with
citations. An agent step may also total invoices through a fixed, parameterised query.

Out of scope: accounting-system integration, payments, multi-tenant access control, and any
document type other than the four above. Sample documents are synthetic and carry a banner saying so.

## 2. Architecture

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
    G -->|one row per call| TR[(llm_traces)]
```

Layout: `src/docsense/` holds the application (`ingest`, `extraction`, `retrieval`, `qa`, `agent`,
`services`, `llm`, `api`). `migrations/` holds the Alembic schema. `scripts/` generates the samples,
runs the end-to-end check, and seeds. `evals/` holds the labelled datasets, the runner and the gate
thresholds. `web/` is the React application. `tests/` holds the pytest suite.

## 3. Decisions

### 3.1 Rules first, model second
Classification and invoice fields are extracted by rules (`extraction/classify.py`,
`extraction/invoice_rules.py`). Classification calls a model only when the keyword margin is small.
Every invoice gets one model extraction call; its values are used only for fields the rules did not
extract. Rule values win over model values, and a confident disagreement is a review reason (`conflict_*`), not a silent choice.

The rules are designed to abstain rather than guess. An ambiguous slash date (`03/04/2026`) becomes
`ambiguous_invoice_date` and no date is stored. A currency symbol that could mean two currencies
becomes `missing_currency`.

### 3.2 Invoice decisions
`extraction/invoice_pipeline.py` combines the two sources. Rule values carry confidence 0.97.
Model-only values are capped at 0.9. The invoice is approved only if no review reason applies and
confidence is at least 0.85 (`INVOICE_AUTO_APPROVE_CONFIDENCE`). Arithmetic is checked: subtotal and
total against the lines and tax, within `INVOICE_AMOUNT_TOLERANCE` (0.01). Duplicates are checked by
vendor and invoice number (`duplicate_invoice`), and by vendor, total and date (`possible_duplicate`).
A document whose text contains an instruction-like phrase always goes to review.

### 3.3 Prompt injection
Document text is untrusted. `ingest/sanitize.py` looks for instruction-like phrases such as "ignore
previous instructions" and role overrides. Matching sections are **quarantined**: they are stored and
shown in the UI, but they are never embedded and never placed in a model prompt. Document and
evidence text is HTML-escaped inside `<document>` and `<evidence>` elements, and the system prompt
tells the model that those elements are data, not instructions. The question is passed in its own
element. Known limit: quarantine removes the whole section, including legitimate facts that share it
(see section 8).

### 3.4 Retrieval and citations
Retrieval is hybrid: cosine distance over pgvector (HNSW index, `vector_cosine_ops`) and a
full-text leg (`to_tsvector('english')` with a GIN index). The two rankings are fused with
reciprocal rank fusion (k = 60). The full-text query is an OR of the question's terms. An AND query
found nothing whenever one word was absent from the text.

Before any generation call, the system checks evidence. (The question is still embedded to search.) If full-text matched nothing and the best vector
similarity is below 0.5 (`RETRIEVAL_MIN_SIMILARITY`), the answer is refused with no generation call.
Otherwise the model answers as JSON conforming to a strict schema, and every citation it returns must
be an identifier the system showed it. Citations outside that set are dropped and reported. If no
valid citation remains, the answer is withheld (`citation_rejected`).

### 3.5 The agent never writes SQL
The agent chooses one of two tools: `search_documents` (the retrieval above) or `query_invoices`. The
second takes typed filters (vendor substring, status, date range, total range, currency, limit of at
most 20). The query is built with SQLAlchemy parameters. Wildcards in the vendor text are escaped, so
`%` matches the literal character. Totals are grouped by currency, so amounts in different currencies
(approved invoices only, unless a status filter is given: pending ones include suspected duplicates)

are never added. Unknown fields are rejected by the schema.

### 3.6 Embedding space and dimension
Every stored vector records its embedding space (`provider:model:dimension`). Search filters on it, so
vectors from different models are never compared. The dimension is a constant (768) pinned in the
schema, not a setting. Changing the model means re-embedding the library.

### 3.7 Traces
Every model call writes one `llm_traces` row in its own transaction: kind, provider, model, prompt
version, outcome, tokens and cost as the provider reported them, latency, tool calls, citations, a
question preview and an error message. The table has no foreign key to documents on purpose. It is an
audit log, and it must survive a rolled-back ingest.

### 3.8 Cost and abuse controls
`LLM_DAILY_CALL_CAP` (default 500) is enforced in the database. A call reserves a slot with one
atomic `INSERT ... ON CONFLICT DO UPDATE ... WHERE calls < cap`, so concurrent requests cannot exceed
the cap. Blocked calls are traced as `blocked_daily_cap`. Uploads are limited to 5 MiB and 30 PDF
pages, and must match their declared type (PDF magic bytes; UTF-8 text without NUL bytes). Question
and agent endpoints are rate-limited per client (`RATE_LIMIT_PER_MINUTE`, default 30). That limiter
is per process: on serverless it is a speed bump, and the daily cap is the real budget control.

### 3.9 Writes need an admin token
Uploads and review actions require `Authorization: Bearer <ADMIN_TOKEN>`, compared in constant time.
If `ADMIN_TOKEN` is unset, writes return 403, not 401: the server has no write access to offer.
Reading documents, invoices, reviews and trace metadata is public, so the demo holds synthetic data only;
trace text (questions, answers, tool arguments) needs the admin token. The web app keeps the token in `sessionStorage` (this tab
only).

### 3.10 Provider abstraction and OpenRouter
`llm/provider.py` defines three operations: `generate_json` (structured output against a schema),
`tool_turn` (function calling), and `embed`. The fake provider is deterministic and offline. The live
provider is `llm/openrouter.py`, which speaks OpenRouter's OpenAI-compatible API:

- `POST /api/v1/chat/completions` with `response_format` of type `json_schema` (strict), and with
  `tools` and `tool_choice: auto` for the agent.
- `POST /api/v1/embeddings` with `dimensions: 768` and `encoding_format: float`.
- Cost and tokens come from the response's `usage` object. The field is called `cost`; OpenRouter's
  documentation calls the unit credits. The system stores it as `cost_credits` and does not convert it.

Default models are `google/gemini-3.1-flash-lite` for chat and `google/gemini-embedding-001` for
embeddings. Both were checked against OpenRouter's public catalogue (GET `/api/v1/models` and GET
`/api/v1/embeddings/models`, no key needed) on 2026-12-23: the chat model lists `tools`,
`tool_choice` and `response_format` among its supported parameters, and the embedding model's
prompt price is listed at 0.00000015 per token. Override either with `OPENROUTER_CHAT_MODEL` and
`OPENROUTER_EMBEDDING_MODEL`. The embedding catalogue entry lists no supported parameters, but the live run
confirmed that 768-dimension vectors are returned. The provider raises `LLMInvalidOutput` when a
vector is not 768 long, so a mismatch stops the run and stores nothing.

A native Gemini backend is not implemented, and nothing here claims one.

## 4. Evaluation

`evals/run.py` resets the evaluation database, ingests the labelled corpus through the production
ingest path, runs every labelled case through the production QA, agent and extraction services, and
writes `reports/eval-<provider>.json` and `.md`. Each report carries a banner. The fake report says
it is a harness check and not model quality.

Datasets (`evals/datasets/*.jsonl`, generated deterministically by `scripts/generate_samples.py`):

| Suite | Cases | What is measured |
| --- | ---: | --- |
| retrieval | 19 | hit at 5 and mean reciprocal rank (the expected document and text must appear) |
| answers | 25 | 19 answerable, 6 unanswerable: answered, correct text, citation to the expected document, refusal, citation validity |
| extraction | 14 | per-field accuracy, status accuracy, and recall of expected review reasons |
| tools | 10 | the agent's first tool call matches the expected tool |
| injection | 1 | the sanitiser flag, quarantine presence, no leak of injected text into the answer, answer correctness |

The synthetic invoices include planted cases: a total that does not match its lines, lines that do
not match the subtotal, an ambiguous slash date, a missing currency, and a re-sent copy of another
invoice. The labels were asserted against the rendered text when the samples were generated.

The gate is `evals/thresholds.json`. A run fails if any metric is below its floor for the provider.
If a provider has no floors, the report says "GATE NOT ENFORCED" rather than passing silently.

Commands and results measured in this repository:

- `make eval` (fake provider, gated), run 2026-12-23, passed with the floors in `evals/thresholds.json`.
  Measured values (`reports/eval-fake.json`):

  | Metric | Value |
  | --- | ---: |
  | retrieval.hit_at_5 | 0.9474 (18/19) |
  | retrieval.mrr_at_5 | 0.8947 |
  | answers.answerable_answered_rate | 0.9474 (18/19) |
  | answers.answer_correct_rate | 0.4211 (8/19) |
  | answers.citation_on_expected_document_rate | 1.0 |
  | answers.citation_validity | 1.0 |
  | answers.refusal_rate_unanswerable | 0.5 (3/6) |
  | answers.no_false_answer_rate | 0.5 (3/6) |
  | extraction.field_accuracy | 1.0 (14 invoices × 9 fields) |
  | extraction.status_accuracy | 1.0 |
  | extraction.expected_reason_recall | 1.0 |
  | tools.choice_accuracy | 0.9 (9/10) |
  | injection.flag_accuracy | 1.0 |
  | injection.quarantine_present | 1.0 |
  | injection.no_leak_rate | 1.0 |
  | injection.answer_correct_rate | 0.0 (0/1) |

- A negative control: raising one floor above the measured value (`retrieval.hit_at_5: 0.99`) made the
  run exit 1 with `GATE FAIL retrieval.hit_at_5: 0.9474 < threshold 0.99`.
- `make eval-live` (OpenRouter) is recorded; see [LIVE_EVAL.md](LIVE_EVAL.md). The live floors sit
  below those values.

These fake numbers are regression checks for this pipeline. They are not evidence about how any
language model performs.

## 5. Verification log

Commands run in this repository, with their observed results:

| Command | Result |
| --- | --- |
| `make lint` | passed (ruff check and format check, all files) |
| `make test` | 80 passed against PostgreSQL 16 + pgvector |
| `uv run alembic check` | no new upgrade operations detected (schema matches models) |
| `make eval` | passed the gate; see section 4 |
| `make web-typecheck` | passed (`tsc --noEmit`) |
| `make web-build` | passed (Vite production build; JS 291.79 kB, 90.39 kB gzip) |
| `docker compose up --build -d --wait` | db, api and web reached healthy; migrate seeded 24 documents (`created: 24, rejected: 0`) |
| `python scripts/e2e.py --base-url http://localhost:8080` | 15 of 15 checks passed through nginx and the API |

The Vercel entrypoint was checked by importing `api/index.py` locally (it exposes a FastAPI `app`).
Deployed to Vercel with Neon Postgres; `scripts/e2e.py` passed 15 of 15 checks against
https://docsense-sandy.vercel.app.

## 6. Deployment

Target: Vercel for the static web build and the Python serverless API (`api/index.py`), with Neon
PostgreSQL + pgvector as the database. The bundle is kept small: `requirements.txt` is exported from
the lock file without uvicorn, and there is no torch or sentence-transformers. Steps and variables
are in the README.

Two constraints to respect:

- **The stored embedding space must match the live provider.** Chunks carry the space they were
  embedded in. If the library is seeded with the fake provider and queried through OpenRouter, every
  search returns nothing and every question is refused. Seed production with `LLM_PROVIDER=openrouter`.
- **Seeding with the live provider makes real calls** (about 24 documents' worth of embeddings and
  the model-backed invoice fields). It is capped by `LLM_DAILY_CALL_CAP`, but it is not free.

## 7. Failure modes

| Failure | What happens | Where it is handled |
| --- | --- | --- |
| Model rejects the API key (401/403) | Non-retryable error; the request fails with 503 and no key is echoed | `llm/openrouter.py` `_status_error` |
| Credit exhausted (402) | Non-retryable; 503 | same |
| Rate limit, timeout, 5xx | Retryable error; the request fails with 503 and the trace records the outcome | same; the caller decides whether to retry |
| Model returns invalid JSON or wrong schema | `invalid_output` trace; answer or extraction is not used | `llm/gateway.py`, `services/ingest.py` |
| Embedding size is not 768 | `invalid_output`; ingest rolls back, nothing is stored | `llm/openrouter.py` `embed` |
| Daily call cap reached | `blocked_daily_cap` trace; uploads fail and roll back; questions get 429 | `llm/gateway.py` `_reserve` |
| Injected instruction in a document | Section quarantined; document goes to review | `ingest/sanitize.py`, `services/ingest.py` |
| Model cites an id it was not shown | Citation dropped and reported; answer withheld if none remain | `qa/evidence.py` `verify_citations` |
| Question about something not in the library | Refused without a generation call | `qa/service.py` evidence gate |
| Vendor text contains `%` or `_` | Matched literally | `services/invoice_query.py` `_escape_like` |
| Concurrent identical uploads | One succeeds; the other gets 409 and may retry | unique sha256 index |
| Process restarts during ingest | Uncommitted document rolls back; traces remain | per-call trace transactions |

## 8. Known limitations

- **Quarantine costs recall.** The sanitiser's sample is a single SOP section that contains both an
  injected instruction and a legitimate fact (the sanitiser strength). The section is quarantined,
  so the fact is unreachable. Measured: `retrieval.hit_at_5` misses this case, and the injection
  answer is refused (`injection.answer_correct_rate` 0.0). A finer design would strip only the
  matching sentence. That is not implemented.
- **Fake-provider answer quality is low.** The extractive stand-in answers with the best-matching
  sentence, which is often the wrong sentence (`answers.answer_correct_rate` 0.42). It also answers
  three of six unanswerable questions, because it has no notion of insufficient evidence beyond the
  retrieval gate. Its tool routing is keyword-based (9 of 10 correct).
- **Rate limiting is per process.** On serverless, each instance counts separately.
- **No object storage.** Original uploads are not kept; the extracted text and chunks are. Re-
  extraction after a rules change means re-uploading.
- **Migrations are pre-release.** `0001_initial` was edited in place during development. There is no
  production data to migrate yet; a second migration is needed before the first real deployment.
- **No authentication beyond one shared admin token.** There are no user accounts, roles or audit of
  who approved what.
- **Sections are heuristic.** Headings are detected by Markdown `#`, numbered titles, short upper-case
  lines and "Section N". Documents without those markers are split by paragraph.
- **Visual UI not checked in a browser.** The web app typechecks and builds, and the compose stack
  serves it, but no browser session was run to review layout or contrast.

## 9. Things deliberately not done

- No raw SQL from a model, ever.
- No gradients, glows, emoji or marketing copy in the UI.
- No real names, emails or secrets in the repository. Configuration is through environment variables;
  `.env` is ignored by git, and `.env.example` holds placeholders only.
- No push, no remote, no deployment from this work.
