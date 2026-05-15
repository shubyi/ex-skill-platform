"""Signed-URL helpers for authenticated chat file delivery.

The download endpoint accepts either:
- a Bearer JWT (regular auth flow), or
- a signed query string ?exp=...&sig=... where sig = HMAC-SHA256(path|exp, JWT_SECRET).

Signed URLs let `<img>` and download links work without JS, while still
preventing arbitrary anonymous access. TTL ~6h is re-issued by the messages
list endpoint, so a logged-in user always sees fresh URLs.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from urllib.parse import urlencode

from app.core.config import get_settings


def _secret_bytes() -> bytes:
    return get_settings().jwt_secret.encode("utf-8")


def sign_path(rel_path: str, ttl_seconds: int | None = None) -> str:
    """Return ``rel_path?exp=…&sig=…`` valid for ``ttl_seconds``."""
    settings = get_settings()
    ttl = ttl_seconds or settings.chat_url_ttl_seconds
    exp = int(time.time()) + int(ttl)
    msg = f"{rel_path}|{exp}".encode("utf-8")
    sig = hmac.new(_secret_bytes(), msg, hashlib.sha256).hexdigest()
    qs = urlencode({"exp": exp, "sig": sig})
    sep = "&" if "?" in rel_path else "?"
    return f"{rel_path}{sep}{qs}"


def verify_signature(rel_path: str, exp: int, sig: str) -> bool:
    if exp < int(time.time()):
        return False
    expected = hmac.new(
        _secret_bytes(), f"{rel_path}|{exp}".encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, sig)
