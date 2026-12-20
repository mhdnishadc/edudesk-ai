"""Embedding providers behind one small interface.

Documents and queries are embedded through separate methods, because some providers
(Gemini) use different task types for each, which improves retrieval.
`FakeEmbedder` is deterministic and offline, so tests and CI run without API keys and
without flaky network calls.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from collections.abc import Sequence
from typing import Protocol

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from edudesk.core.config import EmbeddingProvider, Settings
from edudesk.modules.knowledge.models import EMBEDDING_DIM


class Embedder(Protocol):
    @property
    def model_name(self) -> str: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def l2_normalize(vec: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else list(vec)


class EmbeddingError(RuntimeError):
    pass


_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_SUFFIXES = ("ing", "ed", "es", "s")


def _crude_stem(word: str) -> str:
    for suf in _SUFFIXES:
        if len(word) > len(suf) + 2 and word.endswith(suf):
            return word[: -len(suf)]
    return word


class FakeEmbedder:
    """Signed feature hashing of unigrams and bigrams. Texts that share words land
    close together, so retrieval tests are meaningful, but this is lexical, not semantic."""

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self._dim = dim

    @property
    def model_name(self) -> str:
        return f"fake-hash-{self._dim}"

    def _embed(self, text: str) -> list[float]:
        words = [_crude_stem(w) for w in _WORD_RE.findall(text.lower())]
        features = words + [f"{a}_{b}" for a, b in itertools.pairwise(words)]
        vec = [0.0] * self._dim
        for feat in features:
            h = hashlib.blake2b(feat.encode(), digest_size=8).digest()
            idx = int.from_bytes(h[:4], "little") % self._dim
            sign = 1.0 if h[4] & 1 else -1.0
            vec[idx] += sign
        if not any(vec):
            vec[0] = 1.0  # never return a zero vector: cosine distance is undefined for it
        return l2_normalize(vec)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class OpenAIEmbedder:
    def __init__(self, api_key: str, model: str, batch_size: int = 64) -> None:
        from openai import OpenAI

        # The SDK retries 429/5xx with exponential backoff itself.
        self._client = OpenAI(api_key=api_key, max_retries=4, timeout=30.0)
        self._model = model
        self._batch = batch_size

    @property
    def model_name(self) -> str:
        return self._model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._batch):
            batch = list(texts[i : i + self._batch])
            resp = self._client.embeddings.create(
                model=self._model, input=batch, dimensions=EMBEDDING_DIM
            )
            out.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class GeminiEmbedder:
    def __init__(self, api_key: str, model: str, batch_size: int = 64) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._batch = batch_size

    @property
    def model_name(self) -> str:
        return self._model

    @retry(
        retry=retry_if_exception_type(Exception),
        wait=wait_exponential(multiplier=1, min=1, max=20),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    def _embed(self, texts: list[str], task_type: str) -> list[list[float]]:
        from google.genai import types

        resp = self._client.models.embed_content(
            model=self._model,
            contents=texts,
            config=types.EmbedContentConfig(
                task_type=task_type, output_dimensionality=EMBEDDING_DIM
            ),
        )
        if not resp.embeddings:
            raise EmbeddingError("Gemini returned no embeddings")
        # Gemini only normalises the full 3072-dim output; truncated vectors need it.
        return [l2_normalize(e.values or []) for e in resp.embeddings]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._batch):
            out.extend(self._embed(list(texts[i : i + self._batch]), "RETRIEVAL_DOCUMENT"))
        return out

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "RETRIEVAL_QUERY")[0]


def build_embedder(settings: Settings) -> Embedder:
    match settings.embedding_provider:
        case EmbeddingProvider.FAKE:
            return FakeEmbedder()
        case EmbeddingProvider.OPENAI:
            if not settings.openai_api_key:
                raise EmbeddingError("OPENAI_API_KEY is required for EMBEDDING_PROVIDER=openai")
            return OpenAIEmbedder(
                settings.openai_api_key.get_secret_value(),
                settings.embedding_model,
                settings.embedding_batch_size,
            )
        case EmbeddingProvider.GEMINI:
            if not settings.gemini_api_key:
                raise EmbeddingError("GEMINI_API_KEY is required for EMBEDDING_PROVIDER=gemini")
            return GeminiEmbedder(
                settings.gemini_api_key.get_secret_value(),
                settings.embedding_model,
                settings.embedding_batch_size,
            )
    raise EmbeddingError(f"unknown provider {settings.embedding_provider}")
