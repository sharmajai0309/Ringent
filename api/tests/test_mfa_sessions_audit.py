"""Two-factor sign-in, signing out everywhere, the audit log and CAPTCHA."""

import base64
import time
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api import constants
from api.routes import auth as auth_routes
from api.services.auth import depends as auth_depends
from api.services.auth import mfa
from api.services.security import audit, captcha
from api.utils.auth import (
    create_jwt_token,
    decode_jwt_token,
    hash_password,
    password_fingerprint,
)

# ---------------------------------------------------------------------------
# TOTP
# ---------------------------------------------------------------------------

# RFC 6238 appendix B: SHA-1 secret "12345678901234567890".
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    "at,code",
    [
        (59, "287082"),
        (1111111109, "081804"),
        (1234567890, "005924"),
        (2000000000, "279037"),
    ],
)
def test_totp_matches_rfc_6238_vectors(at, code):
    assert mfa.totp(RFC_SECRET, at) == code


def test_codes_from_the_neighbouring_step_are_accepted():
    now = 1_000_000_000
    assert (
        mfa.matching_step(RFC_SECRET, mfa.totp(RFC_SECRET, now - 30), now) is not None
    )
    assert (
        mfa.matching_step(RFC_SECRET, mfa.totp(RFC_SECRET, now + 30), now) is not None
    )
    assert mfa.matching_step(RFC_SECRET, mfa.totp(RFC_SECRET, now - 90), now) is None


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef", "000000"])
def test_malformed_or_wrong_codes_fail(bad):
    assert mfa.matching_step(RFC_SECRET, bad, 59) is None


def test_codes_tolerate_spaces():
    assert mfa.matching_step(RFC_SECRET, "287 082", 59) is not None


def test_secrets_are_encrypted_and_tamper_evident():
    secret = mfa.new_secret()
    stored = mfa.encrypt_secret(secret)
    assert secret not in stored
    assert mfa.decrypt_secret(stored) == secret
    tampered = base64.b64encode(b"x" + base64.b64decode(stored)[1:]).decode()
    assert mfa.decrypt_secret(tampered) is None
    assert mfa.decrypt_secret("not base64 at all!") is None


def test_otpauth_uri_for_authenticator_apps():
    uri = mfa.otpauth_uri("ABC", "asha@example.com")
    assert uri.startswith("otpauth://totp/Ringent%3Aasha%40example.com?")
    assert "secret=ABC" in uri and "issuer=Ringent" in uri


def test_recovery_codes_work_once_each():
    codes, hashes = mfa.new_recovery_codes()
    assert len(codes) == 10 and len(set(codes)) == 10
    assert all(code not in h for code, h in zip(codes, hashes))
    remaining = mfa.use_recovery_code(codes[3].upper(), hashes)
    assert remaining is not None and len(remaining) == 9
    assert mfa.use_recovery_code(codes[3], remaining) is None


# ---------------------------------------------------------------------------
# Sign-in with two-factor
# ---------------------------------------------------------------------------


def _mfa_user(**overrides):
    secret = mfa.new_secret()
    codes, hashes = mfa.new_recovery_codes()
    values = dict(
        id=31,
        email=f"mfa-{uuid.uuid4().hex[:6]}@example.com",
        provider_id="oss_31",
        password_hash=hash_password("Correct#Pass1"),
        selected_organization_id=1,
        email_verified_at=datetime.now(timezone.utc),
        session_version=0,
        mfa_secret=mfa.encrypt_secret(secret),
        mfa_enabled_at=datetime.now(timezone.utc),
        mfa_recovery_codes=hashes,
    )
    values.update(overrides)
    return SimpleNamespace(**values), secret, codes


@pytest.fixture
def mfa_client(monkeypatch):
    monkeypatch.setattr(constants, "AUTH_PROVIDER", "local")
    user, secret, codes = _mfa_user()
    db = auth_routes.db_client
    monkeypatch.setattr(db, "get_user_by_email", AsyncMock(return_value=user))
    monkeypatch.setattr(db, "get_user_by_id", AsyncMock(return_value=user))
    monkeypatch.setattr(db, "set_mfa_recovery_codes", AsyncMock())
    monkeypatch.setattr(audit, "record", AsyncMock())
    app = FastAPI()
    app.include_router(auth_routes.router)
    return TestClient(app), user, secret, codes


