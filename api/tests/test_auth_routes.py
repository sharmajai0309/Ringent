from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.routes.auth as auth_routes
from api import constants
from api.routes.auth import router
from api.services.auth import depends as auth_depends
from api.services.auth.depends import get_user_any_status


def _make_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


def test_stack_mode_hides_email_password_auth_routes(monkeypatch):
    monkeypatch.setattr(auth_depends, "AUTH_PROVIDER", "stack")
    client = TestClient(_make_test_app())

    signup_response = client.post(
        "/auth/signup",
        json={
            "email": "user@example.com",
            "password": "password123",
            "name": "User",
        },
    )
    login_response = client.post(
        "/auth/login",
        json={
            "email": "user@example.com",
            "password": "password123",
        },
    )

    assert signup_response.status_code == 404
    assert signup_response.json() == {"detail": "Not found"}
    assert login_response.status_code == 404
    assert login_response.json() == {"detail": "Not found"}


def test_signup_disabled_returns_403(monkeypatch):
    monkeypatch.setattr(auth_routes, "ENABLE_SIGNUP", False)
    client = TestClient(_make_test_app())

    response = client.post(
        "/auth/signup",
        json={
            "email": "user@example.com",
            "password": "password123",
            "name": "User",
        },
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Signup is disabled"}


def test_stack_mode_keeps_current_user_route_available(monkeypatch):
    monkeypatch.setattr(auth_depends, "AUTH_PROVIDER", "stack")
    monkeypatch.setattr(constants, "AUTH_PROVIDER", "stack")
    app = _make_test_app()
    app.dependency_overrides[get_user_any_status] = lambda: SimpleNamespace(
        id=7,
        email="user@example.com",
        selected_organization_id=42,
        provider_id="stack-user-1",
    )
    monkeypatch.setattr(
        auth_depends.db_client,
        "get_organization_status",
        AsyncMock(return_value="approved"),
    )
    monkeypatch.setattr(
        auth_depends.db_client,
        "get_organization_by_id",
        AsyncMock(
            return_value=SimpleNamespace(
                account_type="business",
                account_type_locked=False,
                profile_completed_at=None,
            )
        ),
    )
    monkeypatch.setattr(
        auth_depends.db_client,
        "get_organization_member_role",
        AsyncMock(return_value="viewer"),
    )
    client = TestClient(app)

    response = client.get("/auth/me")

    assert response.status_code == 200
    body = response.json()
    # The stored role decides on Stack Auth too: a viewer is not an owner.
    assert body.pop("role") == "viewer"
    assert "billing.manage" not in body.pop("permissions")
    assert body == {
        "id": 7,
        "email": "user@example.com",
        "name": None,
        "organization_id": 42,
        "provider_id": "stack-user-1",
        "email_verified": True,
        "email_verification_required": False,
        "account_type": "business",
        "account_type_locked": False,
        "profile_completed": False,
        "organization_status": "approved",
        "organization_status_message": None,
        "is_superuser": False,
    }
