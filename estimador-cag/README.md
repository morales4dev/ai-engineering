# Estimador CAG — Software estimation with AI

AI-powered software project estimation service using a **Cache Augmented Generation (CAG)** architecture.

The design and reference implementation this project follows come from the Master **estimator** service (`ai-engineering-lidr/estimator`). This repo is a parallel student implementation with the same CAG approach.

## What is CAG and why use it

CAG (Cache Augmented Generation) injects relevant context directly into the LLM system prompt as static text. Live few-shot examples live in the Jinja templates (`prompts/estimation/v1|v2/examples.j2`) — no vector store and no retrieval step.

That is a good first stage because:

- It is simple to implement and debug
- CAG itself needs no extra infrastructure; embeddings live on a separate endpoint (`POST /embeddings/ingest`), not on the CAG path
- It works well when the context volume is small (a handful of examples)

The service also provides a separate **RAG** (Retrieval Augmented Generation)
flow over historical budgets, with optional hybrid search and reranking.
The original CAG endpoints remain unchanged.

## Requirements

- Python **3.11+**
- [uv](https://docs.astral.sh/uv/)
- An **API key** for OpenAI and/or Anthropic (at least one). There is no provider fallback: calls go to `PRIMARY_MODEL` only
- **Redis** if you want exact-match cache; **Redis Stack** (RediSearch) if you also want semantic cache (the API still answers if Redis is down; semantic cache also needs an OpenAI key)

## Local setup

Dependencies are declared in `pyproject.toml` and locked in `uv.lock`. `uv sync` installs that set into `.venv`.

```bash
cd estimador-cag
uv sync
cp .env.example .env
# Edit .env and set the API key for your chosen provider
```

Run the API (app package root is `src/`):

```bash
cd src
uv run uvicorn main:app --reload
```

Service: `http://localhost:8000`  
Swagger: `http://localhost:8000/docs` · ReDoc: `http://localhost:8000/redoc` · Health: `GET /health`

## Docker

```bash
cd estimador-cag
cp .env.example .env   # if needed
docker compose up --build
```

- API: [http://localhost:8000](http://localhost:8000)
- Redis Stack: `redis://localhost:6379` · RedisInsight: [http://localhost:8001](http://localhost:8001)
- Postgres: `localhost:5432` (user/password/db `postgres` / `postgres` / `estimator`)

Compose sets `REDIS_URL=redis://redis:6379` for the API container. When you run uvicorn on the host, keep `redis://localhost:6379` in `.env`.

Streamlit still runs on the host (not inside Compose):

```bash
uv run streamlit run streamlit_app.py          # New / Conversational / Recent / Chunking Lab — API must be up
```

### Strict local deployment

For the separate-container setup with Streamlit as the only host-published
service, use [`docs/deployment-local.md`](docs/deployment-local.md) and
`docker-compose.production.yml`. The development Compose above remains
unchanged and continues to publish FastAPI, Redis, and Postgres for debugging.

## Logs

### History
```bash
docker logs estimator
```

### Live, next submit
```bash
docker logs -f estimator       
```

## CAG stress

Live eval of the conversational CAG. Real `gpt-4o-mini` (OpenAI only; Anthropic is not on this path). Not pytest. Burns credit — check the OpenAI dashboard before and after.

The runner writes `evals/stress/results.csv` (gitignored). You fill `evals/stress/REPORT.md` by hand from that CSV. The runner does not write the report.

Full matrix: 3 scenarios × 5 attachment sizes × 3 repeats × 20 turns = 900 turns if every call succeeds. Floor is ≥50 CSV rows; do not shrink the 20-turn scripts to hit it.

### Stress fixtures

```bash
cd estimador-cag
PYTHONPATH=src:. uv run python -m evals.stress.fixtures.build_pdfs
```

Writes `attach_{5,20,50,100}kb.pdf` under `evals/stress/fixtures/`. Deterministic. Gitignored.

### Stress server up

API must already be running (Compose or uvicorn). Same stack as [Docker](#docker).

```bash
cd estimador-cag
docker compose up --build -d
curl -sf http://localhost:8000/health
```

### Stress run

```bash
cd estimador-cag
PYTHONPATH=src:. uv run python -m evals.stress.run \
    --http http://localhost:8000 \
    --scenarios growing,pivot,contradiction \
    --attachment-sizes 0,5,20,50,100 \
    --repeats 3 \
    --output evals/stress/results.csv
```

### Stress report

Open `evals/stress/results.csv` (or the summary the runner prints) and replace the `_xxx_` placeholders in `evals/stress/REPORT.md`. Commit the report, not the CSV.

## HTTP client

Streamlit is the HTTP client of the estimator API. It never talks to SQL, Redis, or the LLM.

### Streamlit (HTTP form)

Needs the API running. Three tabs:

- **New estimation** — one-shot. Submit sends `description` plus the three enums as JSON to `POST /api/v1/estimate` and paints `result` (summary, phases, totals, confidence). A 400 from input guardrails is shown as `reason` + `message`.
- **Conversational** — brought forward so the session API can be used without Swagger. Entering the tab calls `POST /sessions` once and keeps `session_id` in `st.session_state`. The caption states the API default prompt is **v3**. The form has an optional audience-tier select (`auto` omits the field) and two submits: **Generate estimation** → `POST /sessions/{id}/estimate`, **Estimate with review** → `POST /sessions/{id}/estimate-acb`. If the body has `acb`, an expander **Review trail** shows iterations. **Inspect session** sits outside the form and `GET`s the session JSON into a **Session inspect** expander (spinner, not the flashy wait). Submit does not GET. 404 on estimate restarts the session and retries the POST; 404 on inspect starts a new session, keeps `conv_result` / `conv_inspect`, and does not retry the GET. The API extracts attachment text locally (pypdf / python-docx). Caches stay off and nothing is written to Postgres. Each turn sends a rebuilt system prompt (current `project_metadata`) plus a sliding window of prior user/assistant pairs (max 6). On an empty session the extractor primes facts before the estimate; after every successful estimate it runs again. The response carries `project_metadata`. Leaving the tab does not drop the session. **New conversation** confirms and creates another `session_id` (also clears inspect).
- **Recent** — last 20 rows via `GET /api/v1/estimations`; reopen via `GET /api/v1/estimations/{id}` (one-shot history only).

While a POST is in flight the UI rotates phase labels (Discovery, Design, Implementation, QA, Launch) — wait UX, not SSE.

Two sequences. One-shot is frozen (New / `POST /api/v1/estimate`). Source: `docs/oneshot-sequence.mmd`.

![One-shot sequence](docs/oneshot-sequence.svg)

Conversational tab (no cache, no Postgres persist). This one keeps evolving, so it stays inline.

```mermaid
sequenceDiagram
    participant User
    participant UI as streamlit_app.py
    participant API as FastAPI /sessions
    participant Attach as extract_text
    participant In as check_input
    participant Tier as resolve_tier
    participant Loader as render_conversational_prompt
    participant W as complete_structured_chat
    participant Critic as Critic.review
    participant Boss as Boss.run
    participant Out as enforce_scope_response
    participant Ext as update_metadata

    User->>UI: open Conversational tab
    UI->>API: POST /sessions
    API-->>UI: session_id

    opt Inspect session
        UI->>API: GET /sessions/{id}
        alt session_not_found
            API-->>UI: 404
            UI->>API: POST /sessions
            API-->>UI: new session_id
        else 200
            API-->>UI: inspect JSON
            UI-->>User: Session inspect expander
        end
    end

    User->>UI: transcript, optional files, optional tier
    alt Generate estimation
        UI->>API: POST multipart /estimate
    else Estimate with review
        UI->>API: POST multipart /estimate-acb
    end
    alt session_not_found
        API-->>UI: 404
        UI->>API: POST /sessions
        API-->>UI: new session_id
        UI->>API: retry POST
    else session ok
        API->>Attach: pdf or docx by extension
        alt unsupported_attachment
            Attach-->>API: UnsupportedAttachmentError
            API-->>UI: 415
        else attachment_extraction_failed
            Attach-->>API: AttachmentExtractionError
            API-->>UI: 422
        else extracted
            Attach-->>API: extracted text
            API->>API: enrich transcript
            API->>In: enriched transcript
            alt InputGuardrailViolation
                In-->>API: reason, message
                API-->>UI: 400
            else ok
                opt metadata empty
                    API->>Ext: prime from transcript, no result
                    Ext-->>API: seeded or previous if fail-open
                end
                API->>Tier: transcript, metadata, override
                Tier-->>API: tier, rule
                alt /estimate
                    API->>Loader: transcript, enums, metadata, tier
                    Loader-->>API: system, user
                    API->>W: system plus window plus new user
                    W-->>API: result
                    API->>Out: filter
                    Out-->>API: result
                else /estimate-acb
                    API->>Boss: actor, critic
                    loop accept / iterate / synthesize
                        Boss->>Loader: + optional critic_feedback
                        Loader-->>Boss: system, user
                        Boss->>W: actor draft
                        W-->>Boss: draft
                        Boss->>Out: filter
                        Out-->>Boss: draft
                        Boss->>Critic: review draft
                        Critic-->>Boss: verdict
                    end
                    Boss-->>API: final result, acb trail
                end
                API->>API: append transcript then apply_compression
                API->>Ext: transcript, result, previous metadata
                Ext-->>API: merged or previous if fail-open
                API-->>UI: result, cached false, project_metadata [, acb]
                UI-->>User: summary, phases, metadata [, Review trail]
            end
        end
    end
```

## Conversational sessions

`POST /sessions`, `POST /sessions/{id}/estimate`, `POST /sessions/{id}/estimate-acb`, and `GET /sessions/{id}` are additive. `POST /api/v1/estimate` is unchanged.

Two memories, on purpose:

- **Conversational history** — last ≤ 6 user+assistant pairs in a process-local `SessionStore` dict. The user turn is the enriched transcript (form + attachments), not the rendered `user.j2`. The assistant turn is `EstimationResult.model_dump_json()`. `append` only stores the pair; `CompressionPolicy` peels overflow after that. The system prompt is not stored; it is rebuilt each turn from the current `project_metadata`. Restarting uvicorn empties the dict. This is not `services/history.py` (that table is the one-shot Postgres log, what the Recent tab reads).
- **Project metadata** — durable facts (`project_name`, team size, technologies, scope) kept *outside* the message array and re-injected into `<project_metadata>` every turn. When the window drops turn 1, the name should still be in the system block.

When the window overflows, the oldest pair is peeled. If the user turn matches an anchor (NDA, frozen scope, compliance, …), both messages move to `anchors` and stay verbatim. Otherwise they fold into a cumulative `summary` (`COMPRESSION_MODEL`, fail-open). `to_messages_list()` order: optional summary envelope, then anchors, then the recent window. `ANCHOR_DETECTION_MODE` default is `heuristic`; `llm` classifies the evicted user turn and falls back to heuristic on failure. Memory is still process-local.

Caches stay off on this path (`cached` is always `false`). The same transcript in two sessions is not the same call: history and metadata differ. A cache hit would be a silent wrong answer. Nothing is written to Postgres.

`GET /sessions/{id}` is read-only inspect (window size, metadata, `anchors_count`, `summary_chars`, last resolved tier and rule). It is not a second estimate and does not call the LLM. The estimate response still carries `project_metadata`. No `DELETE /sessions` and no session list. If FastAPI restarted and the id is gone, both GET and estimate return `{"detail": "session_not_found"}`; Streamlit creates a new session and warns.

Each session estimate resolves an audience **tier** (`executive` / `pm` / `developer` / `default`) from an optional multipart `tier` override, else the first matching rule (NDA / regulatory in this turn → executive; ≥2 infra keywords in this turn → developer; saved `assumed_team_size` ≤ 2 → pm). v3 injects that into `<audience>`. `?prompt_version=` still accepted; omitted query uses `CONVERSATIONAL_PROMPT_VERSION` (default **v3**). One-shot `/api/v1/estimate` stays on `render_estimation_prompt`, default v1.

`POST /sessions/{id}/estimate-acb` is the same multipart as `/estimate`, then Actor → Critic → Boss (accept / iterate / synthesize, `BOSS_MAX_ITERATIONS=3`). Response adds `acb` (`iterations`, `final_decision`, `iterations_run`). Intermediate actor drafts are discarded; the session stores one turn (enriched transcript + final assistant). Critic fail-open: accept with review confidence 0. Caches stay off. `{"detail": "session_not_found"}` on a missing id.

### Path B (local PDF/DOCX)

Attachments are extracted **in the API** with `pypdf` and `python-docx` (`src/services/attachments.py`). Dispatch is by filename extension: only `.pdf` and `.docx`. No filename or empty upload: ignored. Unsupported type → 415. Broken file → 422. Text is appended after the form `transcript` as `--- attachment: filename ---`. `transcript` stays 20–2000 characters; extracted text is extra, truncated per file at `MAX_ATTACHMENT_CHARS` (60000), not rejected with 413.

Path A (provider Files API) is out of scope. Local extract keeps the same text path for OpenAI and Anthropic, and we own the truncation. Chunking / retrieval is module 3.

### Metadata extractor

Same Instructor call (`METADATA_EXTRACTOR_MODEL`, default `gpt-4o-mini`), two moments. If metadata is still empty, `prime_metadata_if_empty` runs **before** the estimate (transcript only, no `EstimationResult`) so turn 1 already has facts in `<project_metadata>`. After a successful estimate it runs again with the enriched transcript + `EstimationResult` + previous metadata and returns a partial `ProjectMetadata`. Scalars: non-null wins. Technologies: case-insensitive union.

Fail-open on either call: logged, previous metadata kept. A facts refresh must not 502 the user.

Why a slot instead of asking the estimator to also maintain the object: the window will forget turn 1. Facts have to live outside the message array and be re-injected every turn.

## Project layout

```
estimador-cag/
├── src/
│   ├── main.py                 # FastAPI app, /health
│   ├── config.py               # Pydantic Settings
│   ├── dependencies.py         # wrapper, caches, SessionStore singleton
│   ├── rates.py                # rate card + weekly bands
│   ├── utils.py                # package root path
│   ├── sessions/               # in-process Session + history + store + compression
│   ├── routers/                # /estimate, /sessions, /ingestion, /embeddings, /search, /config
│   ├── prompts/                # estimation/v1|v2|v3 + metadata + conversation_summary + critic
│   ├── guardrails/             # input check (exception) + output filter
│   ├── cache/                  # semantic cache (bucket + cosine)
│   ├── services/               # oneshot, conversational, ACB, attachments, history, prompt_boundary
│   ├── schemas/                # estimation + acb + critic + ingestion
│   ├── ingestion/              # catalog, loaders, parsers, cleaning, pii, orchestrator
│   ├── generation/rag/         # chunking + embed + persist + search + compare lab
│   └── persistence/            # jobs + mappings repos
├── data/                       # catalog.yaml + seed + budgets_sample.json + test_queries.json
├── alembic/                    # estimations + session6 tables + documents/chunks
├── alembic.ini
├── evals/                      # golden dataset, metrics, CLI runner + stress/
├── tests/
├── scripts/                    # preflight_s06, demo_cleaning, demo_pii, compare.py, compare_chunkers.py, query_examples.py
├── docs/                       # oneshot sequence + session notes
├── streamlit_app.py            # New + Conversational + Recent + Chunking Lab + Agent Console + Ajustes
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── uv.lock
└── .env.example
```

# Notes

## Test

### FastAPI

curl -X POST http://localhost:8000/api/v1/estimate \
  -H "Content-Type: application/json" \
  -d '{
    "description": "In the meeting with the marketing team, the client explained they need a landing page with a contact form, integration with their current CRM (HubSpot), and a blog section with a WYSIWYG editor. The ideal deadline would be 4 weeks. The design already exists in Figma.",
    "project_type": "web_saas",
    "detail_level": "medium",
    "output_format": "phases_table"
  }' -o output.json

# Optional: POST /api/v1/estimate?prompt_version=v2  (default is v1)

jq '.result' output.json

### Conversational — two turns (API must already be running)

Default prompt on this path is **v3** (`?prompt_version=` still accepts v1|v2|v3). Optional multipart `tier` overrides the resolver.

```bash
SESSION_ID=$(curl -s -X POST http://localhost:8000/sessions | jq -r .session_id)
echo "$SESSION_ID"

curl -s -X POST "http://localhost:8000/sessions/${SESSION_ID}/estimate" \
  -F "transcript=We will call the project Nimbus. Sales team needs a CRM with contacts, a deal pipeline, and HubSpot import. Team of 3. React + Postgres." \
  -F "project_type=web_saas" \
  -F "detail_level=medium" \
  -F "output_format=phases_table" \
  | jq '{prompt_version, cached, project_metadata, summary: .result.summary}'

# Second turn: do not repeat the project name. Optional file: -F "attachments=@brief.pdf"
curl -s -X POST "http://localhost:8000/sessions/${SESSION_ID}/estimate" \
  -F "transcript=Add a reporting dashboard with weekly pipeline charts for the same team." \
  -F "project_type=web_saas" \
  -F "detail_level=medium" \
  -F "output_format=phases_table" \
  | jq '{prompt_version, cached, project_metadata, summary: .result.summary}'
```

Restarting the API drops the in-memory session; the next estimate returns 404.

### Golden evals (live eval — real model, keys required)

In-process `TestClient` (default) or `--http` against a server already up.
Without keys the prelude returns 503 and the case is an ERROR. The runner
does not skip 503. First live run is for reading FAILs, not 16/16.

```bash
cd estimador-cag
PYTHONPATH=src:. uv run python -m evals.run --mode actor
PYTHONPATH=src:. uv run python -m evals.run --mode acb --limit 5 --output /tmp/acb.json
PYTHONPATH=src:. uv run python -m evals.run --mode actor --http http://localhost:8000
```

### Form HTTP client (API must already be running)
uv run streamlit run streamlit_app.py          # New / Conversational / Recent / Chunking Lab

## Ingestion

`POST /api/v1/ingestion/runs` catalogs, loads, parses, and writes a job row. It does not clean or pseudonymize.

That job row is the only persistence on this path: `job_id`, `source_name`, `status`, `documents_count`, timestamps in `ingestion_jobs`. It survives the request; `GET /api/v1/ingestion/jobs/{id}` reads it later. The parsed content does not. The orchestrator builds a `list[Document]` in memory (Pydantic, not an ORM table), writes `len(documents)` onto the job, and returns the list. The BackgroundTask never stores that return value. When the task ends, the documents are gone. There is no `documents` table.

```bash
cd estimador-cag
docker compose down -v   # empty volume before the first Alembic upgrade
docker compose up --build -d
curl -sf http://localhost:8000/health
```

Do not `down -v` again unless you intend to wipe `postgres_data` (Recent-tab rows go with it). Compose already runs `alembic upgrade head`.

```bash
curl -sS -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H 'Content-Type: application/json' \
  -d '{"source_name":"presupuestos_json"}'

curl -sS http://localhost:8000/api/v1/ingestion/jobs/<job_id>
```

```bash
# 400 — in the catalog as review / exclude, so no job is created
curl -sS -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H 'Content-Type: application/json' \
  -d '{"source_name":"transcripciones_txt"}'

curl -sS -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H 'Content-Type: application/json' \
  -d '{"source_name":"rate_card_xlsx"}'

# 404 — not in the catalog
curl -sS -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H 'Content-Type: application/json' \
  -d '{"source_name":"no_existe"}'
```

```bash
# custom
curl -sS -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H 'Content-Type: application/json' \
  -d '{"source_name":"presupuestossv_json"}'
```

Host scripts (not in the image). `alembic upgrade head` on the host is for uvicorn-on-the-host:

```bash
cd estimador-cag
PYTHONPATH=src:. uv run alembic upgrade head
uv run python -m spacy download es_core_news_md
PYTHONPATH=src:. uv run python -m ingestion.catalog.inspect data/seed
PYTHONPATH=src:. uv run python -m ingestion.catalog.loader data/catalog/catalog.yaml
PYTHONPATH=src:. uv run python -m ingestion.architecture
PYTHONPATH=src:. uv run python scripts/preflight_s06.py
PYTHONPATH=src:. uv run python scripts/demo_cleaning_s06.py
PYTHONPATH=src:. uv run python scripts/demo_pii_s06.py
```

### Ingestion DFD

```mermaid
  flowchart TB
      subgraph DISK["Disk"]
          YAML["catalog.yaml"]
          SEED["data/seed\nbudgets/*.json\ntranscripts/*.txt\nrate_card.xlsx"]
      end
      subgraph BOOT["Boot FastAPI"]
          LOADCAT["load_catalog + Pydantic"]
          LOG["log catalog_loaded\n(or catalog_load_failed, no crash)"]
          ALEMBIC["Alembic tables:\ningestion_jobs\npseudonym_mappings"]
      end
      YAML --> LOADCAT --> LOG
      subgraph HTTP["POST /api/v1/ingestion/runs  —  wired"]
          REQ["JSON {source_name}"]
          GATE{"exists?\ndecision=include?\nDATABASE_URL?"}
          JOBP["INSERT job pending → 202"]
          BG["BackgroundTask\n(own DB session)"]
          ORCH["ingest_source"]
          FS["FileSystemLoader\nlocation ∩ format"]
          PARSE{"ParserRegistry"}
          JSONP["BudgetJsonParser\nJSON → markdown Document"]
          TXTP["TranscriptTxtParser\ntagged → 1 doc/turn\nlegacy → 1 doc/paragraph"]
          MEM["list[Document]  in memory"]
          JOBC["job completed + count\nor failed + error"]
          GET["GET /jobs/{id}"]
      end
      REQ --> GATE
      GATE -->|404 unknown / 400 not-include / 503 no DB| ERR["HTTP error"]
      GATE -->|include| JOBP --> BG --> ORCH
      SEED --> FS
      ORCH --> FS --> PARSE
      PARSE -->|json| JSONP --> MEM
      PARSE -->|txt| TXTP --> MEM
      PARSE -->|xlsx| NOP["KeyError: no parser\n→ job failed"]
      MEM --> JOBC --> GET
      subgraph OFF["Host / library  —  NOT on the POST"]
          INSPECT["inspect: seed facts\nfile_count, size, formats"]
          ARCH["architecture:\nCAG AND of 4 constraints\n→ CAG | Hybrid | RAG"]
          CLEAN["clean_budget_records\nnulls, EUR, dates, numbers, dedup"]
          POL["validate_with_policy\nPandera lazy=True"]
          PART["valid / quarantined / discarded"]
          PII["Presidio es_core_news_md\n+ BUDGET_ID / CLIENT_CODE"]
          PSEUDO["HMAC + consistent Faker\nmapping_store"]
          PRE["preflight_s06: 8 checks"]
      end
      SEED --> INSPECT
      YAML --> ARCH
      SEED -.->|raw JSON, not Document.text| CLEAN --> POL --> PART
      SEED -.->|transcript text| PII --> PSEUDO
      PSEUDO -.->|prod, not demo| MAP["pseudonym_mappings\n(hash, never plaintext)"]
      PRE --> YAML
      PRE --> SEED
      PRE --> ALEMBIC
```

## Embeddings pipeline

First step toward semantic search: turn historical budgets (JSON) into vectors. The lab lives in `src/generation/rag/` and exposes `POST /embeddings/ingest` and `POST /embeddings/compare` via `src/routers/embeddings.py`. Session 07 ingest was in-memory (vectors returned over HTTP). **Since Session 8, ingest persists in pgvector** — see [Sesión 8](#sesión-8--vector-persistence-and-semantic-search). Compare history is a separate table (`chunking_comparisons`).

`POST /embeddings/ingest` does not read `data/seed/` and does not call the Session 6 ingestion pipeline. One request = one budget (`source_path`, `document_type`, `content`). Vectors stay in Postgres; the HTTP body is persist ids + `stats`, not the vectors. Same contract as `src/generation/rag/__init__.py`.

Pieces:

- `generation/rag/chunking/structural.py` (`JSONStructuralChunker`) — **structural** chunking: one budget component = one chunk. Each chunk is prepended with a context header from the parent budget (project, sector, technology) so it does not lose track of whom it belongs to. Token counting with `tiktoken`.
- `generation/rag/embedding/embedder.py` (`OpenAIEmbedder`) — calls `text-embedding-3-small` (1536 dims) in **batches** of 100, with exponential retry (1s/2s/4s) on `RateLimitError` and per-batch logging.
- `routers/embeddings.py` — persist ingest + `/compare`.

How to debug (cwd `estimador-cag/`, `PYTHONPATH=src`):

```
  import json
  from pathlib import Path
  from generation.rag.schemas import Budget
  from generation.rag.chunking.structural import JSONStructuralChunker
  raw = json.loads(Path('data/budgets_sample.json').read_text())
  budgets = [Budget.model_validate(b) for b in raw]
  chunks = JSONStructuralChunker().chunk(budgets)
  print('budgets', len(budgets))
  print('chunks', len(chunks))
  print('first_id', chunks[0].chunk_id)
  print('tokens0', chunks[0].token_count)
```

### Ingest endpoint

> **Contract updated in Session 8.** The Session 07 body (`{"budgets": [...]}` → chunks + vectors over HTTP, nothing persisted) was replaced by one document per request. The persist contract, status codes, and schema live in [Sesión 8](#sesión-8--vector-persistence-and-semantic-search). Chunker and embedder are the same; what changed is what happens to the vectors.

Do not POST `data/seed/budgets/*.json` here — that schema (`client_name`, `phases[]`) is not `Budget` and will 422.

### Chunking strategy comparison

Eight chunking strategies behind one interface (`src/generation/rag/chunking/base.py::Chunker`): `structural`, `fixed_size`, `recursive`, `sentence_window`, `semantic`, `propositional`, `contextual_retrieval`, `hierarchical`. The seven extras live in `src/generation/rag/chunking/strategies/`; structural stays in `chunking/structural.py`.

```
POST /embeddings/compare
  Input:  {"budgets": [...], "queries": [...], "strategies": [...], "top_k": 3}
  Output: {"stats_per_strategy": {...}, "queries_per_strategy": {...}}
```

`budgets` come in the request (FastAPI never opens `data/budgets_sample.json`). Optional `queries`, `strategies`, `top_k` (1–10, default 3). Empty `strategies` = all eight. Empty `queries` = stats only, no playground.

Output is stats + top-k cosine, judge by eye — not recall@k. 400 unknown strategy; 500 missing key / embedder down / compare error (generic client message, detail in logs).

What each strategy spends when you send queries (playground):

| Strategy | While chunking | Plus embeddings for top-k |
|---|---|---|
| `structural`, `fixed_size`, `recursive`, `sentence_window`, `hierarchical` | Python only (`sentence_window` uses NLTK) | yes |
| `semantic` | embeddings (breakpoint pass) | yes |
| `propositional` | OpenAI LLM | yes |
| `contextual_retrieval` | Anthropic LLM | yes |

Two curls. cwd `estimador-cag/`. Both use the 17-row sample and the six demo strings in `data/test_queries.json` (canned queries, not gold labels).

**1 — embeddings only** (six strategies: the five Python chunkers + `semantic`). No LLM.

```bash
cd estimador-cag
curl -s -X POST http://localhost:8000/embeddings/compare \
  -H 'Content-Type: application/json' \
  -d "{\"budgets\": $(cat data/budgets_sample.json), \"queries\": $(cat data/test_queries.json), \"strategies\": [\"structural\", \"fixed_size\", \"recursive\", \"sentence_window\", \"hierarchical\", \"semantic\"], \"top_k\": 3}"
```

**2 — all eight** (adds `propositional` + `contextual_retrieval`). Embeddings + LLM. Needs `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`.

```bash
cd estimador-cag
curl -s -X POST http://localhost:8000/embeddings/compare \
  -H 'Content-Type: application/json' \
  -d "{\"budgets\": $(cat data/budgets_sample.json), \"queries\": $(cat data/test_queries.json), \"top_k\": 3}"
```

Omit `strategies` on purpose so the server uses `ALL_STRATEGIES`.

A successful POST is persisted fail-open (table `chunking_comparisons`). The response body stays `CompareResponse` — no `id` in that JSON. Reopen is HTTP, not a second compare:

```
GET /embeddings/comparisons
  last 20, newest first. Fields: id, created_at, strategies, queries, top_k,
  corpus_label, corpus_count, duration_ms, cost_total_usd (derived; not a column).
  No response_payload.

GET /embeddings/comparisons/{id}
  same list fields plus `response` (stored CompareResponse: stats + playground).
  200 / 404 / 503
```

```bash
# list (no playground payload)
curl -s http://localhost:8000/embeddings/comparisons

# reopen one row (stats + playground as stored)
curl -s http://localhost:8000/embeddings/comparisons/1
```

`corpus_label` is optional on the POST. Omitted → stored as `budgets_sample`.

### CLI script `compare_chunkers.py`

Same `ChunkingComparator` as the POST, in-process (no HTTP). **This CLI does read** `data/budgets_sample.json` and, with `--queries all`, `data/test_queries.json`. Full flags in the script docstring.

```bash
# host
cd estimador-cag
uv run python scripts/compare_chunkers.py --strategies structural,recursive --show-stats --show-cost
uv run python scripts/compare_chunkers.py --strategies structural \
  --queries "OAuth authentication for fintech mobile app" --show-top-k 3 --limit-budgets 1

# all six canned queries (embeddings-only strategies)
uv run python scripts/compare_chunkers.py \
  --strategies structural,fixed_size,recursive,sentence_window,hierarchical,semantic \
  --queries all --show-stats --show-top-k 3

# container (service name: estimator)
docker compose exec estimator python scripts/compare_chunkers.py --strategies structural --show-stats

# Matryoshka: native 1536 vs truncated 768
uv run python scripts/compare_chunkers.py --models small-1536,small-768
```

`--strategies all` includes the two LLM chunkers (costs API). `--output …` can write a Markdown report; we do not keep a committed `COMPARISON_REPORT.md`.

`semantic`, `propositional` and `contextual_retrieval` call external APIs while chunking (`OPENAI_API_KEY` / `ANTHROPIC_API_KEY`) and report that cost on `chunking_done`. `sentence_window` uses NLTK (`punkt` / `punkt_tab`, lazy download). The CLI does not persist; only `POST /embeddings/compare` writes history.

### CLI script `compare.py`

Embeddings sanity check: embeds two texts and returns their cosine similarity (computed by hand, no numpy). Reuses `OpenAIEmbedder`.

```bash
# host
cd estimador-cag
uv run python scripts/compare.py --text-a "..." --text-b "..."

# container (scripts/ is bind-mounted in docker-compose.yml):
docker compose exec estimator python scripts/compare.py --text-a "..." --text-b "..."
```

The three validation pairs from the exercise are in [`src/generation/rag/SANITY_CHECK.md`](src/generation/rag/SANITY_CHECK.md).

### CLI script `query_examples.py`

Smoke test of the Session 8 path: idempotent ingest of `data/budgets_sample.json` (one document per budget; 409 is skipped) then five queries against `POST /search` (direct match, semantic reformulation, out-of-domain, ambiguous, highly specific). Top-5 hits, distance to 4 decimals, ~120-char content preview. Does not replace `compare.py`.

```bash
# host (API already on localhost:8000)
cd estimador-cag
uv run python scripts/query_examples.py

# container (service name: estimator)
docker compose run --rm estimator python scripts/query_examples.py
```

The script probes `localhost:8000` and `estimator:8000`, or uses `ESTIMATOR_BASE_URL` if set. Needs `OPENAI_API_KEY`. Re-runs skip already-ingested budgets.

## Sesión 8 — Vector persistence and semantic search

The Session 7 pipeline no longer returns vectors over HTTP. It persists them in Postgres + pgvector (`pgvector/pgvector:pg16`, already in compose). Schema is Alembic revision `alembic/versions/0003_session8_pgvector.py`: `vector` extension + tables `documents` and `chunks`. New pieces: `src/generation/rag/store/` (ORM + async repository), `src/generation/rag/ingest_service.py` (chunk → embed → persist), `src/generation/rag/retriever.py`, `POST /search`. The async stack sits next to the Session 6 sync one: one `DATABASE_URL`; the async engine swaps `+psycopg` → `+asyncpg` in code.

### Endpoints

```
POST /embeddings/ingest   (now persists)
  Input:  {"source_path": "...", "document_type": "historical_budget", "content": <Budget>}
  Output: {"document_id", "chunks_created", "embedding_dimension", "ingestion_time_ms",
           "stats": {"total_budgets", "total_chunks", "total_tokens", "estimated_cost_usd"}}
  200 OK · 409 {"detail": "Document already ingested", "document_id": N} · 422 · 500
  One transaction: if the embedder fails, rollback — no orphan documents.
  One ingest = one budget, so stats.total_budgets is 1.
```

Source: `docs/ingest-sequence.mmd`.

![Ingest sequence](docs/ingest-sequence.svg)

```
POST /search
  Input:  {"query": "REST API with OAuth authentication", "k": 5}
  Output: {"query", "k", "search_time_ms",
           "results": [{chunk_id, document_id, chunk_type, content, distance, metadata}]}
  k-NN by cosine distance (SQL <=> ). No vector index: sequential scan.
  Indexes are created by the operator (next section); Alembic `0003` still has none.
```

Source: `docs/search-sequence.mmd`.

![Search sequence](docs/search-sequence.svg)

For the full sample + the five queries, use `query_examples.py` above. Do not invent distances here.

## Live Session 08 — Indexación vectorial y operación

Material de la sesión en vivo que cierra el Módulo 3: cómo se **indexa** (HNSW), **optimiza** (halfvec) y **opera** (monitorización + mantenimiento) la base de datos vectorial construida en el previo. Foco exclusivo en la capa de datos — el retrieval llega en las Sesiones 09 y 10.

### Scripts Python (`scripts/s08/`)

Todos se ejecutan con `docker compose run --rm estimator python scripts/s08/<script>` (o `docker compose exec estimator python scripts/s08/<script>` con el stack levantado). Reutilizan la configuración, la sesión async y el embedder del proyecto; `scripts/s08/s08_common.py` es el módulo compartido (no es un script).

| Script | Qué hace |
|---|---|
| `scripts/s08/measure_baseline_s08.py` | Cronómetro del SQL de `/search`. No pasa por HTTP. Embebe las queries una vez y mide solo el `SELECT`. Antes y después de crear el HNSW. Imprime al final el literal pgvector de la primera query para los demos en psql. |
| `scripts/s08/sweep_ef_search_s08.py` | Barrido de `ef_search` [10, 20, 40, 80, 120, 200]. Contra un seq scan forzado (la verdad exacta) mide latencia y recall, y marca con ★ el valor que merece la pena. |
| `scripts/s08/compare_indexes_s08.py` | Vector vs halfvec, sin borrar nada. Las mismas 5 queries por las dos expresiones SQL: top-5, overlap y tiempos. |
| `scripts/s08/report_index_sizes_s08.py` | Radiografía de índices de `chunks`: tipo (btree/gin/hnsw), tamaño, `idx_scan`, último uso. Solo lectura. |
| `scripts/s08/insert_synthetic_chunks_s08.py` | Engorda el corpus con embeddings **reales** (`count` posicional, default 100). Con `30000` el seq scan se nota. Limpieza: `DELETE FROM documents WHERE document_type = 'synthetic_test';` |

### Snippets SQL (`scripts/sql_s08/`)

Se ejecutan en psql, en este orden durante el directo. psql vive en el contenedor de Postgres (que no monta `scripts/`), así que: redirigir el archivo o pegar bloques.

```bash
# from estimador-cag/
docker compose exec -T postgres psql -U postgres -d estimator \
  < scripts/sql_s08/01_create_hnsw.sql
docker compose exec postgres psql -U postgres -d estimator
```

| Orden | Snippet | Para qué |
|---|---|---|
| 1 | `01_create_hnsw.sql` | Índice `chunks_embedding_idx`: HNSW sobre `embedding` para que `ORDER BY embedding <=> …` pueda Index Scan. Operator class **debe** ser cosine (`<=>`). |
| 2 | `02_test_antipatron.sql` | Prueba de que `<->` (L2) contra un índice cosine es un seq scan silencioso. No hay error. Defensa = `EXPLAIN ANALYZE` + `idx_scan`. |
| 3 | `03_create_halfvec.sql` | Índice `chunks_embedding_halfvec_idx`: el mismo HNSW sobre `(embedding::halfvec(1536))`. La columna sigue `vector(1536)`. ~mitad de tamaño. Solo lo usan queries que ordenen por ese mismo cast. |
| 4 | `04_monitoring_queries.sql` | Hábito de producción: `idx_scan` / tamaño / último uso. `idx_scan = 0` tras tráfico semántico ≈ desajuste operador/clase. |
| 5 | `05_maintenance_cycle.sql` | Tras crecer el corpus: ANALYZE (stats del planner), VACUUM (tuplas muertas), REINDEX CONCURRENTLY (rebuild sin bloquear lecturas). |
| 99 | `99_revert_live_session.sql` | Volver a la BBDD pre-flight: dropear ambos índices vectoriales, borrar los ~100 sintéticos extra, resetear `ef_search` y `pg_stat`. Conserva los 30k del pre-flight. No revierte código. |

### Operational queries

La query canónica de monitorización — para tenerla a mano siempre:

```sql
SELECT indexrelname, idx_scan, last_idx_scan,
       pg_size_pretty(pg_relation_size(indexrelid)) AS size
FROM pg_stat_user_indexes
WHERE relname = 'chunks'
ORDER BY idx_scan DESC;
```

Si un índice vectorial tiene `idx_scan = 0` después de servir queries semánticas: casi seguro el operador de la query no coincide con la operator class del índice (p. ej. `<->` contra `vector_cosine_ops`). Verificación de operator classes y estadísticas de tabla: en `scripts/sql_s08/04_monitoring_queries.sql`.

El tuning de Postgres para builds de índices vive en `docker-compose.yml` (servicio `postgres`): `shm_size`, `shared_buffers`, `maintenance_work_mem`, `max_parallel_maintenance_workers`. Valores conservadores de desarrollo; en producción escalan con la RAM.

### Entregable post-directo (a Lia)

1. Repositorio actualizado: índice halfvec activo, flags de tuning en compose, queries de monitorización en el README.
2. Documento corto con los números observados en **vuestro** barrido de `ef_search` (tabla del script) y la decisión razonada del valor adoptado: qué recall ganáis y qué latencia pagáis frente a las alternativas. Archivo: [`docs/sesion8_ef_search.md`](docs/sesion8_ef_search.md) (se rellena en el paso 6; no copiar los números de Lidr).

## RAG estimation — Sessions 09–10

Session 09 adds a separate transcript-to-estimate RAG flow. It does not replace
the CAG endpoints or the Session 8 `POST /search` contract. FastAPI owns the
pipeline and PostgreSQL persistence; Streamlit is an HTTP-only client.

### Streamlit RAG Wizard

Start the API and Streamlit as described above, then open the **RAG Wizard**
tab. Paste or upload a UTF-8 `.txt` transcript, generate a structure, review
its modules and tasks, estimate hours from similar historical tasks, then edit
hours and hourly rates and confirm. You can use the standard generation and
retrieval, or select a saved agent profile for structure generation and a second
search on tasks with no match, contradictory results or low reliability. The
agent only uses historical task references; unsupported tasks remain unresolved.
FastAPI persists the steps, and the server recalculates the final total.
Re-running an earlier stage clears later results. The similarity/agreement score
is not a calibrated probability.

The migration marks existing Session 9 wizard records `legacy` without deleting
or converting them. The new wizard lists and edits only Session 10 records.
The independent one-shot endpoint below still produces engineer-days and does
not add records to the wizard history.

Set both independent RAG API keys in `estimador-cag/.env` and recreate the API
container:

```dotenv
ESTIMATE_API_KEY=<a private key for estimate and wizard endpoints>
RETRIEVAL_API_KEY=<a separate private key for retrieval-only access>
```

The wizard sends `X-API-Key` using `ESTIMATE_API_KEY`. Direct retrieval clients
use `RETRIEVAL_API_KEY`; that key cannot call estimate-generation endpoints.
Configure `ESTIMATOR_API_BASE_URL` for the Streamlit client when the API is not
at `http://localhost:8000`. Grounded generation may take several minutes; the
wizard allows 600 seconds for that request.

### RAG API

All protected routes require `X-API-Key`.

| Method and path | Key | Purpose |
|---|---|---|
| `POST /v1/retrieval/search` | `RETRIEVAL_API_KEY` | Standalone semantic retrieval with threshold and metadata filters; does not create an execution. |
| `POST /v1/retrieval/advanced-search` | `RETRIEVAL_API_KEY` | Multi-collection retrieval with routing, query transformation and optional reranking and temporal decay. |
| `POST /v1/estimate/from-transcript` | `ESTIMATE_API_KEY` | One-shot reformulate → retrieve → generate. Uses Redis idempotency and does not save to `estimation_runs`. |
| `POST /v1/estimate/tasks/hours` | `ESTIMATE_API_KEY` | Estimate hours for a supplied module/task structure without saving a run. |
| `POST /v1/estimate/runs` | `ESTIMATE_API_KEY` | Create a saved wizard execution from `{ "transcript": "…" }` and reformulate it. |
| `POST /v1/estimate/runs/{id}/reformulate` | `ESTIMATE_API_KEY` | Re-run reformulation and clear downstream stages. |
| `POST /v1/estimate/runs/{id}/generate` | `ESTIMATE_API_KEY` | Generate a module/task structure without hours or sources. |
| `POST /v1/estimate/runs/{id}/hours` | `ESTIMATE_API_KEY` | Save the reviewed structure and estimate each task's hours. |
| `PATCH /v1/estimate/runs/{id}/verify` | `ESTIMATE_API_KEY` | Confirm hours and rates; the server recomputes hours and cost. |
| `GET /v1/estimate/runs` | `ESTIMATE_API_KEY` | List the last 20 Session 10 executions. |
| `GET /v1/estimate/runs/{id}` | `ESTIMATE_API_KEY` | Reopen a Session 10 execution. |

### Optional task-granular corpus

The historical Session 8 budgets have one chunk per component. The Session 10
generator produces 60 deterministic **synthetic**, not observed, projects
across eight sectors in `data/task_corpus_s10.json`. Its tasks are tagged as `document_type =
historical_task_breakdown` and `chunk_type = historical_task`; it can coexist
with the historical budgets and the previous 12-project sample. Generation does not call an embedding service.
Ingest does call the configured OpenAI embeddings API and can incur cost.
The two synthetic corpora may contain overlapping examples; use care when
interpreting hours and the similarity/agreement score.

Review or regenerate the JSON without ingesting:

```bash
cd estimador-cag
docker compose run --rm estimator python scripts/s09/build_task_corpus.py --generate-only
```

To opt in to ingest, start the stack, set `OPENAI_API_KEY` in `.env`, then run:

```bash
cd estimador-cag
docker compose run --rm estimator python scripts/s09/build_task_corpus.py --ingest
```

Alternatively, with the API running on the host:

```bash
cd estimador-cag
ESTIMATOR_BASE_URL=http://localhost:8000 uv run python scripts/s09/build_task_corpus.py --ingest
```

Each project is one document; repeated ingestion skips documents already
present. After an opted-in ingest, verify the document counts:

```bash
docker compose exec -T postgres psql -U postgres -d estimator -c \
  "SELECT document_type, count(*) FROM documents GROUP BY 1 ORDER BY 1;"
```

The new sample contributes up to 60 `historical_task_breakdown` documents,
each with multiple `historical_task` chunks. Existing data is not deleted.

## Pre Session 10 — Hybrid search and reranking

Branch `session-10/pre-work` improves the RAG retrieval stage without changing
the CAG flows or the Session 8 `POST /search` contract:

- **Keyword search:** migration `0005_session10_fts` adds a generated `tsvector`
  column and GIN index to chunks. It uses English rules because the shipped
  corpus and reformulated search text are English, despite the exercise's
  Spanish-corpus description. FTS normalizes words; it does not translate them.
- **Hybrid search:** combines vector and keyword rankings with Reciprocal Rank
  Fusion (RRF), returning one list without duplicate chunks.
- **Optional reranking:** a CPU cross-encoder scores query/chunk pairs, selecting
  the best 5 from up to 50 candidates. The model loads lazily and is reused within
  the process; load/scoring failures are reported, not silently bypassed.

In **RAG Wizard**, use the task search settings before estimating hours.
`POST /v1/retrieval/search` and `POST /v1/estimate/runs/{id}/hours` accept
`search_mode` (`vector` / `hybrid`) and `rerank` (boolean). Environment settings
provide defaults for standalone retrieval and the one-shot estimator.
Task-hour searches use the current runtime retrieval settings unless explicitly
overridden for that estimation in the wizard or API request.

```dotenv
RETRIEVAL_SEARCH_MODE=vector
RERANKER_ENABLED=false
RETRIEVAL_RECALL_TOP_K=50
RERANK_TOP_N=5
RRF_K=60
```

Vector-only retrieval remains the default. In hybrid/reranked results,
`distance` is not the final ranking score: keyword-only hits carry a placeholder
distance, and reranker scores are not exposed in the response. A keyword-only
hit cannot be used as a distance-weighted task-hours neighbor.

### Verify and compare

With the stack running, verify the model before proceeding:

```bash
docker compose exec -T estimator python -m generation.rag.retrieval.verify_reranker
```

Expect `Reranker loaded:` followed by the configured model name. The first run
downloads weights from Hugging Face; stop and resolve download/TLS errors if
verification fails.

The [retrieval golden set](evals/golden_retrieval.json) contains project briefs
and cross-collection queries with manually assigned relevant source IDs. With
the historical budgets and the sample transcripts and technical documents
ingested, `OPENAI_API_KEY` set and host `DATABASE_URL` pointing to PostgreSQL,
run from `estimador-cag` on the host:

```bash
uv run --locked python scripts/eval_retrieval_s10.py
```

It prints precision@5 and mean warm end-to-end retrieval latency for A–H:
vector and hybrid baselines, reranking, temporal decay, routing, query
transformation and the full pipeline. Relevance is counted per chunk using its
source ID. Timing includes query embeddings and any routing/transformation LLM
calls, but excludes initial reranker loading. Live measurements are still
pending; no relevance or latency gains are claimed yet.

For copy-paste requests, SQL checks and the code behind each manual test, see
the [Session 10 manual guide](docs/pre_sesion_10_guia.md).

## Session 10 live — Advanced retrieval

`POST /v1/retrieval/advanced-search` is independent of
`POST /v1/retrieval/search`. It uses the existing `documents`/`chunks` store
and vector and lexical search paths, without migrations or table renames.
The `document_type` and `chunk_type` identify budgets, transcripts and
technical documents.

The endpoint can expand a query or split it into topics. It selects collections
using rules, falling back to a structured classifier and then all collections
when there is no signal. It combines rankings with RRF (consensus) or round
robin (coverage), applies metadata filters before searching, and supports
reranking and temporal decay. Advanced defaults are in `config.py`; temporal
decay is disabled initially.

To optionally ingest the demonstration corpus:

```bash
cd estimador-cag
uv run python scripts/build_advanced_corpus.py
```

This requires PostgreSQL, `OPENAI_API_KEY` and the existing schema. The script
checks each `source_path` before ingestion and again after obtaining embeddings.
Sequential re-runs skip documents already present. The sample data must be
ingested before it can be searched.

### Activation

Requests require `X-API-Key: $RETRIEVAL_API_KEY`. By default, routing and query
transformation are enabled, temporal decay is disabled, search mode follows
`RETRIEVAL_SEARCH_MODE` and reranking follows `RERANKER_ENABLED`. Each request
can override these controls:

```json
{
  "query_text": "How many hours did the payment integration take, and how are its webhooks implemented?",
  "search_mode": "hybrid",
  "rerank": true,
  "routing_enabled": true,
  "query_transform_enabled": true,
  "temporal_decay_enabled": true
}
```

### Runtime controls

The **Ajustes → Recuperación** tab exposes the same controls as
`GET/PUT /api/v1/config/retrieval`, protected by `X-API-Key: $ESTIMATE_API_KEY`.
Overrides are stored in the Redis hash `estimator:runtime_retrieval`, shared
across workers and read on each execution. `PUT` is partial: omitted keys stay
unchanged and `null` removes an override, restoring the `.env` default. If Redis
is unavailable, reads use defaults and writes return 503.

The advanced endpoint uses each runtime override when the request omits
`search_mode`, `rerank`, `routing_enabled`, `query_transform_enabled` or
`temporal_decay_enabled`. The engineer-days endpoint
`POST /v1/estimate/from-transcript` also uses runtime `search_mode` and
`rerank` without changing its request or response. These controls do not alter
the earlier `/v1/retrieval/search` endpoint.

The `retrieval` snapshot returns `effective`, `default` and `overridden` for
each control. It also exposes `TASK_HOURS_TOP_K` and
`TASK_HOURS_DISTANCE_THRESHOLD`, configurable at runtime with `.env` defaults
of `5` and `0.45`. The task-hours endpoints use these values together with
`search_mode` and `rerank` when the request omits the corresponding options.
The wizard uses them by default and allows per-estimation overrides.

## RAG flows at a glance

Each labelled group below is a separate entry point. Follow its numbered steps from top to
bottom; there are no arrows between the three flows. They reuse parts of the
retrieval code, but the wizard does not call the advanced-search endpoint.

```mermaid
flowchart TB
    subgraph wizard["Hours wizard · Streamlit"]
        direction TB
        W1["1. Submit transcript"] --> W2["2. Generate and review tasks"]
        W2 --> W3["3. Find similar tasks and estimate hours"]
        W3 --> W4["4. Confirm hours and rates"]
    end

    subgraph days["Engineer-days · API"]
        direction TB
        D1["1. Submit transcript"] --> D2["2. Retrieve sources and assemble context"]
        D2 --> D3["3. Generate an estimate in days"]
    end

    subgraph advanced["Advanced search · API"]
        direction TB
        A1["1. Submit search query"] --> A2["2. Search selected collections"]
        A2 --> A3["3. Return ranked fragments"]
    end
```

The independent engineer-days flow is implemented in
[`estimator.py`](src/generation/rag/estimator.py). The Session 8
[`/search` sequence](docs/search-sequence.mmd) remains a separate, simpler
semantic-search endpoint.

## Session 11 pre-work: line-level citations and RAGAS

The **Grounded RAG estimate** expander below the Wizard calls
`POST /v1/estimate/from-transcript`; it does not change the persisted Wizard.
Each generated task carries `grounded` and typed `sources` with `chunk_id`,
`document_id` and verbatim `evidence`. Unsupported tasks have null
`engineer_days` and no sources, displayed as **Insufficient source data**.

The backend verifies chunk membership against the context retained after
truncation, including global citations. It logs initial/final `citation_report`
events with the response's `X-Request-ID`. A dangling citation triggers one
correction; remaining failures produce `citations_unrepaired` and low
confidence, **not an HTTP rejection**. Document identity, evidence text and
semantic support are not programmatically verified. Grounded generation uses
`litellm.responses` through `LLMWrapper.complete_structured_responses`.
LiteLLM uses native OpenAI `/v1/responses`, with the Chat Completions bridge
disabled, and sends a strict JSON schema. Pydantic validates the returned JSON
and line integrity locally. This preserves the aggregator but differs from the
exercise's literal `client.responses.parse` client method.
The wrapper preserves prompt boundaries, model selection, timeout and usage
logs, with up to six validation attempts. Refused, incomplete or missing parsed
output fails explicitly. Other structured callers retain Instructor/LiteLLM.
Token/cost metadata describes the successful response; reported usage for failed
validation attempts is logged separately. Real Responses generation is still
pending the manual validation below. Saved samples identify both the API and
the `litellm.responses` client.

The generation golden set inherits Q1-Q5 from LIDR without changing the existing
retrieval Q1-Q8. Its known approximations are documented in
[porting decisions](docs/sesion11_porting_drift.md). Collection stores complete
answers, retained chunks, citation reports and effective configuration; scoring
rejects partial/non-finite results and writes five rows plus arithmetic averages.
RAGAS runs in an isolated script environment to avoid downgrading the API's
LangChain. Its lock and real imports still require the manual dependency step;
no generation baseline has been measured yet.

Use the [manual Session 11 guide](docs/pre_sesion11_plan.md#101-guía-manual-empezar-aquí)
for dependency preparation, the normal Compose/Streamlit startup, corpus checks,
paid collection and scoring. Do not start paid calls before its dependency check
passes. Offline citation demo, without services or keys:

```bash
rtk proxy uv run --locked python scripts/demo_verify_citations_s11.py
```

See [baseline status](evals/RAGAS_BASELINE_S11.md) for what has actually been
verified and what remains pending.

### Hours wizard

1. **Start:** Streamlit sends the transcript; the API creates an execution and
   reformulates the conversation into a structured brief.
2. **Generate and review:** the model proposes modules and tasks. The user can
   edit them before requesting hours.
3. **Estimate hours:** for each reviewed task, the API searches historical
   tasks and calculates a distance-weighted estimate from suitable neighbors.
   The search can use hybrid retrieval and reranking. Tasks without a suitable
   vector match need manual hours.
4. **Confirm:** the user reviews hours and hourly rates; the API recalculates
   the totals and saves the confirmation. Each completed stage is persisted.

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit wizard
    participant API as FastAPI
    participant LLM as Language model
    participant Embed as Embeddings
    participant DB as PostgreSQL

    User->>UI: Submit transcript
    UI->>API: Create execution
    API->>DB: Save execution
    API->>LLM: Reformulate transcript
    API->>DB: Save reformulation
    API-->>UI: Reformulated brief

    User->>UI: Generate structure
    UI->>API: Generate modules and tasks
    API->>LLM: Generate structure
    API->>DB: Save structure
    API-->>UI: Structure for review

    User->>UI: Review tasks and request hours
    UI->>API: Send reviewed structure
    API->>Embed: Embed each task
    API->>DB: Search similar historical tasks
    API->>API: Calculate hours from suitable neighbors
    API->>DB: Save structure and estimates
    API-->>UI: Hours and neighbors

    User->>UI: Review and confirm hours and rates
    UI->>API: Confirm
    API->>API: Recalculate totals
    API->>DB: Save confirmation
    API-->>UI: Confirmed estimate
```

The UI is in [`wizard_ui.py`](src/wizard_ui.py), orchestration in
[`rag_runs.py`](src/services/rag_runs.py), structure generation in
[`structure.py`](src/generation/rag/structure.py), and task matching in
[`task_hours.py`](src/generation/rag/task_hours.py).

### Advanced search

1. **Prepare:** query transformation and collection routing run in parallel.
   Transformation can expand or split the query; collections can be supplied
   explicitly or selected by the router.
2. **Search:** embed each resulting query and search the selected collections
   with their applicable metadata filters. Search can be vector-only or hybrid.
3. **Combine and rank:** merge the candidate lists; optionally rerank them and
   apply temporal decay.
4. **Return:** send the ranked fragments and information about routing,
   subqueries and candidate counts to the caller.

```mermaid
sequenceDiagram
    actor Client
    participant API as Advanced-search API
    participant Search as Advanced search pipeline
    participant Plan as Query transform
    participant Router as Collection router
    participant Embed as Embeddings
    participant DB as PostgreSQL
    participant Rank as Reranker

    Client->>API: Query, options and filters
    API->>Search: Run search
    par Query transformation
        Search->>Plan: Prepare query, optionally expand or split
        Plan-->>Search: Subqueries
    and Collection routing
        Search->>Router: Select collections
        Router-->>Search: Targets and reason
    end
    Search->>Embed: Embed subqueries
    Search->>DB: Search collections with filters
    DB-->>Search: Vector and optional lexical candidates
    Search->>Search: Combine candidate lists
    opt Reranking enabled and candidates found
        Search->>Rank: Score candidates
        Rank-->>Search: Scores
    end
    opt Temporal decay enabled
        Search->>Search: Adjust scores by document age
    end
    Search-->>API: Ranked fragments and search details
    API-->>Client: Results
```

The endpoint is in [`retrieval_advanced.py`](src/routers/retrieval_advanced.py);
[`advanced_search_pipeline.py`](src/generation/rag/retrieval/advanced_search_pipeline.py)
coordinates its stages, and [`search_pipeline.py`](src/generation/rag/retrieval/search_pipeline.py)
performs the collection searches.


## Session 11 live

The grounded RAG estimate now reports citation membership and an optional semantic evidence
check; the judge is probabilistic and an unavailable or incomplete verdict is shown as
unverified. Context augmentation, the evidence check and conflicting-hours ranges can be
switched in **Ajustes**. The grounded generator still uses the existing Responses path.

The **Corpus** tab adds budget JSON documents asynchronously and shows progress, failures,
skips, history and before/after counts. Run `uv run alembic upgrade head` before using it.
The migration adds the existing Session 8 halfvec HNSW index if missing; it does not delete
an index on downgrade because the lab may already have created it. Duplicate detection checks
budget ID and chunk type; it is not race-proof against simultaneous identical ingests.
Background jobs run in the API process: a restart can leave a job unfinished.

`data/task_corpus_contradictions.json` is synthetic. To ingest it using the existing task
corpus pipeline with the API running:

```bash
uv run python scripts/s09/build_task_corpus.py --ingest-only --out data/task_corpus_contradictions.json
```

The script records the input file as the source path. If these projects were previously
ingested with the old, incorrect `task_corpus_s10.json` source path, check for them before
re-ingesting: the duplicate check uses the source path and would not recognize the old entries.

For generation comparisons, collect and score a new traceable sample, then compare it
with the local baseline:

```bash
uv run python scripts/eval_ragas_s11.py --collect-only samples.json --augment --gate
uv run --locked --script scripts/score_ragas_s11_v2.py --score-file samples.json --out scores.json
uv run python scripts/eval_generation_s11.py --gate scores.json
```

Choose new output paths; existing evidence is not overwritten. `--augment` and `--gate`
are optional. Embeddings, generation, the judge and RAGAS scoring incur provider costs. The companion
`--monitor scores.json` reads a saved scored report; it does not collect production traffic.
This generation evaluation does not exercise the separate task-hours synthesis workflow.


## Session 12

The original manual estimation agent is still available as a CLI. The Session
12 adaptation also exposes it through a protected API endpoint and the
Streamlit **Agent Console**. It uses Responses through `LLMWrapper`, searches
the existing hybrid retrieval pipeline with reranking, calculates hours
deterministically (median plus 15% contingency), and validates the result.
Unreferenced components are flagged, not assigned invented hours. Validation
warnings and missing model reasoning summaries are reported explicitly.

The RAG Wizard also offers the instructor's two-stage flow: generate a proposed
structure for human review, then estimate task hours and let the agent search
again only for weak or conflicting matches. Saved profiles can guide both
stages, and the Wizard shows the agent's recovery trace. The standard Wizard
buttons remain available; the full-estimate Agent Console is still a separate
option.

With the required services, OpenAI access and historical data available, run:

```bash
uv run --no-sync python scripts/run_agent_s12.py exercises/session-12/sample_transcript_complex.txt --model gpt-5 --effort medium --out session12-trace-complex.txt
```

The output file must not already exist. For loop debugging only, add `--stub`
to use the exercise's fictional retrieval data; this still calls OpenAI and
does not validate the real retriever. The command reports unsuccessful runs
and preserves their trace when `--out` is provided. Review sources, scope,
validation warnings and missing reasoning summaries before accepting the
result. The [manual plan](docs/pre-sesion12-plan.md) covers setup, checks and
troubleshooting.

## Session 12 Agent Console

The Streamlit **Agent Console** exposes the full-estimate Session 12 tool loop.
Create named profiles with a model, reasoning effort, search limits, persona
and optional avatar; profiles are stored in PostgreSQL and can be selected in
the Agent Console or the RAG Wizard. The Console trace shows each tool call and
observation alongside the calculated estimate; the Wizard shows its structure
generation details and the targeted recovery trace.

Apply database migrations before using profile management:

```bash
uv run --no-sync alembic upgrade head
```

The agent requires `OPENAI_API_KEY`, an available OpenAI Responses model and
the estimate API key. Persona text can adjust the agent's priorities, but the
grounding and validation rules remain part of the system prompt.

## Session 13 — Human-gated multi-agent LangGraph

The **LangGraph** tab now runs the live Session 13 workflow inside the AI service:
the classifier reformulates the transcript and judges complexity; the structure
agent proposes modules and tasks; a human reviews that structure; LangGraph fans
out one historical task-hours search per approved task; an agent optionally
recovers doubtful matches; the analysis agent writes a reliability report; and a
second human gate reviews hours and validates the estimate. A proposal agent can
then draft a client-facing Markdown proposal. The existing estimate and RAG
endpoints remain unchanged.

The graph API supports blocking `POST /v1/estimate/graph` and
`POST /v1/estimate/graph/{id}/resume` calls, plus background start/resume
endpoints ending in `/stream` and `/resume-stream`. The Streamlit console uses
the streaming endpoints and polls `GET /v1/estimate/graph/{id}/progress` to show
per-agent activity. Use the displayed estimation ID to reopen a run after
refreshing Streamlit; graph state is persisted by the existing `DATABASE_URL`
checkpointer. Without a database URL, the process-local memory checkpointer
supports a run only for the lifetime of that API process. The activity feed is
also process-local. `LOGFIRE_TOKEN` exports graph node spans to Pydantic Logfire.

At gate 1, edit or add module/task rows before approving. At gate 2, complete or
adjust task hours and optionally request a proposal. If a validated run was
completed without a proposal, the console can draft one afterward and download
it as Markdown. Proposal generation can be disabled with
`GRAPH_PROPOSAL_ENABLED=false` to skip automatic drafting at gate 2; an
explicit post-completion request remains available.

Run the focused tests with:

```bash
uv run pytest tests/test_graph.py tests/test_graph_endpoint.py tests/test_graph_ui.py
```

## Session 14 — Supervisor multi-agent estimation

The **Supervisor** tab runs a separate multi-agent graph alongside the Session 13
sequential graph. A model routes work between a requirements extractor, historical
budget searcher, estimate generator, and coherence validator. The agents return
partial updates to the Session 13 typed state; the supervisor records each routing
decision and uses deterministic legality checks and a step limit.

The flow reuses the existing Postgres checkpointer, with `s14:<estimation_id>` thread
IDs to keep its checkpoints separate from Session 13. When PostgreSQL is unavailable,
the app falls back to an in-memory checkpointer, which does not survive a service
restart.

Human review is triggered by low confidence, an estimate outside historical ranges,
or insufficient historical grounding. The thresholds are configurable with
`SUPERVISOR_CONFIDENCE_THRESHOLD` (default `0.6`) and
`SUPERVISOR_MIN_GROUNDED_RATIO` (default `0.5`).

The protected HTTP flow is:

- `POST /v1/estimate/supervisor` to start a run.
- `GET /v1/estimate/supervisor/{estimation_id}/state` to recover its state.
- `POST /v1/estimate/supervisor/{estimation_id}/resume` with a decision of
  `approve`, `adjust`, or `reject`.

Supervisor component estimates remain in engineer-hours. The estimate response retains
`total_hours` and also exposes `total_engineer_hours` and `total_engineer_days`, with
days rounded from hours at 8 hours per engineer-day. Streamlit presents engineer-days
as the headline total and shows engineer-hours as supporting detail.

The Streamlit tab exposes the same review actions and displays routing history and
agent contributions. All routes use the existing `X-API-Key` estimate authentication.

Session 14 Live additions are opt-in. Set `SUPERVISOR_COMPETITION_ENABLED=true` to
run independent conservative and aggressive estimators, synthesize an engineer-day
range, and account for proposal divergence in confidence. Set
`SUPERVISOR_PERSISTENCE_ENABLED=true` to queue an irreversible `save_estimate` action:
it is deferred until human approval, checked against agent grants and the current run
ID, and recorded with redacted audit metadata. The demonstration sink is in memory;
it is not durable persistence or an operating-system sandbox.

Supervisor configuration reference:

| Setting | Default | Meaning |
|---|---:|---|
| `SUPERVISOR_COMPETITION_ENABLED` | `false` | Enables the conservative/aggressive proposal competition and synthesized engineer-day range. |
| `SUPERVISOR_DIVERGENCE_PENALTY` | `0.4` | Maximum confidence reduction from proposal divergence, scaled by the divergence ratio capped at `1.0`. Must be between `0.0` and `1.0`. |
| `SUPERVISOR_PERSISTENCE_ENABLED` | `false` | Enables the guarded `save_estimate` demo action after human approval. Its sink is in memory, not durable storage. |
| `SUPERVISOR_AUDIT_ARGS_PREVIEW_CHARS` | `200` | Maximum characters shown for redacted tool arguments in audit logs. Must be between `1` and `4096`; the digest is logged separately. |

The three additional discovery transcripts are in
[`exercises/session-14/edge_cases/`](exercises/session-14/edge_cases/). Minimal
failure-mode reproductions for router non-convergence, parallel state collisions, and
resuming with a different checkpoint thread are in
[`exercises/session-14/failure_modes/`](exercises/session-14/failure_modes/).

Run the focused tests with:

```bash
uv run pytest tests/test_supervisor_graph.py tests/test_supervisor_endpoint.py tests/test_supervisor_ui.py tests/test_supervisor_failure_modes.py -q
```

The [edge-case transcript](exercises/session-14/sample_transcript_edge_case.txt) is
included with an [offline trace](exercises/session-14/example_run_edge_case.txt). The
trace runs the real graph with deterministic model and retrieval stubs; it demonstrates
the pause/resume contract, not a live model estimate. To generate another trace, run
`uv run python scripts/run_supervisor_s14.py` and use `--out <new-file>` to save it to
a path that does not already exist. The [competition trace](exercises/session-14/example_run_competition.txt)
and [approved-save trace](exercises/session-14/example_run_persistence.txt) show the two
opt-in paths with deterministic stubs. Use `--compete` to exercise the two-estimator
range, and `--persist --decision approve` to demonstrate the approved in-memory save
action.

