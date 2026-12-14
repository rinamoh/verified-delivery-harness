"""Check that a call really came from Sim Hours and is fresh.

Factory contract v1 says every call carries two headers:
  Authorization: Bearer <registration secret>
  X-SimHours-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">
keyed with the same secret (RFC 2104).

Three checks, in order:
  1. the bearer token equals the secret;
  2. t is recent (within max_age_s of our clock), so an old captured call cannot be replayed;
  3. our own HMAC of "<t>.<raw body>" equals v1.
Comparisons use hmac.compare_digest so the time taken does not leak how much matched.
"""

from __future__ import annotations

import hashlib
import hmac
import time


class SignatureError(Exception):
    """Raised when a call fails a check. The message says which one (never the secret)."""


def sign(secret: str, body: bytes, t: int | None = None) -> str:
    """Build the X-SimHours-Signature value. Used by our tests and the local stand-in."""
    t = int(time.time()) if t is None else t
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={t},v1={mac}"


def parse_header(value: str) -> tuple[int, str]:
    parts = dict(p.strip().split("=", 1) for p in value.split(",") if "=" in p)
    if "t" not in parts or "v1" not in parts:
        raise SignatureError("signature header must have t= and v1=")
    try:
        t = int(parts["t"])
    except ValueError as e:
        raise SignatureError("t is not a whole number of seconds") from e
    return t, parts["v1"]


def verify(secret: str, authorization: str | None, signature: str | None, body: bytes,
           max_age_s: int = 300, now: float | None = None) -> None:
    """Raise SignatureError unless the call passes all three checks."""
    if not secret:
        raise SignatureError("harness has no registration secret configured")
    expected_auth = f"Bearer {secret}"
    if authorization is None or not hmac.compare_digest(authorization.encode(), expected_auth.encode()):
        raise SignatureError("bad or missing bearer token")
    if not signature:
        raise SignatureError("missing X-SimHours-Signature")
    t, v1 = parse_header(signature)
    now = time.time() if now is None else now
    if abs(now - t) > max_age_s:
        raise SignatureError("signature too old or from the future")
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, v1):
        raise SignatureError("signature does not match the body")
