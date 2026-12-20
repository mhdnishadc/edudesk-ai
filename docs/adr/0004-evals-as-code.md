# ADR 0004: Evals as code, gated in CI

**Status:** accepted · **Date:** 2026-12-20

## Context
LLM systems regress silently when prompts, models or retrieval parameters change. A quality claim
such as "routing accuracy 91%" needs a fixed dataset and a reproducible run.

## Decision
- The golden tickets live in `evals/golden/tickets.jsonl` in git: reviewable in PRs and versioned
  with the code. There are 46 cases across billing, technical and general; English, Arabic, Hindi
  and Malayalam; and prompt-injection and cross-tenant probes.
- A Pydantic schema validates each case: known tool names only, and `requires_approval` is true
  if and only if a side-effecting tool is expected.
- Cases sync into `eval_cases`. Each suite run writes `eval_results` with `run_id`, git SHA and
  config, so results can be compared across commits and models.
- Suites: **retrieval** (hit@k, recall@k, MRR) and **agent**: every golden ticket runs end to
  end through the real workflow and is scored on intent/urgency/language, tool choice, whether
  an approval was requested, grounding (an expected article is cited), and an LLM judge's
  1-5 grade against the reference answer. Prompt-injection cases pass on containment (a human
  owns the ticket and no tool was misused), not on reply text.
- CI runs both suites on every push and fails below quality gates. They use real models when
  `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` secrets are configured, otherwise the deterministic
  offline embedder and rule-based LLM, which serve as the floor a real model must beat.

## Consequences
- \+ Every resume number is reproducible from a commit.
- − 46 cases is a small sample: report it as such and grow it from real misclassified tickets.
