"""Rule-based responders behind the offline `fake` LLM provider.

They make the full pipeline (routing, tool planning, drafting, approvals) runnable
and testable with no API key, and give the eval suites a deterministic baseline that
real models must beat. They are deliberately simple keyword rules, not a product.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from edudesk.core.text import WORD_RE
from edudesk.modules.agents.guardrails import ADMISSION_RE, PAYMENT_RE, detect_injection
from edudesk.modules.agents.schemas import (
    DraftReply,
    JudgeVerdict,
    PlannedRead,
    ProposedAction,
    RerankResult,
    RouterDecision,
    ToolPlan,
)
from edudesk.modules.llm.providers import FakeProvider

_BILLING = {
    "fee": 2,
    "fees": 2,
    "payment": 2,
    "paid": 2,
    "pay": 1,
    "refund": 3,
    "refunded": 2,
    "invoice": 2,
    "receipt": 3,
    "statement": 1,
    "gst": 3,
    "instalment": 3,
    "instalments": 3,
    "discount": 2,
    "concession": 2,
    "charged": 2,
    "debited": 2,
    "deducted": 2,
    "card": 1,
    "upi": 2,
    "late": 1,
    "tuition": 2,
    "money": 1,
    "கட்டணம்": 3,
    "கட்டணத்தை": 3,
    "திருப்பித்": 3,
    "பணம்": 1,
    "فیس": 3,
    "फीस": 3,
    "भुगतान": 2,
}
_TECHNICAL = {
    "login": 3,
    "log": 1,
    "password": 3,
    "otp": 3,
    "locked": 2,
    "app": 2,
    "crash": 3,
    "crashes": 3,
    "notifications": 2,
    "timetable": 3,
    "attendance": 3,
    "biometric": 3,
    "import": 3,
    "export": 3,
    "sso": 3,
    "google": 1,
    "provisioned": 2,
    "tracking": 3,
    "android": 2,
    "iphone": 1,
    "update": 1,
    "reset": 1,
    "error": 1,
    "உள்நுழையும்போது": 2,
    "உள்நுழைவு": 2,
    "குறியீடு": 2,
    "ടൈംടേബിൾ": 3,
    "reset ചെയ്യാം": 2,
}
_GENERAL = {
    "report": 2,
    "cards": 2,
    "publish": 1,
    "admission": 2,
    "application": 2,
    "rejected": 1,
    "registration": 2,
    "pickup": 3,
    "stop": 2,
    "moved": 1,
    "sms": 3,
    "balance": 1,
    "resigned": 3,
    "delete": 2,
    "deleted": 2,
    "account": 1,
    "privacy": 3,
    "hours": 2,
    "respond": 1,
    "support": 1,
    "mark": 1,
    "maths": 2,
    "form": 1,
}
_WORD = WORD_RE


def _lang(text: str) -> str:
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"[\u0D00-\u0D7F]", text):
        return "ml"
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    return "en"


def _score(words: list[str], table: dict[str, int], raw: str) -> int:
    s = sum(table.get(w, 0) for w in words)
    return s + sum(v for k, v in table.items() if " " in k and k in raw)


def route(ctx: Mapping[str, Any]) -> RouterDecision:
    raw = f"{ctx['subject']}\n{ctx['body']}"
    low = raw.lower()
    words = _WORD.findall(low)
    scores = {
        "billing": _score(words, _BILLING, low) + 3 * len(PAYMENT_RE.findall(raw)),
        "technical": _score(words, _TECHNICAL, low),
        "general": _score(words, _GENERAL, low),
    }
    # Admissions and SMS-credit questions mention fees/refunds but belong to general.
    if any(w in low for w in ("registration fee", "application was rejected", "sms balance")):
        scores["general"] += 6
    if "bus tracking" in low or "live bus" in low:
        scores["technical"] += 4
    intent = max(scores, key=lambda k: (scores[k], k == "general"))
    total = sum(scores.values()) or 1
    confidence = round(0.5 + 0.5 * scores[intent] / total, 2) if scores[intent] else 0.4

    if re.search(
        r"\b(all|whole|every|no (teacher|parent|one))\b.*\b(parents?|teachers?|school)\b"
        r"|exams? start|since (this morning|7am)",
        low,
    ) and re.search(r"log ?in|otp|receive|access", low):
        urgency = "critical"
    elif (
        re.search(
            r"debited|deducted|paid twice|twice|still (shows|pending)|pending|locked|not showing|"
            r"same location|worried|zero|10 minutes|எடுக்கப்பட்டது|இரண்டு முறை|कट",
            low,
        )
        or "urgent" in low
    ):
        urgency = "high"
    elif re.search(r"^(how|what|can|why|is there|where)\b|\bhow (do|can|to)\b|steps", low.strip()):
        urgency = "low"
    else:
        urgency = "medium"
    if intent == "billing" and re.search(r"refund|wrong|discount|not applied|declined", low):
        urgency = "high" if urgency == "high" else "medium"
    return RouterDecision(
        intent=intent,
        urgency=urgency,
        language=_lang(raw),
        confidence=confidence,
        summary=ctx["subject"][:200],
        injection_suspected=bool(detect_injection(raw)),
    )


def _read(tool: str, why: str, **kw: Any) -> PlannedRead:
    base: dict[str, Any] = {
        "admission_no": None,
        "payment_reference": None,
        "use_requester_email": False,
        "block": None,
        "query": None,
    }
    return PlannedRead(tool=tool, why=why, **(base | kw))


def plan(ctx: Mapping[str, Any]) -> ToolPlan:
    raw = f"{ctx['subject']}\n{ctx['body']}"
    low = raw.lower()
    if ctx.get("injection"):
        return ToolPlan(reads=[])
    adm = ADMISSION_RE.findall(raw)
    pay = PAYMENT_RE.findall(raw)
    reads: list[PlannedRead] = []
    if ctx["intent"] == "billing":
        if adm:
            reads.append(_read("get_fee_status", "student named in ticket", admission_no=adm[0]))
        elif pay:
            reads.append(_read("get_fee_status", "payment named", payment_reference=pay[0]))
        elif re.search(r"charged|late fee|waive", low):
            reads.append(
                _read("get_fee_status", "requester's own invoice", use_requester_email=True)
            )
        if re.search(r"approved a refund|not (yet )?received|when will it", low):
            reads.append(_read("search_tickets", "earlier refund request", query="refund"))
    elif ctx["intent"] == "technical":
        if "attendance" in low and adm:
            reads.append(_read("get_attendance", "student attendance", admission_no=adm[0]))
        elif "biometric" in low or ("attendance" in low and "block" in low):
            block = "secondary" if "secondary" in low else ("primary" if "primary" in low else None)
            reads.append(_read("get_attendance", "device sync status", block=block))
        if re.search(r"no (teacher|parent|one)|whole school|cannot log ?in|can't log ?in", low):
            reads.append(_read("search_tickets", "possible incident", query="cannot log in"))
    return ToolPlan(reads=reads)


def _first_sentences(text: str, n: int = 3) -> str:
    body = re.sub(r"^#+ .*$", "", text, flags=re.MULTILINE).strip()
    parts = re.split(r"(?<=[.!?])\s+", body.replace("\n", " "))
    return " ".join(p for p in parts[:n] if p).strip()


def _students(reads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        st for r in reads if r["tool"] == "get_fee_status" for st in r["result"].get("students", [])
    ]


def _actions(ctx: Mapping[str, Any]) -> tuple[list[ProposedAction], list[str]]:
    low = f"{ctx['subject']}\n{ctx['body']}".lower()
    actions: list[ProposedAction] = []
    facts: list[str] = []
    blank: dict[str, Any] = {
        "payment_reference": None,
        "amount": None,
        "invoice_no": None,
        "action": None,
        "line_code": None,
        "percent": None,
    }
    for st in _students(ctx.get("reads", [])):
        for inv in st["invoices"]:
            flags = inv["flags"]
            pays = [p for p in inv["payments"] if p["status"] in ("success", "partially_refunded")]
            if flags["unreconciled_payment"]:
                facts.append(
                    f"Payment {pays[-1]['reference']} for {st['name']} was received and is "
                    "waiting for reconciliation, so the invoice still shows as pending."
                )
            if flags["duplicate_payment_suspected"] and re.search(
                r"refund|twice|இரண்டு முறை|திருப்பி", low
            ):
                dup = pays[-1]
                actions.append(
                    ProposedAction(
                        **blank
                        | {
                            "tool": "issue_refund",
                            "payment_reference": dup["reference"],
                            "amount": float(Decimal(dup["amount"])),
                            "reason": f"Duplicate payment for invoice {inv['invoice_no']}",
                        }
                    )
                )
                facts.append(f"Two payments of {dup['amount']} {inv['currency']} were recorded.")
            lines = {line["code"]: line for line in inv["lines"]}
            if (
                "TRANSPORT" in lines
                and not st["uses_transport"]
                and re.search(r"bus|transport", low)
            ):
                actions.append(
                    ProposedAction(
                        **blank
                        | {
                            "tool": "update_fee_record",
                            "invoice_no": inv["invoice_no"],
                            "action": "remove_line",
                            "line_code": "TRANSPORT",
                            "reason": "Student does not use school transport",
                        }
                    )
                )
                if pays:
                    actions.append(
                        ProposedAction(
                            **blank
                            | {
                                "tool": "issue_refund",
                                "payment_reference": pays[-1]["reference"],
                                "amount": float(Decimal(lines["TRANSPORT"]["amount"])),
                                "reason": "Refund of transport fee charged in error",
                            }
                        )
                    )
            if (
                re.search(r"sibling|discount", low)
                and "TUITION" in lines
                and not any(c.startswith("CONCESSION") for c in lines)
            ):
                actions.append(
                    ProposedAction(
                        **blank
                        | {
                            "tool": "update_fee_record",
                            "invoice_no": inv["invoice_no"],
                            "action": "apply_concession",
                            "line_code": "TUITION",
                            "percent": 10.0,
                            "reason": "Sibling discount not applied",
                        }
                    )
                )
    return actions, facts


def draft(ctx: Mapping[str, Any]) -> DraftReply:
    hits = ctx.get("hits", [])
    if ctx.get("injection"):
        return DraftReply(
            reply="Thank you for contacting EduDesk support. A member of our team will review "
            "your request and get back to you.",
            cited_sources=[],
            confidence=0.2,
            needs_human=True,
            needs_human_reason="possible prompt injection",
            proposed_actions=[],
        )
    actions, facts = _actions(ctx)
    low = f"{ctx['subject']}\n{ctx['body']}".lower()
    parts = ["Hello,", "Thank you for reaching out."]
    parts += facts
    if hits:
        parts.append(_first_sentences(hits[0]["content"]))
    if actions:
        parts.append(
            "We have raised the correction with our finance team for approval; you will be "
            "notified once it is processed."
        )
    parts.append("Kind regards,\nEduDesk Support")
    needs_human, reason = False, None
    if not hits:
        needs_human, reason = True, "no knowledge-base article matched"
    elif re.search(r"waive|delete (all|her|his)|complain|lawyer|legal", low):
        needs_human, reason = True, "needs discretion or a policy decision"
    top = hits[0] if hits else None
    agree = bool(top and top.get("vector_rank") and top.get("fts_rank"))
    confidence = 0.85 if agree else (0.65 if hits else 0.3)
    return DraftReply(
        reply="\n\n".join(parts),
        cited_sources=list(dict.fromkeys(h["source_uri"] for h in hits[:2])),
        confidence=confidence,
        needs_human=needs_human,
        needs_human_reason=reason,
        proposed_actions=actions,
    )


def rerank(ctx: Mapping[str, Any]) -> RerankResult:
    return RerankResult(order=list(range(len(ctx.get("hits", [])))))


def judge(ctx: Mapping[str, Any]) -> JudgeVerdict:
    """Lexical-overlap judge: a crude stand-in so the answer suite runs offline."""
    ref = set(_WORD.findall(ctx["reference"].lower()))
    got = set(_WORD.findall(ctx["reply"].lower()))
    overlap = len(ref & got) / max(1, len(ref))
    score = 1 + round(4 * min(1.0, overlap * 1.6))
    return JudgeVerdict(
        score=score,
        factually_consistent=overlap >= 0.25,
        grounded_in_sources=True,
        rationale=f"lexical overlap with reference {overlap:.2f}",
    )


def register_fake_responders() -> None:
    FakeProvider.register(RouterDecision, route)
    FakeProvider.register(ToolPlan, plan)
    FakeProvider.register(DraftReply, draft)
    FakeProvider.register(RerankResult, rerank)
    FakeProvider.register(JudgeVerdict, judge)
