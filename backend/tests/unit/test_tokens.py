import time
import uuid

import jwt
import pytest

from app.auth.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    new_opaque_token,
    sha256_hex,
    tokens_match,
    verify_password,
)
from app.config import get_settings


def _token(**overrides):
    return create_access_token(user_id=uuid.uuid4(), org_id=uuid.uuid4(), family_id=uuid.uuid4(), roles=["MANAGER"], **overrides)


def test_access_token_round_trip():
    claims = decode_access_token(_token())
    assert claims["roles"] == ["MANAGER"] and claims["iss"] == get_settings().jwt_issuer


def test_tampered_token_is_rejected():
    token = _token()
    header, payload, signature = token.split(".")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(f"{header}.{payload}.{signature[:-2]}AA")


def test_none_algorithm_and_foreign_keys_are_rejected():
    claims = decode_access_token(_token())
    unsigned = jwt.encode(claims, key=None, algorithm="none")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(unsigned)
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(jwt.encode(claims, "another-secret-that-is-long-enough-123", algorithm="HS256"))


def test_expired_token_is_rejected():
    s = get_settings()
    now = int(time.time())
    claims = {"sub": "u", "sid": "s", "iat": now - 100, "exp": now - 10, "iss": s.jwt_issuer, "aud": s.jwt_audience}
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(jwt.encode(claims, s.jwt_secret, algorithm="HS256"))


def test_wrong_audience_is_rejected():
    s = get_settings()
    now = int(time.time())
    claims = {"sub": "u", "sid": "s", "iat": now, "exp": now + 60, "iss": s.jwt_issuer, "aud": "someone-else"}
    with pytest.raises(jwt.InvalidAudienceError):
        decode_access_token(jwt.encode(claims, s.jwt_secret, algorithm="HS256"))


def test_opaque_tokens_are_compared_by_hash():
    raw = new_opaque_token()
    assert len(raw) >= 60 and raw != new_opaque_token()
    assert tokens_match(raw, sha256_hex(raw))
    assert not tokens_match(raw + "x", sha256_hex(raw))
    assert not tokens_match(None, sha256_hex(raw))


def test_password_hashing():
    h = hash_password("correct horse battery staple")
    assert h.startswith("$argon2")
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)  # unknown user: still runs a hash, returns False
