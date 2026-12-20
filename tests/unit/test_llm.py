from collections.abc import Mapping
from decimal import Decimal
from typing import Any

import pytest
from pydantic import BaseModel

from edudesk.modules.llm.base import LLMError, LLMUnavailableError, Tier, Usage
from edudesk.modules.llm.client import LLMClient, _Route
from edudesk.modules.llm.pricing import cost_usd
from edudesk.modules.observability.tracing import NoopTracer


class Out(BaseModel):
    value: str


class Stub:
    def __init__(self, name: str, fail: bool) -> None:
        self.name = name
        self.fail = fail
        self.calls = 0

    def generate(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[Any],
        max_tokens: int,
        context: Mapping[str, Any],
    ) -> tuple[Any, Usage]:
        self.calls += 1
        if self.fail:
            raise LLMError(f"{self.name} down")
        return schema(value=model), Usage(1000, 100)


def _client(*stubs: Stub) -> LLMClient:
    return LLMClient(
        [
            _Route(s, {Tier.ROUTER: "claude-haiku-5-5", Tier.ANSWER: "claude-opus-5-5"})
            for s in stubs
        ],
        NoopTracer(),
    )


def test_falls_back_to_the_next_provider() -> None:
    a, b = Stub("a", fail=True), Stub("b", fail=False)
    r = _client(a, b).generate(Tier.ANSWER, name="t", system="s", user="u", schema=Out)
    assert (r.provider, r.output.value) == ("b", "claude-opus-5-5")
    assert a.calls == b.calls == 1


def test_all_providers_down() -> None:
    with pytest.raises(LLMUnavailableError, match="a down; b down"):
        _client(Stub("a", True), Stub("b", True)).generate(
            Tier.ROUTER, name="t", system="s", user="u", schema=Out
        )


def test_cost() -> None:
    assert cost_usd("claude-opus-5-5", Usage(1_000_000, 1_000_000)) == Decimal("24")
    assert cost_usd("unknown-model", Usage(10, 10)) == 0