def _sign_in(client, user):
    return client.post(
        "/auth/login", json={"email": user.email, "password": "Correct#Pass1"}
    ).json()


def test_password_alone_only_gets_a_challenge(mfa_client):
    client, user, _, _ = mfa_client
    body = _sign_in(client, user)
    assert body["mfa_required"] is True
    assert body["token"] is None and body["mfa_token"]
    with pytest.raises(Exception):
        decode_jwt_token(body["mfa_token"])  # not a session


def test_authenticator_code_completes_sign_in_once(mfa_client):
    client, user, secret, _ = mfa_client
    challenge = _sign_in(client, user)["mfa_token"]
    code = mfa.totp(secret)
    ok = client.post("/auth/mfa/verify", json={"mfa_token": challenge, "code": code})
    assert ok.status_code == 200 and ok.json()["token"]
    replay = client.post(
        "/auth/mfa/verify", json={"mfa_token": challenge, "code": code}
    )
    assert replay.status_code == 401


def test_wrong_code_is_refused_and_audited(mfa_client):
    client, user, secret, _ = mfa_client
    challenge = _sign_in(client, user)["mfa_token"]
    wrong = str((int(mfa.totp(secret)) + 1) % 1_000_000).zfill(6)
    response = client.post(
        "/auth/mfa/verify", json={"mfa_token": challenge, "code": wrong}
    )
    assert response.status_code == 401
    assert audit.record.await_args.args[0] == audit.MFA_FAILED


def test_recovery_code_signs_in_and_is_consumed(mfa_client):
    client, user, _, codes = mfa_client
    challenge = _sign_in(client, user)["mfa_token"]
    ok = client.post(
        "/auth/mfa/verify", json={"mfa_token": challenge, "code": codes[0]}
    )
    assert ok.status_code == 200
    remaining = auth_routes.db_client.set_mfa_recovery_codes.await_args.args[1]
    assert len(remaining) == 9


def test_challenge_dies_with_a_password_change(mfa_client):
    client, user, secret, _ = mfa_client
    challenge = _sign_in(client, user)["mfa_token"]
    user.password_hash = hash_password("Changed#Pass2")
    response = client.post(
        "/auth/mfa/verify", json={"mfa_token": challenge, "code": mfa.totp(secret)}
    )
    assert response.status_code == 401


def test_password_reset_does_not_skip_two_factor(monkeypatch, mfa_client):
    client, user, _, _ = mfa_client
    monkeypatch.setattr(
        auth_routes.account, "reset_password", AsyncMock(return_value=user)
    )
    body = client.post(
        "/auth/reset-password", json={"token": "t", "password": "Brand#New123"}
    ).json()
    assert body["mfa_required"] is True and body["token"] is None


def test_turning_off_two_factor_needs_password_and_code(monkeypatch, mfa_client):
    client, user, secret, _ = mfa_client
    disable = AsyncMock()
    monkeypatch.setattr(auth_routes.db_client, "disable_mfa", disable)
    client.app.dependency_overrides[auth_routes.get_user_any_status] = lambda: user

    wrong_password = client.post(
        "/auth/mfa/disable", json={"password": "nope", "code": mfa.totp(secret)}
    )
    assert wrong_password.status_code == 403
    wrong_code = client.post(
        "/auth/mfa/disable", json={"password": "Correct#Pass1", "code": "000000"}
    )
    assert wrong_code.status_code == 403
    disable.assert_not_awaited()
    ok = client.post(
        "/auth/mfa/disable",
        json={"password": "Correct#Pass1", "code": mfa.totp(secret)},
    )
    assert ok.status_code == 200
    disable.assert_awaited_once_with(user.id)


