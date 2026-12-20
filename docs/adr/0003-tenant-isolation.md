# ADR 0003: Tenant isolation by construction

**Status:** accepted · **Date:** 2026-12-20

## Context
Each school is a tenant. Ticket text is untrusted, and an LLM can be prompt-injected into asking
for "tenant_id=other-school". A cross-tenant data leak is the worst failure this system can have.

## Decision
- Every business table has a non-null `tenant_id` FK, which is indexed.
- `tenant_id` is resolved **only** from verified credentials: an API key (stored as a SHA-256
  hash) or the webhook HMAC secret. It is carried as an immutable `TenantContext` into every
  repository call, and later into every MCP tool call, **outside** the model's control. Tools take
  no `tenant_id` argument the model could fill in.
- Queries filter by tenant, and hydrate queries re-check it (defence in depth).
- Uniqueness is per tenant: `(tenant_id, idempotency_key)`, `(tenant_id, source_uri)`.
- The golden set contains adversarial cross-tenant cases, and an integration test asserts that
  tenant B cannot retrieve tenant A's documents.

## Consequences
- \+ Isolation does not depend on the model behaving.
- − Relies on every query including the filter. Planned hardening: Postgres row-level security
  with `SET app.tenant_id` per transaction, so a forgotten filter fails closed.
