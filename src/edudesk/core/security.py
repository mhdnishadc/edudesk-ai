"""Security primitives: webhook HMAC verification and API-key hashing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

SIGNATURE_PREFIX = "sha256="
DEFAULT_TOLERANCE_SECONDS = 300


class SignatureError(ValueError):
    """Raised when a webhook signature is missing, malformed, stale or wrong."""


def sign_payload(secret: str, timestamp: int, body: bytes) -> str:
    """Signature over `"{timestamp}.{body}"`. Including the timestamp blocks replay
    of an old, validly signed request (the same scheme Stripe and Slack use)."""
    message = f"{timestamp}.".encode() + body
    digest = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_signature(
    secret: str,
    body: bytes,
    signature: str | None,
    timestamp: str | None,
    *,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now: int | None = None,
) -> None:
    if not signature or not timestamp:
        raise SignatureError("missing signature headers")
    try:
        ts = int(timestamp)
    except ValueError as exc:
        raise SignatureError("malformed timestamp") from exc
    current = int(time.time()) if now is None else now
    if abs(current - ts) > tolerance_seconds:
        raise SignatureError("timestamp outside tolerance window")
    expected = sign_payload(secret, ts, body)
    # Constant-time compare: a normal == leaks, through timing, how many bytes matched.
    if not hmac.compare_digest(expected, signature):
        raise SignatureError("signature mismatch")


def generate_api_key(prefix: str = "edk") -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


def hash_api_key(api_key: str) -> str:
    """API keys are high-entropy random strings, so a fast SHA-256 is enough (no
    bcrypt needed) and allows an indexed lookup by hash. Plain keys are never stored."""
    return hashlib.sha256(api_key.encode()).hexdigest()