def test_enabling_two_factor_requires_a_working_code(monkeypatch):
    monkeypatch.setattr(constants, "AUTH_PROVIDER", "local")
    secret = mfa.new_secret()
    user = SimpleNamespace(
        id=40,
        email="new@example.com",
        mfa_secret=mfa.encrypt_secret(secret),
        mfa_enabled_at=None,
        mfa_recovery_codes=None,
    )
    enable = AsyncMock()
    monkeypatch.setattr(auth_routes.db_client, "enable_mfa", enable)
    monkeypatch.setattr(audit, "record", AsyncMock())
    app = FastAPI()
    app.include_router(auth_routes.router)
    app.dependency_overrides[auth_routes.get_user_any_status] = lambda: user
    client = TestClient(app)

    assert client.post("/auth/mfa/enable", json={"code": "123456"}).status_code in (
        400,
    )
    ok = client.post("/auth/mfa/enable", json={"code": mfa.totp(secret, time.time())})
    assert ok.status_code == 200
    assert len(ok.json()["recovery_codes"]) == 10
    assert len(enable.await_args.args[1]) == 10


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sign_out_everywhere_ends_older_sessions(monkeypatch):
    user = SimpleNamespace(
        id=7,
        email="a@example.com",
        provider_id="oss_7",
        password_hash=hash_password("Correct#Pass1"),
        selected_organization_id=None,
        session_version=0,
    )
    token = create_jwt_token(user.id, user.email, user.password_hash, 0)
    monkeypatch.setattr(auth_depends, "AUTH_PROVIDER", "local")
    monkeypatch.setattr(
        auth_depends.db_client, "get_user_by_id", AsyncMock(return_value=user)
    )
    assert await auth_depends.get_user(authorization=f"Bearer {token}") is user

    user.session_version = 1  # what /auth/sessions/revoke does
    with pytest.raises(HTTPException) as exc:
        await auth_depends.get_user(authorization=f"Bearer {token}")
    assert exc.value.status_code == 401
    fresh = create_jwt_token(user.id, user.email, user.password_hash, 1)
    assert await auth_depends.get_user(authorization=f"Bearer {fresh}") is user


def test_session_tokens_carry_the_version():
    token = create_jwt_token(1, "a@example.com", "hash", 4)
    payload = decode_jwt_token(token)
    assert payload["sv"] == 4 and payload["pwh"] == password_fingerprint("hash")


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_audit_records_actor_org_and_ip(monkeypatch):
    add = AsyncMock()
    monkeypatch.setattr(audit.db_client, "add_audit_event", add)
    request = SimpleNamespace(headers={"x-forwarded-for": "203.0.113.9"}, client=None)
    await audit.record(
        audit.ROLE_CHANGED,
        user=SimpleNamespace(id=7, email="o@example.com", selected_organization_id=42),
        target="t@example.com",
        details={"from": "viewer", "to": "admin"},
        request=request,
    )
    kwargs = add.await_args.kwargs
    assert kwargs["organization_id"] == 42 and kwargs["actor_user_id"] == 7
    assert kwargs["ip_address"] == "203.0.113.9"
    assert kwargs["details"] == {"from": "viewer", "to": "admin"}


@pytest.mark.asyncio
async def test_audit_failure_never_breaks_the_action(monkeypatch):
    monkeypatch.setattr(
        audit.db_client, "add_audit_event", AsyncMock(side_effect=RuntimeError("db"))
    )
    await audit.record(audit.SIGN_IN, user=SimpleNamespace(id=1))


# ---------------------------------------------------------------------------
# CAPTCHA
# ---------------------------------------------------------------------------


def _request():
    return SimpleNamespace(headers={}, client=SimpleNamespace(host="198.51.100.4"))


@pytest.mark.asyncio
async def test_captcha_is_off_without_a_secret(monkeypatch):
    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    await captcha.require_captcha(None, _request())


@pytest.mark.parametrize(
    "token,verdict,passes",
    [(None, True, False), ("tok", True, True), ("tok", False, False)],
)
@pytest.mark.asyncio
async def test_captcha_checks_turnstile(monkeypatch, token, verdict, passes):
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "secret")
    seen = []
    real = httpx.AsyncClient

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"success": verdict})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}),
    )
    if passes:
        await captcha.require_captcha(token, _request())
        assert b"remoteip=198.51.100.4" in seen[0].content
    else:
        with pytest.raises(HTTPException) as exc:
            await captcha.require_captcha(token, _request())
        assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_captcha_fails_closed_when_turnstile_is_down(monkeypatch):
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "secret")
    real = httpx.AsyncClient

    def handler(request):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}),
    )
    with pytest.raises(HTTPException):
        await captcha.require_captcha("tok", _request())
