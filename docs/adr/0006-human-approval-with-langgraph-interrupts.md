# ADR 0006: Human approval through LangGraph interrupts and Postgres checkpoints

**Status:** accepted · **Date:** 2026-12-20

## Context
Some fixes move money (refunds, fee corrections). An LLM must never do that alone, and the
human who approves may answer minutes or days later. Holding a process, thread or connection
open while waiting is not an option.

## Decision
- The workflow is a LangGraph `StateGraph`. State is JSON-only and checkpointed to Postgres
  (`PostgresSaver`) after every node; `thread_id` is the ticket id.
- Agents can only **propose** side-effecting tools: the call is recorded in `tool_calls` with
  status `pending_approval`; nothing runs. The `await_decision` node calls `interrupt()`, the
  run ends, and the ticket shows `awaiting_approval` in the console (plus a Slack alert).
- `POST /v1/tickets/{id}/decision` flips the ticket to `processing` with a conditional
  UPDATE (a second click or a second approver gets 409) and enqueues a resume job. The worker
  resumes the graph with `Command(resume=decision)`.
- On approval each call runs exactly once: its idempotency key is derived from ticket, tool
  and arguments, and a decided call is never decided again. Writes run in a savepoint, so a
  business-rule failure (e.g. refund above the paid amount) leaves no partial change and is
  recorded as `failed`. Rejections and failures hand the ticket to a human.
- If a worker crashes mid-run, the next attempt continues from the last checkpoint instead
  of repeating (and paying for) finished LLM steps.

## Consequences
- \+ A full audit trail: who approved what, when, with which arguments and result.
- \+ The approval wait costs nothing; any worker can resume any ticket.
- − Nodes must be safe to re-run after a crash between their DB commit and the checkpoint;
  `respond` checks the ticket status before sending, tools are idempotent.
