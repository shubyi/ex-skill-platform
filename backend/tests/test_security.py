from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    pw = "Sup3r-secret!"
    digest = hash_password(pw)
    assert digest != pw
    assert verify_password(pw, digest) is True
    assert verify_password("wrong", digest) is False


def test_jwt_token_roundtrip() -> None:
    subject = str(uuid4())
    token = create_access_token(subject, extra={"plan": "free"})
    payload = decode_token(token)
    assert payload["sub"] == subject
    assert payload["plan"] == "free"
    assert "exp" in payload
    assert "iat" in payload


def test_decode_invalid_token_raises_401() -> None:
    with pytest.raises(HTTPException) as exc:
        decode_token("not-a-real-token")
    assert exc.value.status_code == 401
