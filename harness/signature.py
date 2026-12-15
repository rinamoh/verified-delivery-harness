"""Check that a call really came from Sim Hours and is fresh (Standard Webhooks).

The tenx web brief (15 Dec) says every signed call carries three headers:
  webhook-id:        a unique id for this message (a retry keeps the same id)
  webhook-timestamp: unix seconds when it was sent
  webhook-signature: "v1,<base64 HMAC-SHA256 of '<id>.<timestamp>.<raw body>'>"
keyed with the secret Sim Hours shows, which looks like "whsec_<base64 key>".
The header may hold several signatures separated by spaces (during a key change);
one match is enough.

Three checks, in order:
  1. all three headers are there;
  2. the timestamp is within 5 minutes of our clock, so an old captured call cannot be replayed;
  3. our own HMAC equals one of the v1 signatures.
Comparisons use hmac.compare_digest so the time taken does not leak how much matched.

The same functions sign and check the webhooks to the app (world.webhook_secret)
and the events the app sends back (world.inbound_secret).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
import uuid

PREFIX = "whsec_"


class SignatureError(Exception):
    """Raised when a call fails a check. The message says which one (never the secret)."""


def _key(secret: str) -> bytes:
    """The HMAC key: the base64 part after "whsec_". A secret without the prefix is used as plain bytes."""
    if secret.startswith(PREFIX):
        try:
            return base64.b64decode(secret[len(PREFIX):], validate=True)
        except (binascii.Error, ValueError) as e:
            raise SignatureError("secret after whsec_ is not valid base64") from e
    return secret.encode()


def _mac(secret: str, msg_id: str, ts: int, body: bytes) -> str:
    raw = hmac.new(_key(secret), f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()
    return base64.b64encode(raw).decode()


def sign(secret: str, body: bytes, msg_id: str | None = None, ts: int | None = None) -> dict[str, str]:
    """Build the three headers for a body. Used by our tests, the stand-in and app-to-world events."""
    msg_id = msg_id or f"msg_{uuid.uuid4().hex}"
    ts = int(time.time()) if ts is None else ts
    return {"webhook-id": msg_id, "webhook-timestamp": str(ts),
            "webhook-signature": f"v1,{_mac(secret, msg_id, ts, body)}"}


def verify(secret: str, headers: dict[str, str], body: bytes,
           max_age_s: int = 300, now: float | None = None) -> str:
    """Raise SignatureError unless the call passes all three checks. Returns the webhook-id.

    headers must have lower-case names.
    """
    if not secret:
        raise SignatureError("harness has no endpoint secret configured")
    msg_id = headers.get("webhook-id")
    ts_raw = headers.get("webhook-timestamp")
    sig = headers.get("webhook-signature")
    if not msg_id or not ts_raw or not sig:
        raise SignatureError("missing webhook-id, webhook-timestamp or webhook-signature")
    try:
        ts = int(ts_raw)
    except ValueError as e:
        raise SignatureError("webhook-timestamp is not a whole number of seconds") from e
    now = time.time() if now is None else now
    if abs(now - ts) > max_age_s:
        raise SignatureError("timestamp more than 5 minutes off")
    expected = _mac(secret, msg_id, ts, body)
    for part in sig.split():
        version, _, value = part.partition(",")
        if version == "v1" and hmac.compare_digest(value.encode(), expected.encode()):
            return msg_id
    raise SignatureError("signature does not match the body")
