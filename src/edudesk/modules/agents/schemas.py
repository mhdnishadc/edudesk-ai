"""Structured outputs the agents ask the LLMs for.

Rules that keep these schemas portable across Anthropic, OpenAI and Gemini strict
structured output: every field is required (optional means `X | None`, not a
default), no numeric bounds (values are clamped in code), enums as Literals, and
no free-form dicts.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

IntentLit = Literal["billing", "technical", "general"]
UrgencyLit = Literal["low", "medium", "high", "critical"]
LanguageLit = Literal["en", "ar", "hi", "ml", "other"]
ReadToolLit = Literal["get_fee_status", "get_attendance", "search_tickets"]
WriteToolLit = Literal["issue_refund", "update_fee_record"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RouterDecision(_Strict):
    intent: IntentLit
    urgency: UrgencyLit
    language: LanguageLit
    confidence: float
    summary: str
    injection_suspected: bool


class PlannedRead(_Strict):
    tool: ReadToolLit
    admission_no: str | None
    payment_reference: str | None
    use_requester_email: bool
    block: Literal["primary", "secondary"] | None
    query: str | None
    why: str


class ToolPlan(_Strict):
    reads: list[PlannedRead]


class ProposedAction(_Strict):
    tool: WriteToolLit
    payment_reference: str | None
    amount: float | None
    invoice_no: str | None
    action: Literal["remove_line", "apply_concession", "waive_late_fee"] | None
    line_code: str | None
    percent: float | None
    reason: str


class DraftReply(_Strict):
    reply: str
    cited_sources: list[str]
    confidence: float
    needs_human: bool
    needs_human_reason: str | None
    proposed_actions: list[ProposedAction]


class RerankResult(_Strict):
    order: list[int]


class JudgeVerdict(_Strict):
    score: int  # 1-5
    factually_consistent: bool
    grounded_in_sources: bool
    rationale: str
