import pytest

from edudesk.core.security import (
    SignatureError,
    generate_api_key,
    hash_api_key,
    sign_payload,
    verify_signature,
)

SECRET = "whsec_test"
BODY = b'{"subject":"Fee not showing"}'
NOW = 1_760_000_000


def test_valid_signature_passes() -> None:
    sig = sign_payload(SECRET, NOW, BODY)
    verify_signature(SECRET, BODY, sig, str(NOW), now=NOW)


@pytest.mark.parametrize(
    ("body", "secret"),
    [(BODY + b" ", SECRET), (BODY, "wrong-secret")],
    ids=["tampered-body", "wrong-secret"],
)
def test_tampering_is_rejected(body: bytes, secret: str) -> None:
    sig = sign_payload(SECRET, NOW, BODY)
    with pytest.raises(SignatureError, match="mismatch"):
        verify_signature(secret, body, sig, str(NOW), now=NOW)


def test_replayed_old_request_is_rejected() -> None:
    sig = sign_payload(SECRET, NOW, BODY)
    with pytest.raises(SignatureError, match="tolerance"):
        verify_signature(SECRET, BODY, sig, str(NOW), now=NOW + 301)


def test_timestamp_is_part_of_signature() -> None:
    sig = sign_payload(SECRET, NOW, BODY)
    with pytest.raises(SignatureError, match="mismatch"):
        verify_signature(SECRET, BODY, sig, str(NOW + 1), now=NOW)


@pytest.mark.parametrize(("sig", "ts"), [(None, str(NOW)), ("sha256=x", None), ("sha256=x", "abc")])
def test_missing_or_malformed_headers(sig: str | None, ts: str | None) -> None:
    with pytest.raises(SignatureError):
        verify_signature(SECRET, BODY, sig, ts, now=NOW)


def test_api_keys_are_random_and_hash_stably() -> None:
    a, b = generate_api_key(), generate_api_key()
    assert a != b and a.startswith("edk_")
    assert hash_api_key(a) == hash_api_key(a)
    assert len(hash_api_key(a)) == 64 and a not in hash_api_key(a)
