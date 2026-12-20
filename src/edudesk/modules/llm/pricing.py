"""USD per million tokens (input, output). Used for per-ticket cost accounting and the
cost guardrail. Claude prices are first-party API list prices; verify the others
against the provider's pricing page before relying on them for billing."""

from __future__ import annotations

from decimal import Decimal

from edudesk.modules.llm.base import Usage

_MTOK = Decimal(1_000_000)

PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-opus-5-5": (Decimal("4.00"), Decimal("20.00")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "gpt-4.1": (Decimal("2.00"), Decimal("8.00")),
    "gpt-4.1-mini": (Decimal("0.40"), Decimal("1.60")),
    "gemini-2.5-pro": (Decimal("1.25"), Decimal("10.00")),
    "gemini-2.5-flash": (Decimal("0.30"), Decimal("2.50")),
}


def cost_usd(model: str, usage: Usage) -> Decimal:
    inp, out = PRICES.get(model, (Decimal(0), Decimal(0)))
    return (usage.input_tokens * inp + usage.output_tokens * out) / _MTOK
