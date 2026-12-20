"""Provider-neutral LLM interface.

Every agent call asks for a Pydantic model back (structured output), never free text
that has to be parsed. Providers only translate that request into their own SDK.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel


class Tier(StrEnum):
    ROUTER = "router"  # cheap and fast: classification, reranking, judging
    ANSWER = "answer"  # strong: planning and writing customer replies


class LLMError(RuntimeError):
    """A provider failed (network, rate limit after retries, invalid output...)."""


class LLMRefusalError(LLMError):
    """The model declined the request. Never retried on the same provider."""


class LLMUnavailableError(LLMError):
    """Every configured provider failed."""


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True, slots=True)
class LLMResult[T: BaseModel]:
    output: T
    provider: str
    model: str
    usage: Usage
    cost_usd: Decimal
    latency_ms: int


class ChatProvider(Protocol):
    name: str

    def generate[T: BaseModel](
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        max_tokens: int,
        context: Mapping[str, Any],
    ) -> tuple[T, Usage]:
        """Return a validated `schema` instance. `context` is the structured view of
        the prompt; real providers ignore it, the offline provider reasons over it."""
        ...
