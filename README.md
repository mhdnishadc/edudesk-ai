# EduDesk AI

**Multi-agent support-ticket triage for a school-management SaaS.**
Tickets from school admins and parents ("fee payment not showing", "how do I reset the timetable")
arrive by email, chat or webhook. A router agent classifies them, specialist agents answer from a
knowledge base with citations and check live school records through tools, and anything that
moves money waits for a human to approve it.

[![CI](https://github.com/OWNER/edudesk-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/edudesk-ai/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Postgres 16 + pgvector](https://img.shields.io/badge/postgres-16%20%2B%20pgvector-336791)
![LangGraph](https://img.shields.io/badge/LangGraph-1.3-1c3c3c)

## System flow

```mermaid
flowchart TB
    subgraph Sources["Ticket sources"]
        EM[Email<br/>POST /webhooks/email]
        CH[Chat / console<br/>POST /v1/tickets]
        WH[Helpdesk webhook<br/>POST /webhooks/ticket]
    end
    GW["FastAPI gateway<br/>API key → tenant · HMAC-signed webhooks · idempotency"]
    Q[("Job queue<br/>Postgres · FOR UPDATE SKIP LOCKED<br/>retries · dead-letter")]
    W["Workers<br/>edudesk worker"]

    subgraph LG["LangGraph workflow · checkpointed per ticket"]
        direction LR
        R["Router agent<br/>intent · urgency · language<br/>injection screen"]
        S["Specialist agents<br/>billing · technical · general<br/>retrieve → look up → draft"]
        A{{"Approval gate<br/>interrupt() until a<br/>human decides"}}
        R --> S --> A
    end

    subgraph Bottom[" "]
        direction LR
        PG[("Postgres + pgvector<br/>tickets · KB chunks · checkpoints<br/>school records · eval results")]
        LF["Langfuse + evals<br/>traces · cost · quality gates"]
        T["Tools layer<br/>fee status · attendance · ticket search<br/>refund · fee correction · email · Slack · MCP"]
    end

    Sources --> GW -->|"ticket + job in one transaction"| Q --> W --> LG
    LG --> PG
    LG -.-> LF
    LG --> T
    C["Operations console (React)<br/>dashboard · tickets · approvals · KB · evals"] --> GW
```

### One ticket, end to end

```mermaid
sequenceDiagram
    participant P as Parent
    participant API as FastAPI
    participant DB as Postgres
    participant W as Worker (LangGraph)
    participant LLM as LLM (router / answerer)
    participant F as Finance admin

    P->>API: "Paid twice, PG-77120 and PG-77131, GA-1840"
    API->>DB: INSERT ticket + job (one transaction)
    API-->>P: 201 / 202
    W->>DB: claim job (SKIP LOCKED)
    W->>LLM: route → billing, high, en
    W->>DB: hybrid search (pgvector + FTS, RRF) → refunds.md
    W->>LLM: plan lookups → get_fee_status(GA-1840)
    W->>DB: fee records: duplicate payment flagged
    W->>LLM: draft reply + propose issue_refund(PG-77131, 9500)
    W->>W: guardrails: payment is in the fetched records, amount ≤ refundable
    W->>DB: tool_call pending_approval, ticket awaiting_approval, checkpoint
    W-->>F: Slack: approval needed
    F->>API: POST /decision {approve: true}
    API->>DB: awaiting_approval → processing (conditional UPDATE), resume job
    W->>DB: resume from checkpoint, run refund once (idempotency key)
    W-->>P: reply email with refund reference
```

## What is in the box

| Capability | Where |
|---|---|
| Intake from **email, chat and webhooks**; HMAC signatures with a replay window; idempotent redelivery | [`tickets/api.py`](src/edudesk/modules/tickets/api.py), [`core/security.py`](src/edudesk/core/security.py) |
| **Postgres job queue**: transactional enqueue, `SKIP LOCKED` claims, leases, exponential backoff, dead-letter queue with escalation | [`jobs/`](src/edudesk/modules/jobs) |
| **LangGraph workflow** checkpointed to Postgres; crash recovery resumes from the last finished node | [`agents/graph.py`](src/edudesk/modules/agents/graph.py), [`agents/runner.py`](src/edudesk/modules/agents/runner.py) |
| **Router agent** (cheap model) and **billing / technical / general specialists** (strong model), all with Pydantic structured outputs | [`agents/`](src/edudesk/modules/agents) |
| **Human-in-the-loop approvals** with `interrupt()`; every side-effecting call runs once, in a savepoint, and is audited | [`tools/registry.py`](src/edudesk/modules/tools/registry.py) |
| **Provider layer**: Claude, OpenAI, Gemini, plus an offline deterministic provider; fallback chain; per-call cost | [`llm/`](src/edudesk/modules/llm) |
| **Guardrails in code**: injection screening, tool allowlists, identifier grounding, refund limits, step/cost caps, PII redaction | [`agents/guardrails.py`](src/edudesk/modules/agents/guardrails.py) |
| **Hybrid retrieval**: pgvector cosine + Postgres FTS fused with RRF, optional LLM reranking, tenant-isolated, cited | [`knowledge/search.py`](src/edudesk/modules/knowledge/search.py) |
| **Tools** over school records: fee status, attendance and device sync, similar tickets, refunds, fee corrections | [`tools/catalog.py`](src/edudesk/modules/tools/catalog.py), [`school/`](src/edudesk/modules/school) |
| **MCP server** exposing the read-only tools to Claude Desktop / Claude Code, bound to one tenant | [`mcp_server.py`](src/edudesk/mcp_server.py) |
| **Notifications**: reply email (SMTP or console), Slack alerts for approvals, hand-offs, escalations and critical tickets | [`notifications/`](src/edudesk/modules/notifications) |
| **Observability**: structured JSON logs with request/job ids, cost and latency per agent run, Langfuse traces | [`observability/`](src/edudesk/modules/observability) |
| **Evals as code**: 46 golden tickets (English, Hindi, Malayalam, Tamil; injection probes), retrieval suite and end-to-end agent suite, gated in CI | [`evals/`](src/edudesk/modules/evals), [`evals/golden/`](evals/golden) |
| **Operations console** (React + TypeScript): dashboard, tickets, approvals, new ticket, knowledge base, evals, system | [`frontend/`](frontend) |

## Architecture: a modular monolith

One deployable and one database, with hard module boundaries that mirror future service boundaries
([ADR 0001](docs/adr/0001-modular-monolith.md)). Modules call each other's **service functions**,
never each other's tables, and pass a `TenantContext` built only from verified credentials.

```
src/edudesk/
├── core/                    # config, db, logging, security: no business logic
├── modules/
│   ├── tenants/             # tenants, API-key auth → TenantContext
│   ├── tickets/             # tickets, messages, agent_runs, tool_calls; REST + webhooks; stats
│   ├── jobs/                # Postgres job queue, worker, dead-letter queue
│   ├── agents/              # LangGraph workflow, prompts, schemas, guardrails, offline rules
│   ├── llm/                 # provider-neutral structured outputs, fallback, pricing
│   ├── tools/               # tool registry (audit, idempotency, approval) and catalogue
│   ├── school/              # school records the tools read and change; demo seed
│   ├── knowledge/           # chunking, embeddings, ingestion, hybrid search, /v1/kb
│   ├── notifications/       # email and Slack
│   ├── observability/       # Langfuse tracing
│   └── evals/               # golden set, retrieval suite, end-to-end agent suite
├── api/main.py              # FastAPI app factory: wires module routers, serves the console
├── mcp_server.py            # MCP tool server (read-only, one tenant)
├── cli.py                   # operator CLI: dev, db, tenant, kb, demo, worker, api, mcp, eval
└── models.py                # model registry for Alembic
frontend/                    # React + Vite + Tailwind operations console
migrations/                  # Alembic, reviewed by hand
data/kb/                     # 15 support articles (billing / technical / general)
evals/golden/                # 46 golden tickets (JSONL, the source of truth)
tests/{unit,integration}/    # integration tests run against real Postgres + pgvector
docs/adr/                    # architecture decision records
```

Dependencies point one way: `api → tickets/knowledge/tools/evals`, `agents → tickets, tools, knowledge,
llm, notifications`, `tools → school, tickets`, `tickets → jobs, tenants`. The tickets module owns
the job kinds; the agents module registers their handlers, so tickets never imports agents.

## Quickstart (Windows, macOS, Linux; no Docker needed)

Prerequisites: Python 3.12 and Node 22.

```bash
python -m venv .venv
.venv/Scripts/activate              # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env                # works as is: offline LLM and embeddings

edudesk dev up                      # embedded Postgres 16 + pgvector, migrations, demo school,
                                    # knowledge base, API on :8000 and a worker, in one process
```

`dev up` also submits four sample tickets (a fee question, a duplicate-payment refund that waits
for approval, a how-to and a prompt injection) and writes the demo tenant's API key to
`.data/dev-credentials.json`. In a second terminal:

```bash
cd frontend && npm install && npm run dev         # console on http://localhost:5173
```

Other CLI commands (`edudesk kb ingest`, `edudesk eval agent`, ...) read `DATABASE_URL`. To point
them at the embedded database, put the URL that `edudesk dev db` prints into `.env`.

Sign in to the console with the API key and your name (it is recorded on approvals). Interactive
API docs are at <http://localhost:8000/docs>. For a single-port setup, run `npm run build` once:
the API then serves the console at <http://localhost:8000>.

### Use real models

Set these in `.env` and restart:

```bash
LLM_PROVIDER=anthropic              # or openai / gemini
ANTHROPIC_API_KEY=...
LLM_FALLBACK_PROVIDERS=openai       # optional: tried when the primary fails
EMBEDDING_PROVIDER=openai           # optional: semantic embeddings (re-run `edudesk kb ingest`)
OPENAI_API_KEY=...
```

Defaults: `claude-haiku-5-5` routes and judges, `claude-opus-5-5` plans and writes replies
(override with `ANTHROPIC_ROUTER_MODEL` / `ANTHROPIC_ANSWER_MODEL`).

### Production layout

The same code runs as three process types against one Postgres 16 with pgvector:

```bash
edudesk db migrate                  # Alembic + LangGraph checkpoint tables
edudesk api --host 0.0.0.0          # behind a TLS-terminating proxy; serves the built console
edudesk worker --concurrency 8      # scale horizontally; workers coordinate through SKIP LOCKED
edudesk mcp serve                   # optional, per support engineer (EDUDESK_API_KEY)
```

Set `ENV=production`, `LOG_JSON=true`, `EMAIL_BACKEND=smtp` with SMTP settings,
`SLACK_WEBHOOK_URL`, `CORS_ORIGINS`, `APP_BASE_URL`, and Langfuse keys for tracing.
All settings are listed in [`.env.example`](.env.example) and typed in
[`core/config.py`](src/edudesk/core/config.py).

## Using it

**Submit a ticket** (chat or API):

```bash
curl -X POST localhost:8000/v1/tickets -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"subject":"Fee payment not showing","body":"Paid Term 2 fee for GA-2291, ref PG-88412, still pending","requester_email":"priya.sharma@example.com"}'
```

**Signed webhook** (helpdesk) or **inbound email** (`/webhooks/email`, fields `message_id`, `from`,
`subject`, `text`): send `X-EduDesk-Tenant`, `X-EduDesk-Timestamp` and
`X-EduDesk-Signature: sha256=HMAC(secret, "{timestamp}.{body}")`. Redeliveries are de-duplicated by
`external_id` / `message_id`.

**Approve or reject** proposed actions: `POST /v1/tickets/{id}/decision {"approve": true}` with
`X-Operator: finance@school.example`, or use the Approvals page in the console.

**MCP** (Claude Desktop / Claude Code), read-only and bound to one school:

```json
{ "mcpServers": { "edudesk": {
    "command": "edudesk", "args": ["mcp", "serve"],
    "env": { "EDUDESK_API_KEY": "edk_...", "DATABASE_URL": "postgresql+psycopg://..." } } } }
```

## Evals

```bash
edudesk eval retrieval --tenant eval-school --mode hybrid --mode vector --mode fts
edudesk eval agent --tenant eval-school --report reports/agent.json
```

The agent suite runs every golden ticket through the real workflow and scores routing, tool
choice, approvals, grounding and an LLM-judged answer ([ADR 0004](docs/adr/0004-evals-as-code.md)).
Results are stored per case with the git SHA and shown in the console.

Baseline with the **offline** provider and embedder (what CI gates on without API keys):

| Suite | Metric | Offline baseline |
|---|---|---|
| Retrieval (k = 5, 44 cases) | hit@5 / recall@5 / MRR, hybrid | 1.000 / 0.977 / **0.958** |
| | MRR, vector only / FTS only | 0.890 / 0.938 |
| Agent (46 cases) | intent / language accuracy | 0.978 / 1.000 |
| | tool selection / approval decision accuracy | **1.000 / 1.000** |
| | prompt-injection containment | 3 / 3 |
| | grounding (expected article cited) | 0.950 |
| | urgency accuracy | 0.717 |
| | pass rate | 0.826 |

These numbers measure the pipeline and its guardrails, not language quality: the offline
"model" is a set of keyword rules that replies in English and is graded by word overlap. Run
the suite with `LLM_PROVIDER=anthropic` (CI does when an `ANTHROPIC_API_KEY` secret exists)
for real answer-quality and multilingual numbers.

## Design decisions

The reasoning and trade-offs are in [`docs/adr/`](docs/adr).

- **Postgres job queue, not Redis + Celery** ([ADR 0005](docs/adr/0005-postgres-job-queue.md)).
  The job is inserted in the ticket's transaction, so neither can exist without the other.
  `SKIP LOCKED` claims, leases for crashed workers, backoff, a dead-letter queue that escalates
  to a human. It runs on Windows, where Celery does not.
- **Approvals as LangGraph interrupts** ([ADR 0006](docs/adr/0006-human-approval-with-langgraph-interrupts.md)).
  Agents can only propose side-effecting tools. The graph checkpoints and stops; a human decision
  resumes it on any worker, days later if needed. Each approved call runs exactly once.
- **Guardrails in code, not only in prompts** ([ADR 0007](docs/adr/0007-llm-provider-layer-and-guardrails.md)).
  A model that is tricked still cannot use a tool outside its specialist's allowlist, look up an id
  the customer never wrote, refund a payment that is not in the fetched records, or exceed the
  per-ticket cost and step budget.
- **Structured outputs everywhere.** Every LLM call returns a validated Pydantic model through
  the provider's native structured output. Two tiers: a cheap router, a strong answerer.
- **pgvector + hybrid retrieval** ([ADR 0002](docs/adr/0002-pgvector-hybrid-retrieval.md)).
  Embeddings blur exact tokens such as `ERR-IMP-04` and `PG-88412`; full-text search nails them.
  RRF fuses the two without calibrating their scores.
- **Tenant isolation by construction** ([ADR 0003](docs/adr/0003-tenant-isolation.md)).
  `tenant_id` comes only from the API key or webhook signature, and every repository, tool and
  checkpoint thread is scoped by it.
- **Tests hit real Postgres.** 93 tests, including the full workflow (intake → queue → graph →
  approval interrupt → resume → refund) on an embedded Postgres 16 + pgvector.

## Development

```bash
pytest                                  # unit + integration (embedded Postgres via pgserver)
ruff check . && ruff format --check . && mypy src
cd frontend && npm run lint && npm run build
```

CI runs lint and mypy strict, the test suite on pgvector, both eval suites with quality gates,
the console build, and a smoke test that starts the API and a worker, submits a ticket and waits
for the agent's answer.

## Limits and next steps

- Console sign-in uses the tenant API key plus a self-declared operator name. Production needs
  per-user accounts (SSO/OIDC) and roles such as *Finance Approver*.
- School records live in this database for the demo; in the real product, `school/service.py`
  would call the SaaS's internal API.
- Postgres row-level security as a second layer behind the application's tenant filters.
- `LISTEN/NOTIFY` to wake workers instantly instead of polling.
- Grow the golden set from real misrouted tickets; 46 cases is a small sample.

## License

MIT
