from pathlib import Path

import pytest

from edudesk.modules.knowledge.ingestion import ingest_directory, ingest_document
from edudesk.modules.knowledge.search import SearchMode, hybrid_search

pytestmark = pytest.mark.integration


@pytest.fixture
def seeded(db_session, make_tenant, embedder, kb_dir: Path):  # type: ignore[no-untyped-def]
    tenant, _ = make_tenant()
    ingest_directory(db_session, tenant, kb_dir, embedder=embedder)
    return tenant


def test_exact_error_code_found_by_full_text(db_session, seeded, embedder) -> None:
    hits = hybrid_search(
        db_session, seeded, "ERR-IMP-04 when importing students", embedder=embedder, top_k=3
    )
    assert hits[0].source_uri == "technical/data-import-export.md"
    assert hits[0].fts_rank is not None


def test_hybrid_returns_citations_and_ranks(db_session, seeded, embedder) -> None:
    hits = hybrid_search(
        db_session, seeded, "How do I reset the timetable?", embedder=embedder, top_k=5
    )
    assert len(hits) == 5
    assert hits[0].source_uri == "technical/timetable.md"
    assert hits[0].citation.startswith("technical/timetable.md#")
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


@pytest.mark.parametrize("mode", list(SearchMode))
def test_each_mode_returns_results(db_session, seeded, embedder, mode: SearchMode) -> None:
    hits = hybrid_search(
        db_session, seeded, "duplicate payment refund", embedder=embedder, top_k=3, mode=mode
    )
    assert hits
    if mode is SearchMode.VECTOR:
        assert all(h.fts_rank is None for h in hits)
    if mode is SearchMode.FTS:
        assert all(h.vector_rank is None for h in hits)


def test_tenant_isolation(db_session, make_tenant, embedder) -> None:
    a, _ = make_tenant()
    b, _ = make_tenant()
    ingest_document(
        db_session,
        a,
        source_uri="secret.md",
        raw_content="# Secret\n\nTenant A confidential refund override code.",
        embedder=embedder,
    )
    assert (
        hybrid_search(db_session, b, "confidential refund override code", embedder=embedder) == []
    )
    assert (
        hybrid_search(db_session, a, "confidential refund override code", embedder=embedder)[
            0
        ].source_uri
        == "secret.md"
    )


def test_blank_and_symbol_only_queries(db_session, seeded, embedder) -> None:
    assert hybrid_search(db_session, seeded, "   ", embedder=embedder) == []
    # No FTS terms survive sanitising, but vector search still answers.
    assert hybrid_search(db_session, seeded, "?!", embedder=embedder, mode=SearchMode.FTS) == []
