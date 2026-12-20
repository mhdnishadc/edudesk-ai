"""Test fixtures.

Integration tests run against a real Postgres 16 + pgvector (mocking SQL would hide
exactly the bugs we care about: tsvector config, vector operators, constraints).
Resolution order for the database:
1. TEST_DATABASE_URL (CI: a pgvector/pgvector:pg16 service container)
2. an embedded Postgres via `pgserver` (local dev on Windows/macOS, no Docker needed)
3. otherwise integration tests are skipped
The schema is built by running the real Alembic migrations, so they are tested too.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

os.environ.setdefault("EMBEDDING_PROVIDER", "fake")
os.environ.setdefault("ENV", "test")

ROOT = Path(__file__).resolve().parents[1]


def _admin_url() -> str | None:
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    try:
        import pgserver  # type: ignore[import-untyped]
    except ImportError:
        return None
    data_dir = Path(tempfile.gettempdir()) / "edudesk-test-pgdata"
    server = pgserver.get_server(str(data_dir), cleanup_mode=None)
    return str(server.get_uri()).replace("postgresql://", "postgresql+psycopg://", 1)


def _run_migrations(url: str, target: str = "head", downgrade: bool = False) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    engine = create_engine(url)
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        if downgrade:
            command.downgrade(cfg, target)
        else:
            command.upgrade(cfg, target)
    engine.dispose()


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    admin = _admin_url()
    if admin is None:
        pytest.skip("no TEST_DATABASE_URL and pgserver not installed")

    # A throwaway database per test session: tests never touch dev data.
    db_name = f"edudesk_test_{uuid.uuid4().hex[:8]}"
    admin_engine = create_engine(admin, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as c:
        c.execute(text(f'CREATE DATABASE "{db_name}"'))
    url = make_url(admin).set(database=db_name).render_as_string(hide_password=False)

    os.environ["DATABASE_URL"] = url
    from edudesk.core.config import get_settings
    from edudesk.core.db import get_engine, get_session_factory

    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()

    _run_migrations(url)
    try:
        yield url
    finally:
        get_engine().dispose()
        with admin_engine.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin_engine.dispose()


@pytest.fixture
def db_session(database_url: str) -> Iterator[object]:
    """A session inside an outer transaction that is rolled back after each test.
    `join_transaction_mode="create_savepoint"` lets code under test call commit()."""
    from sqlalchemy.orm import Session

    from edudesk.core.db import get_engine

    connection = get_engine().connect()
    outer = connection.begin()
    session = Session(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def make_tenant(db_session):  # type: ignore[no-untyped-def]
    from edudesk.modules.tenants.service import TenantContext, create_tenant

    def _make(slug: str | None = None) -> tuple[TenantContext, str]:
        slug = slug or f"school-{uuid.uuid4().hex[:6]}"
        creds = create_tenant(db_session, slug=slug, name=slug.title())
        return TenantContext(tenant_id=creds.tenant.id, slug=slug), creds.api_key

    return _make


@pytest.fixture
def embedder():  # type: ignore[no-untyped-def]
    from edudesk.modules.knowledge.embeddings import FakeEmbedder

    return FakeEmbedder()


@pytest.fixture
def kb_dir() -> Path:
    return ROOT / "data" / "kb"


@pytest.fixture
def golden_path() -> Path:
    return ROOT / "evals" / "golden" / "tickets.jsonl"


@pytest.fixture(scope="session")
def agent_runtime(database_url: str) -> Iterator[None]:
    """The workflow commits through its own sessions, like the worker does: point
    the checkpointer at the test database and register the job handlers."""
    from edudesk.modules.agents import runner

    runner.reset()
    runner.setup_checkpointer()
    runner.register_handlers()
    yield
    runner.reset()


@pytest.fixture
def live_tenant(agent_runtime: None):  # type: ignore[no-untyped-def]
    """A committed tenant with the knowledge base and demo school records."""
    from edudesk.core.config import get_settings
    from edudesk.core.db import session_scope
    from edudesk.modules.knowledge.embeddings import FakeEmbedder
    from edudesk.modules.knowledge.ingestion import ingest_directory
    from edudesk.modules.school.seed import seed_demo_school
    from edudesk.modules.tenants.service import TenantContext, create_tenant

    s = get_settings()
    with session_scope() as session:
        creds = create_tenant(session, slug=f"live-{uuid.uuid4().hex[:6]}", name="Live School")
        ctx = TenantContext(tenant_id=creds.tenant.id, slug=creds.tenant.slug)
        ingest_directory(
            session,
            ctx,
            ROOT / "data" / "kb",
            embedder=FakeEmbedder(),
            max_tokens=s.chunk_max_tokens,
            overlap_tokens=s.chunk_overlap_tokens,
        )
        seed_demo_school(session, ctx)
    return ctx, creds.api_key, creds.tenant.webhook_secret
