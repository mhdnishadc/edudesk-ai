"""Concrete providers. SDKs are imported lazily so an install without, say, the Gemini
SDK still works with the other providers."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

from pydantic import BaseModel, ValidationError

from edudesk.modules.llm.base import LLMError, LLMRefusalError, Usage


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, *, timeout: float, max_retries: int) -> None:
        import anthropic

        # The SDK retries 429/5xx/timeouts itself with backoff.
        self._client = anthropic.Anthropic(
            api_key=api_key, timeout=timeout, max_retries=max_retries
        )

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
        import anthropic

        try:
            resp = self._client.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
                # Support triage is routine work: low effort keeps latency and cost down.
                output_config={"effort": "low"},
            )
        except anthropic.APIError as exc:
            raise LLMError(f"anthropic: {exc}") from exc
        if resp.stop_reason == "refusal":
            raise LLMRefusalError("anthropic: model declined the request")
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            raise LLMError(f"anthropic: no structured output (stop_reason={resp.stop_reason})")
        usage = Usage(resp.usage.input_tokens, resp.usage.output_tokens)
        return resp.parsed_output, usage


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, *, timeout: float, max_retries: int) -> None:
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, timeout=timeout, max_retries=max_retries)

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
        import openai

        try:
            resp = self._client.chat.completions.parse(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format=schema,
                max_completion_tokens=max_tokens,
            )
        except openai.OpenAIError as exc:
            raise LLMError(f"openai: {exc}") from exc
        msg = resp.choices[0].message
        if getattr(msg, "refusal", None):
            raise LLMRefusalError("openai: model declined the request")
        if msg.parsed is None:
            raise LLMError("openai: no structured output")
        u = resp.usage
        usage = Usage(u.prompt_tokens, u.completion_tokens) if u else Usage()
        return msg.parsed, usage


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, *, timeout: float) -> None:
        from google import genai
        from google.genai import types

        self._client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout * 1000))
        )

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
        from google.genai import errors, types

        try:
            resp = self._client.models.generate_content(
                model=model,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_json_schema=schema.model_json_schema(),
                    max_output_tokens=max_tokens,
                ),
            )
        except errors.APIError as exc:
            raise LLMError(f"gemini: {exc}") from exc
        try:
            parsed = schema.model_validate(json.loads(resp.text or ""))
        except (ValueError, ValidationError) as exc:
            raise LLMError(f"gemini: invalid structured output: {exc}") from exc
        meta = resp.usage_metadata
        usage = (
            Usage(meta.prompt_token_count or 0, meta.candidates_token_count or 0)
            if meta
            else Usage()
        )
        return parsed, usage


FakeResponder = Callable[[Mapping[str, Any]], BaseModel]


class FakeProvider:
    """Deterministic and offline. Each output schema has a responder (registered by
    the module that owns the schema) that reasons over the structured `context`
    with rules. Tests, CI and keyless demos run the whole pipeline through it."""

    name = "fake"
    _responders: ClassVar[dict[type[BaseModel], FakeResponder]] = {}

    @classmethod
    def register(cls, schema: type[BaseModel], responder: FakeResponder) -> None:
        cls._responders[schema] = responder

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
        responder = self._responders.get(schema)
        if responder is None:
            raise LLMError(f"fake: no responder registered for {schema.__name__}")
        out = responder(context)
        if not isinstance(out, schema):
            raise LLMError(f"fake: responder returned {type(out).__name__}")
        # Rough token estimate (4 chars per token) so cost/latency plumbing is exercised.
        return out, Usage(len(system + user) // 4, len(out.model_dump_json()) // 4)
