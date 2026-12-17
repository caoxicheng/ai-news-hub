from secrets import token_hex
from time import time

import jwt
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.errors import BusinessError, Error
from app.core.tokens import AccessTokens
from app.main import create_app


@pytest.fixture
def secret():
    return token_hex(32)


@pytest.fixture
def tokens(secret):
    settings = Settings(_env_file=None, jwt_secret=secret)
    return create_app(settings).state.access_tokens


def issue(tokens, deadline):
    return tokens.issue(
        user_id=1001, sid="test-session", auth_version=2, session_expires_at=deadline
    )


def test_round_trip(tokens):
    token, lifetime = issue(tokens, int(time()) + 604800)
    claims = tokens.verify(token)
    assert claims.sub == "1001"
    assert claims.sid == "test-session"
    assert claims.auth_version == 2
    assert claims.iss == "ai-news-hub"
    assert claims.aud == "ai-news-api"
    assert claims.type == "access"
    assert claims.exp - claims.iat == lifetime == 1800


def test_session_deadline(tokens):
    deadline = int(time()) + 90
    token, lifetime = issue(tokens, deadline)
    assert tokens.verify(token).exp == deadline
    assert 0 < lifetime <= 90
    with pytest.raises(BusinessError) as exc:
        issue(tokens, int(time()))
    assert exc.value.error is Error.SESSION_EXPIRED


def test_invalid_signature_and_format(tokens):
    token, _ = issue(tokens, int(time()) + 900)
    header, body, signature = token.split(".")
    changed = ("A" if signature[0] != "A" else "B") + signature[1:]
    other = AccessTokens(SecretStr(token_hex(32)))
    foreign, _ = issue(other, int(time()) + 900)
    for invalid in (f"{header}.{body}.{changed}", foreign, "invalid", ""):
        with pytest.raises(BusinessError) as exc:
            tokens.verify(invalid)
        assert exc.value.error is Error.INVALID_TOKEN


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "another-service"},
        {"aud": "another-api"},
        {"aud": ["ai-news-api", "other"]},
        {"type": "refresh"},
        {"auth_version": True},
        {"sid": ""},
        {"sub": "0"},
        {"exp": "bad"},
        {"iat": []},
    ],
)
def test_reject_invalid_claims(tokens, secret, changes):
    token, _ = issue(tokens, int(time()) + 900)
    payload = tokens.verify(token).model_dump()
    signed = jwt.encode(payload | changes, secret, algorithm="HS256")
    with pytest.raises(BusinessError) as exc:
        tokens.verify(signed)
    assert exc.value.error is Error.INVALID_TOKEN


def test_require_all_claims_and_fixed_algorithm(tokens, secret):
    token, _ = issue(tokens, int(time()) + 900)
    payload = tokens.verify(token).model_dump()
    invalid = [jwt.encode(payload, secret, algorithm="HS512")]
    for key in payload:
        partial = payload.copy()
        del partial[key]
        invalid.append(jwt.encode(partial, secret, algorithm="HS256"))
    for signed in invalid:
        with pytest.raises(BusinessError) as exc:
            tokens.verify(signed)
        assert exc.value.error is Error.INVALID_TOKEN


@pytest.mark.parametrize(
    "start,end,error",
    [
        (-60, -1, Error.TOKEN_EXPIRED),
        (60, 90, Error.INVALID_TOKEN),
        (0, 1801, Error.INVALID_TOKEN),
    ],
)
def test_timestamps(tokens, secret, start, end, error):
    now = int(time())
    token, _ = issue(tokens, now + 900)
    payload = tokens.verify(token).model_dump()
    payload.update(iat=now + start, exp=now + end)
    with pytest.raises(BusinessError) as exc:
        tokens.verify(jwt.encode(payload, secret, algorithm="HS256"))
    assert exc.value.error is error


def test_secret_configuration():
    assert (
        create_app(Settings(_env_file=None, jwt_secret=None)).state.access_tokens
        is None
    )
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, jwt_secret="too-short")
    assert "too-short" not in str(exc.value)
