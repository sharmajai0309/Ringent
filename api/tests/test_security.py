"""Abuse protection: rate limits, brute-force lockout, password limits and
security headers. Uses the test Redis."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from api import constants
from api.routes import auth as auth_routes
from api.schemas.auth import SignupRequest
from api.services.auth import permissions
from api.services.auth.depends import get_user
from api.services.auth.permissions import Permission, router_guard
from api.services.security import rate_limit
from api.services.security.headers import SecurityHeadersMiddleware
from api.services.security.rate_limit import Limit
from api.utils.auth import hash_password, verify_password

pytestmark = pytest.mark.real_rate_limits


def _limit(limit: int, window: int = 60) -> Limit:
    return Limit(f"test_{uuid.uuid4().hex[:10]}", limit, window)


# ---------------------------------------------------------------------------
# Limiter
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_blocks_after_the_limit_and_counts_per_key():
    limit = _limit(3)
    results = [(await rate_limit.hit(limit, "a"))[0] for _ in range(4)]
    assert results == [True, True, True, False]
    assert (await rate_limit.hit(limit, "b"))[0] is True
    assert await rate_limit.peek(limit, "a") == 4


@pytest.mark.asyncio
async def test_retry_after_is_within_the_window():
    limit = _limit(1, window=120)
    await rate_limit.hit(limit, "k")
    allowed, retry_after = await rate_limit.hit(limit, "k")
    assert not allowed
    assert 0 < retry_after <= 120


@pytest.mark.asyncio
async def test_reset_clears_the_count():
    limit = _limit(1)
    await rate_limit.hit(limit, "k")
    await rate_limit.reset(limit, "k")
    assert await rate_limit.peek(limit, "k") == 0


@pytest.mark.asyncio
async def test_fails_open_when_redis_is_down(monkeypatch):
    async def broken():
        raise ConnectionError("redis down")

    monkeypatch.setattr(rate_limit, "_get_redis", broken)
    assert (await rate_limit.hit(_limit(0), "k"))[0] is True


@pytest.mark.asyncio
async def test_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(rate_limit, "ENABLED", False)
    assert (await rate_limit.hit(_limit(0), "k"))[0] is True


def _request(headers: dict, client=("10.0.0.9", 1234)) -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": client,
        }
    )


def test_client_ip_is_the_hop_the_proxy_added():
    # A client can prepend anything; the proxy appends the address it saw.
    request = _request({"X-Forwarded-For": "1.2.3.4, 203.0.113.7"})
    assert rate_limit.client_ip(request) == "203.0.113.7"
    assert rate_limit.client_ip(_request({})) == "10.0.0.9"


def test_per_ip_dependency_returns_429_with_retry_after():
    limit = _limit(2)
    app = FastAPI()

    @app.get("/x", dependencies=[Depends(rate_limit.per_ip(limit))])
    async def x():
        return {"ok": True}

    client = TestClient(app)
    headers = {"X-Forwarded-For": f"198.51.100.{uuid.uuid4().int % 250}"}
    codes = [client.get("/x", headers=headers).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    blocked = client.get("/x", headers=headers)
    assert int(blocked.headers["Retry-After"]) > 0
    # Another IP is unaffected.
    assert (
        client.get("/x", headers={"X-Forwarded-For": "192.0.2.200"}).status_code == 200
    )


def test_authenticated_api_requests_are_limited_per_user(monkeypatch):
    monkeypatch.setattr(rate_limit, "API_PER_USER", _limit(3))
    monkeypatch.setattr(permissions, "get_role", AsyncMock(return_value="owner"))
    app = FastAPI()
    user_id = uuid.uuid4().int % 10_000_000

    @app.get(
        "/thing",
        dependencies=[
            Depends(
                router_guard(read=Permission.AGENTS_VIEW, write=Permission.AGENTS_EDIT)
            )
        ],
    )
    async def thing():
        return {"ok": True}

    app.dependency_overrides[get_user] = lambda: SimpleNamespace(
        id=user_id, selected_organization_id=1, is_superuser=False
    )
    client = TestClient(app)
    codes = [client.get("/thing").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


# ---------------------------------------------------------------------------
# Sign-in brute force
# ---------------------------------------------------------------------------


@pytest.fixture
def login_client(monkeypatch):
    monkeypatch.setattr(constants, "AUTH_PROVIDER", "local")
    email = f"victim-{uuid.uuid4().hex[:8]}@example.com"
    user = SimpleNamespace(
        id=5,
        email=email,
        provider_id="oss_5",
        password_hash=hash_password("Correct#Pass1"),
        selected_organization_id=1,
        email_verified_at=None,
    )
    monkeypatch.setattr(
        auth_routes.db_client, "get_user_by_email", AsyncMock(return_value=user)
    )
    app = FastAPI()
    app.include_router(auth_routes.router)
    return TestClient(app), email


def _login(client, email, password, ip):
    return client.post(
        "/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": ip},
    )


def test_account_locks_after_ten_wrong_passwords_from_any_ip(login_client):
    client, email = login_client
    codes = [
        _login(client, email, "wrong-password", f"203.0.113.{i}").status_code
        for i in range(10)
    ]
    assert codes == [401] * 10
    locked = _login(client, email, "Correct#Pass1", "198.51.100.1")
    assert locked.status_code == 429
    assert "failed sign-in attempts" in locked.json()["detail"]


def test_successful_sign_in_clears_failures(login_client):
    client, email = login_client
    for i in range(5):
        _login(client, email, "wrong-password", "203.0.113.50")
    assert _login(client, email, "Correct#Pass1", "203.0.113.50").status_code == 200
    for i in range(9):
        assert (
            _login(client, email, "wrong-password", "203.0.113.50").status_code == 401
        )
    assert _login(client, email, "Correct#Pass1", "203.0.113.50").status_code == 200


def test_unknown_emails_count_as_failures_too(monkeypatch, login_client):
    client, _ = login_client
    monkeypatch.setattr(
        auth_routes.db_client, "get_user_by_email", AsyncMock(return_value=None)
    )
    email = f"nobody-{uuid.uuid4().hex[:8]}@example.com"
    for _ in range(10):
        assert _login(client, email, "x" * 10, "203.0.113.60").status_code == 401
    assert _login(client, email, "x" * 10, "203.0.113.60").status_code == 429


# ---------------------------------------------------------------------------
# Passwords and headers
# ---------------------------------------------------------------------------


def test_passwords_longer_than_bcrypt_allows_are_refused():
    with pytest.raises(ValueError, match="72 bytes"):
        SignupRequest(email="a@example.com", password="x" * 73)
    # Multi-byte characters count by bytes, not characters.
    with pytest.raises(ValueError, match="72 bytes"):
        SignupRequest(email="a@example.com", password="क" * 30)
    SignupRequest(email="a@example.com", password="x" * 72)


def test_overlong_password_at_sign_in_is_just_wrong():
    assert verify_password("x" * 200, hash_password("short-pass")) is False


def test_security_headers_on_every_response():
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/x")
    async def x():
        return {"ok": True}

    response = TestClient(app).get("/x")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
