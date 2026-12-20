"""LLMClient: picks the model for a tier, falls back across providers, measures cost
and latency, and reports every generation to the tracer."""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

from edudesk.core.config import LLMProvider, Settings, get_settings
from edudesk.core.logging import get_logger
from edudesk.modules.llm.base import (
    ChatProvider,
    LLMError,
    LLMResult,
    LLMUnavailableError,
    Tier,
)
from edudesk.modules.llm.pricing import cost_usd
from edudesk.modules.llm.providers import (
    AnthropicProvider,
    FakeProvider,
    GeminiProvider,
    OpenAIProvider,
)
from edudesk.modules.observability.tracing import Tracer, get_tracer

log = get_logger(__name__)

MAX_TOKENS = {Tier.ROUTER: 1024, Tier.ANSWER: 4096}


@dataclass(frozen=True, slots=True)
class _Route:
    provider: ChatProvider
    models: dict[Tier, str]


def _build(provider: LLMProvider, s: Settings) -> _Route:
    def key(secret: object, env: str) -> str:
        if secret is None:
            raise LLMError(f"{env} is required for LLM provider {provider.value}")
        return secret.get_secret_value()  # type: ignore[attr-defined, no-any-return]

    match provider:
        case LLMProvider.FAKE:
            return _Route(FakeProvider(), {Tier.ROUTER: "fake-router", Tier.ANSWER: "fake-answer"})
        case LLMProvider.ANTHROPIC:
            return _Route(
                AnthropicProvider(
                    key(s.anthropic_api_key, "ANTHROPIC_API_KEY"),
                    timeout=s.llm_timeout_seconds,
                    max_retries=s.llm_max_retries,
                ),
                {Tier.ROUTER: s.anthropic_router_model, Tier.ANSWER: s.anthropic_answer_model},
            )
        case LLMProvider.OPENAI:
            return _Route(
                OpenAIProvider(
                    key(s.openai_api_key, "OPENAI_API_KEY"),
                    timeout=s.llm_timeout_seconds,
                    max_retries=s.llm_max_retries,
                ),
                {Tier.ROUTER: s.openai_router_model, Tier.ANSWER: s.openai_answer_model},
            )
        case LLMProvider.GEMINI:
            return _Route(
                GeminiProvider(
                    key(s.gemini_api_key, "GEMINI_API_KEY"), timeout=s.llm_timeout_seconds
                ),
                {Tier.ROUTER: s.gemini_router_model, Tier.ANSWER: s.gemini_answer_model},
            )
    raise LLMError(f"unknown provider {provider}")


class LLMClient:
    def __init__(self, routes: list[_Route], tracer: Tracer) -> None:
        if not routes:
            raise LLMError("no LLM providers configured")
        self._routes = routes
        self._tracer = tracer

    @classmethod
    def from_settings(cls, settings: Settings) -> LLMClient:
        order = [settings.llm_provider, *settings.llm_fallback_providers]
        unique = list(dict.fromkeys(order))
        return cls([_build(p, settings) for p in unique], get_tracer())

    @property
    def primary(self) -> str:
        return self._routes[0].provider.name

    def generate[T: BaseModel](
        self,
        tier: Tier,
        *,
        name: str,
        system: str,
        user: str,
        schema: type[T],
        context: Mapping[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> LLMResult[T]:
        errors: list[str] = []
        for route in self._routes:
            model = route.models[tier]
            start = time.perf_counter()
            try:
                output, usage = route.provider.generate(
                    model=model,
                    system=system,
                    user=user,
                    schema=schema,
                    max_tokens=MAX_TOKENS[tier],
                    context=context or {},
                )
            except LLMError as exc:
                errors.append(str(exc))
                log.warning("llm.provider_failed", provider=route.provider.name, error=str(exc))
                continue
            latency = int((time.perf_counter() - start) * 1000)
            result = LLMResult(
                output=output,
                provider=route.provider.name,
                model=model,
                usage=usage,
                cost_usd=cost_usd(model, usage),
                latency_ms=latency,
            )
            self._tracer.generation(
                trace_id=trace_id,
                name=name,
                model=model,
                input={"system": system, "user": user},
                output=output.model_dump(mode="json"),
                usage=usage,
                cost_usd=result.cost_usd,
                latency_ms=latency,
            )
            return result
        raise LLMUnavailableError("; ".join(errors))


@lru_cache
def get_llm() -> LLMClient:
    return LLMClient.from_settings(get_settings())
