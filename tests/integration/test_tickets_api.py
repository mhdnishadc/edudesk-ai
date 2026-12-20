import json
import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from edudesk.api.main import create_app
from edudesk.core.security import sign_payload
from edudesk.modules.jobs.worker import drain

pytestmark = pytest.mark.integration


@pytest.fixture
def client(live_tenant) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    with TestClient(create_app()) as c:
        yield c


def _signed(slug: str, secret: str, payload: dict) -> tuple[bytes, dict[str, str]]:  # type: ignore[type-arg]
    body = json.dumps(payload).encode()
    ts = int(time.time())
    return body, {
        "X-EduDesk-Tenant": slug,
        "X-EduDesk-Timestamp": str(ts),
        "X-EduDesk-Signature": sign_payload(secret, ts, body),
        "Content-Type": "application/json",
    }


def test_create_list_and_detail(client: TestClient, live_tenant) -> None:  # type: ignore[no-untyped-def]
    _, key, _ = live_tenant
    h = {"X-API-Key": key, "Idempotency-Key": "abc-1"}
    body = {
        "subject": "Forgot password",
        "body": "How do I reset my parent portal password?",
        "channel": "chat",
    }
    r = client.post("/v1/tickets", json=body, headers=h)
    assert r.status_code == 201, r.text
    tid = r.json()["ticket"]["id"]
    again = client.post("/v1/tickets", json=body, headers=h)
    assert again.status_code == 200 and again.json()["ticket"]["id"] == tid

    drain()
    page = client.get("/v1/tickets", params={"channel": "chat"}, headers=h).json()
    assert [t["id"] for t in page["items"]] == [tid]
    detail = client.get(f"/v1/tickets/{tid}", headers=h).json()
    assert detail["ticket"]["status"] == "resolved"
    assert detail["messages"][-1]["role"] == "agent"
    stats = client.get("/v1/stats", headers=h).json()
    assert stats["total_tickets"] == 1 and stats["by_status"] == {"resolved": 1}


def test_approval_flow_over_http(client: TestClient, live_tenant) -> None:  # type: ignore[no-untyped-def]
    _, key, _ = live_tenant
    h = {"X-API-Key": key, "X-Operator": "finance.admin@school"}
    r = client.post(
        "/v1/tickets",
        headers=h,
        json={
            "subject": "Wrong transport fee charged",
            "body": "My child GA-3012 does not use the school bus but the invoice includes a "
            "transport fee of 1,200 AED. Please remove it and refund since I already paid.",
        },
    )
    tid = r.json()["ticket"]["id"]
    drain()
    approvals = client.get("/v1/approvals", headers=h).json()
    assert {a["tool_call"]["tool_name"] for a in approvals} == {"update_fee_record", "issue_refund"}
    assert (
        client.post(f"/v1/tickets/{tid}/decision", json={"approve": True}, headers=h).status_code
        == 202
    )
    assert (
        client.post(f"/v1/tickets/{tid}/decision", json={"approve": True}, headers=h).status_code
        == 409
    )
    drain()
    detail = client.get(f"/v1/tickets/{tid}", headers=h).json()
    assert detail["ticket"]["status"] == "resolved"
    approved = [c for c in detail["tool_calls"] if c["side_effecting"]]
    assert {c["approved_by"] for c in approved} == {"finance.admin@school"}
    assert {c["status"] for c in approved} == {"executed"}


def test_signed_webhooks(client: TestClient, live_tenant) -> None:  # type: ignore[no-untyped-def]
    ctx, _, secret = live_tenant
    body, h = _signed(
        ctx.slug,
        secret,
        {
            "external_id": "zd-1",
            "subject": "App crashes",
            "body": "The parent app crashes on Android 8.",
        },
    )
    r = client.post("/webhooks/ticket", content=body, headers=h)
    assert r.status_code == 202 and r.json()["ticket"]["channel"] == "webhook"
    assert client.post("/webhooks/ticket", content=body, headers=h).status_code == 200

    body, h = _signed(
        ctx.slug,
        secret,
        {
            "message_id": "<m1@mail>",
            "from": "p@example.com",
            "subject": "Receipt",
            "text": "How do I download a receipt?",
        },
    )
    r = client.post("/webhooks/email", content=body, headers=h)
    assert r.status_code == 202 and r.json()["ticket"]["requester_email"] == "p@example.com"

    h["X-EduDesk-Signature"] = "sha256=" + "0" * 64
    assert client.post("/webhooks/email", content=body, headers=h).status_code == 401
    _, h2 = _signed("no-such-school", secret, {})
    assert client.post("/webhooks/ticket", content=b"{}", headers=h2).status_code == 401


def test_other_tenants_tickets_are_invisible(client: TestClient, live_tenant, make_tenant) -> None:  # type: ignore[no-untyped-def]
    _, key, _ = live_tenant
    tid = client.post(
        "/v1/tickets",
        headers={"X-API-Key": key},
        json={"subject": "SMS balance", "body": "Our SMS balance shows zero."},
    ).json()["ticket"]["id"]
    from edudesk.core.db import session_scope
    from edudesk.modules.tenants.service import create_tenant

    with session_scope() as s:
        other_key = create_tenant(s, slug=f"other-{tid[:6]}", name="Other").api_key
    assert client.get(f"/v1/tickets/{tid}", headers={"X-API-Key": other_key}).status_code == 404
