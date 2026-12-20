import math

import pytest

from edudesk.core.config import EmbeddingProvider, Settings
from edudesk.modules.knowledge.embeddings import (
    EmbeddingError,
    FakeEmbedder,
    build_embedder,
    l2_normalize,
)
from edudesk.modules.knowledge.models import EMBEDDING_DIM


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_fake_embedder_shape_norm_and_determinism() -> None:
    e = FakeEmbedder()
    v1 = e.embed_query("fee payment not showing")
    assert len(v1) == EMBEDDING_DIM
    assert math.isclose(sum(x * x for x in v1), 1.0, rel_tol=1e-9)
    assert v1 == FakeEmbedder().embed_documents(["fee payment not showing"])[0]


def test_fake_embedder_similarity_tracks_word_overlap() -> None:
    e = FakeEmbedder()
    q = e.embed_query("refund for duplicate payment")
    near = e.embed_query("duplicate payments are refunded")
    far = e.embed_query("timetable builder conflicts")
    assert cosine(q, near) > cosine(q, far)


def test_fake_embedder_never_returns_zero_vector() -> None:
    assert any(FakeEmbedder().embed_query("!!!"))


def test_l2_normalize_handles_zero() -> None:
    assert l2_normalize([0.0, 0.0]) == [0.0, 0.0]
    assert l2_normalize([3.0, 4.0]) == [0.6, 0.8]


def test_factory_requires_keys_for_real_providers() -> None:
    with pytest.raises(EmbeddingError, match="OPENAI_API_KEY"):
        build_embedder(Settings(embedding_provider=EmbeddingProvider.OPENAI, openai_api_key=None))
    with pytest.raises(EmbeddingError, match="GEMINI_API_KEY"):
        build_embedder(Settings(embedding_provider=EmbeddingProvider.GEMINI, gemini_api_key=None))
    assert isinstance(build_embedder(Settings(embedding_provider="fake")), FakeEmbedder)
