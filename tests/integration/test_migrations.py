import pytest
from sqlalchemy import create_engine, inspect, text

from tests.conftest import _run_migrations

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "tenants",
    "tickets",
    "messages",
    "agent_runs",
    "tool_calls",
    "kb_documents",
    "kb_chunks",
    "eval_cases",
    "eval_results",
}


def test_schema_has_all_tables_and_tenant_ids(database_url: str) -> None:
    engine = create_engine(database_url)
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    assert tables >= EXPECTED_TABLES
    for t in EXPECTED_TABLES - {"tenants"}:
        assert "tenant_id" in {c["name"] for c in insp.get_columns(t)}, t
    indexes = {i["name"] for i in insp.get_indexes("kb_chunks")}
    assert {"ix_kb_chunks_embedding_hnsw", "ix_kb_chunks_search_vector"} <= indexes
    with engine.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM pg_extension WHERE extname='vector'")) == 1
    engine.dispose()


def test_downgrade_and_upgrade_round_trip(database_url: str) -> None:
    _run_migrations(database_url, "base", downgrade=True)
    engine = create_engine(database_url)
    assert not (EXPECTED_TABLES & set(inspect(engine).get_table_names()))
    engine.dispose()
    _run_migrations(database_url, "head")
    engine = create_engine(database_url)
    assert set(inspect(engine).get_table_names()) >= EXPECTED_TABLES
    engine.dispose()
