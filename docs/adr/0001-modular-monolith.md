# ADR 0001: Modular monolith with a separate MCP tool server

**Status:** accepted · **Date:** 2026-12-20

## Context
The system has distinct concerns: ticket intake, knowledge retrieval, agent orchestration, tool
execution and evaluation. One engineer builds it, it must be demoable on a laptop, and it should
show how it would scale.

## Decision
One deployable Python package (`src/edudesk`) split into modules (`tenants`, `tickets`,
`knowledge`, `evals`, and later `agents`, `webhooks`). Each module owns its tables, service
functions and router. Cross-module calls go through service functions that take an explicit
`TenantContext`. The **MCP server is a separate package** (`mcp_server/`), because it is a genuine
trust boundary: agents may only reach business data through its tool contracts.

## Consequences
- \+ One repo, one CI, one migration history; no distributed transactions.
- \+ Clear seams: `knowledge` could become a retrieval service by replacing calls with HTTP.
- − Discipline is enforced by convention and review, not by the network. (Next step: an
  import-linter contract in CI.)
- Scaling is per process type (API, background worker, MCP server) rather than per module, which is
  what matters here: throughput is bound by LLM-provider rate limits, not CPU.
