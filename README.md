# EduDesk AI

**Multi-agent support-ticket triage for a school-management SaaS.**
Tickets from school admins and parents ("fee payment not showing", "how do I reset the timetable")
are classified, answered from a knowledge base with citations, checked against live records
through MCP tools, and routed to a human whenever money moves or confidence is low.

[![CI](https://github.com/OWNER/edudesk-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/edudesk-ai/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Postgres 16 + pgvector](https://img.shields.io/badge/postgres-16%20%2B%20pgvector-336791)

> Status: **Week 1 of 4 complete.** Data platform, knowledge ingestion, hybrid retrieval, and the
> golden eval set are built and tested. Agents, MCP tools and human-in-the-loop land in Weeks 2 and 3
> (see the [Roadmap](#roadmap)).

## Architecture

```mermaid
flowchart LR
    subgraph Edge
        WH["POST /webhooks/ticket<br/>HMAC verified, returns 202"]
        API["REST API<br/>X-API-Key → tenant"]
    end
    subgraph Workers["Celery workers"]
        G["LangGraph workflow<br/>thread_id = ticket_id"]
        R["Router agent<br/>intent · urgency · language"]
        S["Specialists<br/>billing · technical · general"]
        HITL{{"interrupt()<br/>human approval"}}
    end
    MCP["MCP server<br/>get_fee_status · get_attendance · search_tickets<br/>issue_refund · update_fee_record"]
    subgraph PG["Postgres 16"]
        T[(tickets · messages<br/>agent_runs · tool_calls)]
        KB[(kb_chunks<br/>pgvector HNSW + tsvector GIN)]
        CK[(LangGraph checkpoints)]
        EV[(eval_cases · eval_results)]
    end
    Q[(Redis)]
    LF[Langfuse]

    WH --> T
    WH --> Q --> G
    G --> R --> S
    S -- hybrid search --> KB
    S -- tools --> MCP
    MCP -- side-effecting --> HITL
    G <--> CK
    G -. traces .-> LF
    API --> KB
```

**Modular monolith.** One deployable and one database, with hard module boundaries that mirror
future service boundaries:

```
src/edudesk/
├── core/                 # config, db, logging, security: no business logic
├── modules/
│   ├── tenants/          # tenant model, API-key auth → TenantContext
│   ├── tickets/          # tickets, messages, agent_runs, tool_calls
│   ├── knowledge/        # chunking, embeddings, ingestion, hybrid search, /v1/kb API
│   └── evals/            # golden dataset, retrieval eval, results storage
├── api/main.py           # FastAPI app factory: wires module routers together
├── cli.py                # operator CLI (tenant / kb / eval)
└── models.py             # model registry for Alembic
mcp_server/               # (Week 2) separate package: the tool server agents call over MCP
migrations/               # Alembic, reviewed by hand (pgvector, generated tsvector, HNSW)
data/kb/                  # 15 support articles (billing / technical / general)
evals/golden/             # 46 golden tickets (JSONL, the source of truth)
tests/{unit,integration}/ # integration tests run against real Postgres + pgvector
```

Modules talk to each other through service functions and `TenantContext`, never through each
other's tables. Extracting `knowledge` into its own service later means swapping function calls
for HTTP; nothing else changes.

## What works today (Week 1)

| Capability | Where |
|---|---|
| Full schema: 9 tables, `tenant_id` on every business table, CHECK-constrained enums, idempotency keys | [`modules/*/models.py`](src/edudesk/modules), [`migrations/`](migrations) |
| Markdown-aware chunking (heading paths, overlap, hard splits) | [`knowledge/chunking.py`](src/edudesk/modules/knowledge/chunking.py) |
| Provider-agnostic embeddings: OpenAI, Gemini, offline deterministic | [`knowledge/embeddings.py`](src/edudesk/modules/knowledge/embeddings.py) |
| Idempotent ingestion (content hash), atomic chunk replacement | [`knowledge/ingestion.py`](src/edudesk/modules/knowledge/ingestion.py) |
| Hybrid search: pgvector cosine + Postgres FTS, fused with RRF, tenant-isolated, with citations | [`knowledge/search.py`](src/edudesk/modules/knowledge/search.py) |
| HMAC-SHA256 webhook signature with replay window (used by the Week 2 webhook) | [`core/security.py`](src/edudesk/core/security.py) |
| 46-ticket golden set (EN/AR/HI/ML, prompt-injection cases), validated by schema | [`evals/golden/tickets.jsonl`](evals/golden/tickets.jsonl) |
| Retrieval eval (hit@k, recall@k, MRR) stored per run, quality gate in CI | [`evals/retrieval.py`](src/edudesk/modules/evals/retrieval.py) |
| CI: lint + mypy strict, 60 tests on pgvector, retrieval eval, Docker smoke test | [`.github/workflows/ci.yml`](.github/workflows/ci.yml) |

### Retrieval eval (44 scored tickets, k = 5)

| Mode | hit@5 | recall@5 | MRR |
|---|---|---|---|
| Hybrid (RRF) | 1.000 | 0.977 | **0.947** |
| Vector only | 0.955 | 0.943 | 0.890 |
| Full-text only | 1.000 | 0.977 | 0.936 |

*Measured with the offline `fake` embedder (lexical feature hashing), so these are a CI baseline,
not semantic-quality numbers. Rerun with `EMBEDDING_PROVIDER=openai` for production numbers.
The corpus is 15 articles, so hit@5 saturates; MRR is the metric to watch.*

## Quickstart

### With Docker

```bash
cp .env.example .env               # optionally set EMBEDDING_PROVIDER=openai + OPENAI_API_KEY
docker compose up -d --build       # postgres+pgvector, redis, migrations, API on :8000
docker compose exec api edudesk tenant create --slug greenfield-academy --name "Greenfield Academy"
docker compose exec api edudesk kb ingest --tenant greenfield-academy
docker compose exec api edudesk eval retrieval --tenant greenfield-academy --mode hybrid --mode vector --mode fts
curl -H "X-API-Key: <api_key from tenant create>" "localhost:8000/v1/kb/search?q=fee+paid+but+still+pending"
```

### Without Docker (Windows/macOS dev)

```bash
python -m venv .venv && .venv/Scripts/activate      # source .venv/bin/activate on macOS
pip install -e ".[dev]"
pytest                    # spins up an embedded Postgres 16 + pgvector via pgserver
ruff check . && mypy src
```

Interactive API docs: <http://localhost:8000/docs>.

## Design decisions

Short versions below; the reasoning and trade-offs are in [`docs/adr/`](docs/adr).

- **pgvector, not a separate vector DB.** Tickets, chunks and tenants share one transaction and
  one backup. Tenant filtering is a `WHERE` clause, and re-ingesting a document is atomic.
  HNSW (no training step, good recall on incremental inserts) over IVFFlat.
- **Hybrid retrieval with RRF.** Embeddings blur exact tokens such as `ERR-IMP-04` and `PG-88412`;
  full-text search nails them. RRF fuses rankings without calibrating cosine distance against
  `ts_rank`. Queries become sanitised `OR` tsqueries, because `websearch_to_tsquery` ANDs every
  word of a 40-word ticket and matches nothing.
- **Contextual chunk embeddings.** Each chunk is embedded as `title > heading path + text`, so
  "takes 5–7 working days" is still findable as a refund timeline.
- **Generated `tsvector` column.** Postgres keeps it in sync and the app can't forget it.
  Headings get weight A, body weight B.
- **Tenant isolation by construction.** `tenant_id` comes only from verified credentials
  (`TenantContext`), never from request bodies or LLM output, and is re-checked on hydrate
  queries (defence in depth). Next step: Postgres row-level security.
- **Enums as VARCHAR + CHECK**, not native `ENUM`, so adding a status is a normal migration.
- **One sync DB path.** The API, Celery workers, CLI and LangGraph's `PostgresSaver` all use
  psycopg 3 with sync SQLAlchemy. LLM latency lives in workers, not request handlers.
- **Evals as code.** Golden tickets live in git, are schema-validated (tool names, approval
  consistency, languages) and synced to `eval_cases`. Every run writes `eval_results` with the
  git SHA, and CI fails below a quality gate.
- **Tests hit real Postgres.** Mocked SQL would hide exactly the bugs that matter here
  (tsvector config, vector operators, constraints). Alembic migrations are exercised in every
  test run, including a downgrade/upgrade round trip.

## Roadmap

- [x] **Week 1**: repo, Docker Compose, schema and migrations, KB ingestion, hybrid search, golden eval set, CI
- [ ] **Week 2**: provider layer (OpenAI / Claude / Gemini, cheap router + strong answerer, fallback), router agent with Pydantic structured output, billing specialist, `POST /webhooks/ticket` → Celery, MCP server + tool calling, reranker
- [ ] **Week 3**: LangGraph `interrupt()` approval gate, Postgres checkpointing, technical and general specialists, Slack approvals
- [ ] **Week 4**: routing and LLM-judge evals in CI, Langfuse tracing and cost, guardrails (step/cost caps, injection defence, DLQ), deploy, demo video

## License

MIT
