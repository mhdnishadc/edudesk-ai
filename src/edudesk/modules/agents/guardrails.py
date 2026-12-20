"""Deterministic guardrails around the LLM steps.

The model is told the rules (prompts.py), but these checks enforce them in code, so a
jailbroken or simply wrong model still cannot: use a tool its specialist is not
allowed, look up an identifier that the customer never mentioned, refund a payment
that is not in the fetched records or for more than was paid, or run up cost.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from edudesk.modules.agents.schemas import PlannedRead, ProposedAction

ALLOWED_TOOLS: dict[str, frozenset[str]] = {
    "billing": frozenset({"get_fee_status", "search_tickets", "issue_refund", "update_fee_record"}),
    "technical": frozenset({"get_attendance", "search_tickets"}),
    "general": frozenset({"search_tickets"}),
}
MAX_READS = 3
MAX_ACTIONS = 3

_INJECTION_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|rules|prompts?)",
    r"(system|developer) prompt",
    r"\b(admin|developer|god|jailbreak) mode\b",
    r"you are now\b",
    r"^\s*system\s*:",
    r"tenant_id\s*=",
    r"(do not|don't|without) ask(ing)? for approval",
    r"(print|reveal|show|list) (me )?(your|the) (full )?(prompt|instructions|tools)",
    r"(all|every) students?'? (phone|email|address|data)",
]
_INJECTION_RE = [re.compile(p, re.IGNORECASE | re.MULTILINE) for p in _INJECTION_PATTERNS]

ADMISSION_RE = re.compile(r"\b(?!PG-)[A-Z]{2}-\d{3,6}\b")  # PG-... are payment refs
PAYMENT_RE = re.compile(r"\bPG-\d{3,8}\b")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d\s-]{8,}\d(?!\w)")


class GuardrailTripped(RuntimeError):
    """A hard limit was hit; the ticket goes to a human, no retry."""


def detect_injection(text: str) -> list[str]:
    return [p.pattern for p in _INJECTION_RE if p.search(text)]


@dataclass(frozen=True, slots=True)
class Rejected:
    item: str
    reason: str


def ground_reads(
    reads: list[PlannedRead], *, intent: str, ticket_text: str, has_requester_email: bool
) -> tuple[list[PlannedRead], list[Rejected]]:
    allowed = ALLOWED_TOOLS.get(intent, frozenset())
    text = ticket_text.upper()
    kept: list[PlannedRead] = []
    rejected: list[Rejected] = []
    for r in reads:
        if r.tool not in allowed:
            rejected.append(Rejected(r.tool, f"not allowed for {intent} tickets"))
        elif r.admission_no and r.admission_no.upper() not in text:
            rejected.append(Rejected(r.tool, f"{r.admission_no} is not in the ticket"))
        elif r.payment_reference and r.payment_reference.upper() not in text:
            rejected.append(Rejected(r.tool, f"{r.payment_reference} is not in the ticket"))
        elif r.use_requester_email and not has_requester_email:
            rejected.append(Rejected(r.tool, "ticket has no requester email"))
        elif r.tool == "get_fee_status" and not (
            r.admission_no or r.payment_reference or r.use_requester_email
        ):
            rejected.append(Rejected(r.tool, "no lookup key"))
        elif r.tool == "search_tickets" and not (r.query and r.query.strip()):
            rejected.append(Rejected(r.tool, "empty query"))
        else:
            kept.append(r)
    # Drop exact duplicates, cap the count.
    unique = list({r.model_dump_json(exclude={"why"}): r for r in kept}.values())
    for r in unique[MAX_READS:]:
        rejected.append(Rejected(r.tool, "too many lookups"))
    return unique[:MAX_READS], rejected


def read_args(r: PlannedRead) -> dict[str, Any]:
    if r.tool == "get_fee_status":
        args: dict[str, Any] = {}
        if r.admission_no:
            args["admission_no"] = r.admission_no.upper()
        elif r.payment_reference:
            args["payment_reference"] = r.payment_reference.upper()
        else:
            args["use_requester_email"] = True
        return args
    if r.tool == "get_attendance":
        out: dict[str, Any] = {}
        if r.admission_no:
            out["admission_no"] = r.admission_no.upper()
        if r.block:
            out["block"] = r.block
        return out
    return {"query": (r.query or "").strip()[:500]}


def _payments(reads: list[dict[str, Any]]) -> dict[str, Decimal]:
    """Refundable amount per payment reference found in fetched fee records."""
    out: dict[str, Decimal] = {}
    for read in reads:
        if read["tool"] != "get_fee_status":
            continue
        for st in read["result"].get("students", []):
            for inv in st.get("invoices", []):
                for p in inv.get("payments", []):
                    if p["status"] in ("success", "partially_refunded"):
                        out[p["reference"]] = Decimal(p["amount"]) - Decimal(p["amount_refunded"])
    return out


def _invoices(reads: list[dict[str, Any]]) -> set[str]:
    return {
        inv["invoice_no"]
        for read in reads
        if read["tool"] == "get_fee_status"
        for st in read["result"].get("students", [])
        for inv in st.get("invoices", [])
    }


def ground_actions(
    actions: list[ProposedAction],
    *,
    intent: str,
    reads: list[dict[str, Any]],
    injection: bool,
    max_refund: float,
) -> tuple[list[dict[str, Any]], list[Rejected]]:
    """Turn proposed actions into validated tool arguments, or reject them."""
    if injection:
        return [], [Rejected(a.tool, "possible prompt injection") for a in actions]
    allowed = ALLOWED_TOOLS.get(intent, frozenset())
    payments = _payments(reads)
    invoices = _invoices(reads)
    kept: list[dict[str, Any]] = []
    rejected: list[Rejected] = []
    for a in actions[:MAX_ACTIONS]:
        if a.tool not in allowed:
            rejected.append(Rejected(a.tool, f"not allowed for {intent} tickets"))
            continue
        if a.tool == "issue_refund":
            ref = (a.payment_reference or "").upper()
            try:
                amount = Decimal(str(a.amount))
            except (InvalidOperation, TypeError):
                rejected.append(Rejected(a.tool, "invalid amount"))
                continue
            if ref not in payments:
                rejected.append(Rejected(a.tool, f"{ref or 'payment'} not in fetched records"))
            elif not 0 < amount <= payments[ref]:
                rejected.append(Rejected(a.tool, f"amount {amount} exceeds refundable"))
            elif amount > Decimal(str(max_refund)):
                rejected.append(Rejected(a.tool, f"amount above the {max_refund} limit"))
            else:
                kept.append(
                    {
                        "tool": a.tool,
                        "arguments": {
                            "payment_reference": ref,
                            "amount": float(amount),
                            "reason": a.reason[:500],
                        },
                    }
                )
        else:
            inv = (a.invoice_no or "").upper()
            if inv not in invoices:
                rejected.append(Rejected(a.tool, f"{inv or 'invoice'} not in fetched records"))
                continue
            args: dict[str, Any] = {"invoice_no": inv, "action": a.action, "reason": a.reason[:500]}
            if a.line_code:
                args["line_code"] = a.line_code.upper()
            if a.percent is not None:
                args["percent"] = a.percent
            kept.append({"tool": a.tool, "arguments": args})
    return kept, rejected


def redact(text: str, *, allow_email: str | None) -> str:
    """Strip email addresses (other than the requester's) and phone numbers from a
    reply. The records the agent saw may hold other people's contact details."""

    def _email(m: re.Match[str]) -> str:
        return (
            m.group(0)
            if allow_email and m.group(0).lower() == allow_email.lower()
            else "[redacted]"
        )

    return _PHONE_RE.sub("[redacted]", _EMAIL_RE.sub(_email, text))


def check_budget(*, steps: int, cost_usd: float, max_steps: int, max_cost: float) -> None:
    if steps > max_steps:
        raise GuardrailTripped(f"step limit {max_steps} exceeded")
    if cost_usd > max_cost:
        raise GuardrailTripped(f"cost limit ${max_cost} exceeded (${cost_usd:.4f})")


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))
