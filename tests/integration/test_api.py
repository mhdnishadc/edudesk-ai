from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from edudesk.api.main import create_app
from edudesk.core.db import get_db
from edudesk.modules.knowledge.api import get_embedder
from edudesk.modules.knowledge.embeddings import FakeEmbedder

pytestmark = pytest.mark.integration


@pytest.fixture
def client(db_session) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_embedder] = FakeEmbedder
    with TestClient(app) as c:
        yield c


def test_health(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}
    assert "x-request-id" in client.get("/healthz").headers


def test_search_requires_valid_api_key(client: TestClient) -> None:
    assert client.get("/v1/kb/search", params={"q": "fees"}).status_code == 401
    r = client.get("/v1/kb/search", params={"q": "fees"}, headers={"X-API-Key": "edk_nope"})
    assert r.status_code == 401


def test_upload_then_search(client: TestClient, make_tenant) -> None:  # type: ignore[no-untyped-def]
    _, key = make_tenant()
    h = {"X-API-Key": key}
    doc = {
        "source_uri": "fees/late.md",
        "content": "# Late fees\n\nLate fees are added the day after the due date.",
    }
    r = client.post("/v1/kb/documents", json=doc, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "created"
    assert client.post("/v1/kb/documents", json=doc, headers=h).json()["status"] == "unchanged"

    hits = client.get(
        "/v1/kb/search", params={"q": "when is the late fee added", "k": 3}, headers=h
    ).json()
    assert hits[0]["source_uri"] == "fees/late.md"
    assert hits[0]["citation"] == "fees/late.md#Late fees"


def test_search_validates_params(client: TestClient, make_tenant) -> None:  # type: ignore[no-untyped-def]
    _, key = make_tenant()
    r = client.get("/v1/kb/search", params={"q": "x", "k": 99}, headers={"X-API-Key": key})
    assert r.status_code == 422
