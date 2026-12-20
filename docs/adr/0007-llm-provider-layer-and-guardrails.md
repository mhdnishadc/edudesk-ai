# ADR 0007: Provider-neutral structured outputs, and guardrails in code

**Status:** accepted · **Date:** 2026-12-20

## Context
The agents must work with Claude, OpenAI or Gemini, survive a provider outage, stay cheap,
and stay safe when a ticket contains a prompt injection.

## Decision
- **Structured outputs only.** Every LLM call asks for a Pydantic model (router decision, tool
  plan, draft reply, rerank order, judge verdict) through each provider's native structured
  output (`messages.parse` for Claude, `chat.completions.parse` for OpenAI, JSON schema for
  Gemini). No free text is parsed with regexes. The schemas follow strict-mode rules (all
  fields required, nullable instead of optional, no numeric bounds), so one schema works
  everywhere.
- **Two tiers.** A cheap model (default `claude-haiku-5-5`) routes, reranks and judges; a strong
  model (default `claude-opus-5-5`) plans lookups and writes replies.
- **Fallback chain.** `LLM_FALLBACK_PROVIDERS` lists providers tried in order when the primary
  fails. If all fail the job retries with backoff, then dead-letters to a human. A model
  refusal is not retried: the ticket goes straight to a human.
- **Offline provider.** `LLM_PROVIDER=fake` runs deterministic rules over the same structured
  context. Tests, CI and demos run with no key, and evals have a floor to compare against.
- **Guardrails enforced in code**, not just in prompts (`agents/guardrails.py`):
  regex injection screening plus the router's own flag; a per-specialist tool allowlist;
  lookups only with identifiers that appear in the ticket; the requester-email lookup uses the
  ticket's sender, never an address from model output; actions only on payments and invoices
  present in fetched records and within refundable amounts and a hard refund limit; caps on
  steps and cost per ticket; redaction of third-party emails and phone numbers in replies.
  Untrusted text is wrapped in tags the system prompt marks as data.
- Every call is costed (`llm/pricing.py`), stored in `agent_runs` and, when configured,
  traced to Langfuse through its ingestion API from a background thread.

## Consequences
- \+ Swapping or mixing providers is configuration.
- \+ A jailbroken model still cannot refund, look up other families or exceed the budget.
- − Regex injection screening has false positives; they cost a human review, not a wrong action.
