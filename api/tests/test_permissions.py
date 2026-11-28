"""Team-role permissions: the role matrix and its enforcement on real routes."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import constants
from api.routes.main import router as main_router
from api.services.auth import permissions
from api.services.auth.depends import get_user
from api.services.auth.permissions import (
    ROLES,
    Permission,
    check_permission,
    permissions_for,
)

pytestmark = pytest.mark.real_permissions

P = Permission


# ---------------------------------------------------------------------------
# The matrix
# ---------------------------------------------------------------------------


def test_owner_and_admin_can_do_everything():
    assert permissions_for("owner") == set(Permission)
    assert permissions_for("admin") == set(Permission)


@pytest.mark.parametrize(
    "role,allowed,denied",
    [
        (
            "developer",
            {
                P.AGENTS_EDIT,
                P.AGENTS_TEST,
                P.TOOLS_MANAGE,
                P.MODELS_MANAGE,
                P.API_KEYS_MANAGE,
            },
            {
                P.TEAM_MANAGE,
                P.BILLING_VIEW,
                P.TELEPHONY_MANAGE,
                P.CAMPAIGNS_MANAGE,
                P.SETTINGS_MANAGE,
            },
        ),
        (
            "supervisor",
            {
                P.CAMPAIGNS_MANAGE,
                P.COMPLIANCE_MANAGE,
                P.AGENTS_TEST,
                P.CALLS_VIEW,
                P.BILLING_VIEW,
            },
            {
                P.AGENTS_EDIT,
                P.API_KEYS_MANAGE,
                P.BILLING_MANAGE,
                P.TELEPHONY_MANAGE,
                P.TEAM_MANAGE,
            },
        ),
        (
            "viewer",
            {P.AGENTS_VIEW, P.CALLS_VIEW, P.CAMPAIGNS_VIEW, P.TEAM_VIEW},
            {
                P.AGENTS_EDIT,
                P.AGENTS_TEST,
                P.CAMPAIGNS_MANAGE,
                P.BILLING_VIEW,
                P.API_KEYS_MANAGE,
            },
        ),
    ],
)
def test_role_matrix(role, allowed, denied):
    granted = permissions_for(role)
    assert allowed <= granted
    assert not (denied & granted)


def test_unknown_or_missing_role_has_no_permissions():
    assert permissions_for(None) == frozenset()
    assert permissions_for("member") == frozenset()


def test_every_role_can_see_its_team():
    assert all(P.TEAM_VIEW in permissions_for(role) for role in ROLES)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["local", "stack"])
@pytest.mark.parametrize(
    "stored", ["owner", "admin", "developer", "supervisor", "viewer", None]
)
async def test_stored_role_decides_on_every_provider(monkeypatch, provider, stored):
    monkeypatch.setattr(constants, "AUTH_PROVIDER", provider)
    monkeypatch.setattr(
        permissions.db_client,
        "get_organization_member_role",
        AsyncMock(return_value=stored),
    )
    user = SimpleNamespace(id=1, selected_organization_id=2, is_superuser=False)
    assert await permissions.get_role(user) == stored
    can_bill = await permissions.has_permission(user, permissions.P.BILLING_MANAGE)
    assert can_bill == (stored in ("owner", "admin"))


@pytest.mark.asyncio
async def test_role_is_looked_up_once_per_request(monkeypatch):
    lookup = AsyncMock(return_value="viewer")
    monkeypatch.setattr(permissions.db_client, "get_organization_member_role", lookup)
    user = SimpleNamespace(id=1, selected_organization_id=2, is_superuser=False)

    await check_permission(user, P.AGENTS_VIEW)
    with pytest.raises(Exception):
        await check_permission(user, P.AGENTS_EDIT)
    lookup.assert_awaited_once_with(1, 2)


# ---------------------------------------------------------------------------
# Enforcement on real routes
# ---------------------------------------------------------------------------


@pytest.fixture
def as_role(monkeypatch):
    """A client acting as a team member with the given role."""
    monkeypatch.setattr(constants, "AUTH_PROVIDER", "local")

    def make(role):
        monkeypatch.setattr(
            permissions.db_client,
            "get_organization_member_role",
            AsyncMock(return_value=role),
        )
        app = FastAPI()
        app.include_router(main_router, prefix="/api/v1")
        app.dependency_overrides[get_user] = lambda: SimpleNamespace(
            id=7,
            email="t@example.com",
            provider_id="oss_7",
            selected_organization_id=42,
            is_superuser=False,
            password_hash=None,
            email_verified_at=None,
        )
        return TestClient(app, raise_server_exceptions=False)

    return make


REQUESTS = {
    "list agents": ("GET", "/api/v1/workflow/fetch", None),
    "edit agent": ("PUT", "/api/v1/workflow/999999", {"name": "x"}),
    "test chat": ("POST", "/api/v1/workflow/999999/text-chat/sessions", {}),
    "create campaign": ("POST", "/api/v1/campaign/create", {}),
    "add DND number": ("POST", "/api/v1/organizations/do-not-call", {}),
    "see credits": ("GET", "/api/v1/organizations/billing/credits", None),
    "top up": ("POST", "/api/v1/organizations/billing/topup/orders", {}),
    "list API keys": ("GET", "/api/v1/user/api-keys", None),
    "change models": ("PUT", "/api/v1/organizations/model-configurations/v2", {}),
    "list numbers": ("GET", "/api/v1/organizations/telephony-configs", None),
    "add numbers": ("POST", "/api/v1/organizations/telephony-configs", {}),
    "test phone call": ("POST", "/api/v1/telephony/initiate-call", {}),
    "set calling hours": (
        "PUT",
        "/api/v1/organizations/preferences",
        {"calling_hours_end": "20:00"},
    ),
    "change timezone": (
        "PUT",
        "/api/v1/organizations/preferences",
        {"timezone": "Asia/Kolkata"},
    ),
    "create tool": ("POST", "/api/v1/tools/", {}),
    "see team": ("GET", "/api/v1/organizations/team", None),
    "see audit log": ("GET", "/api/v1/organizations/audit-log", None),
}

ALLOWED = {
    "owner": set(REQUESTS),
    "admin": set(REQUESTS),
    "developer": {
        "list agents",
        "edit agent",
        "test chat",
        "list API keys",
        "change models",
        "list numbers",
        "test phone call",
        "create tool",
        "see team",
    },
    "supervisor": {
        "list agents",
        "test chat",
        "create campaign",
        "add DND number",
        "see credits",
        "list numbers",
        "test phone call",
        "set calling hours",
        "see team",
    },
    "viewer": {"list agents", "see team"},
    None: set(),
}


@pytest.mark.parametrize("role", list(ALLOWED))
def test_routes_enforce_the_role(as_role, role):
    client = as_role(role)
    mismatches = []
    for name, (method, path, body) in REQUESTS.items():
        response = client.request(method, path, json=body)
        denied = response.status_code == 403
        expected_denied = name not in ALLOWED[role]
        if denied != expected_denied:
            mismatches.append(f"{name}: {response.status_code} {response.text[:120]}")
    assert not mismatches, f"role={role}: " + "; ".join(mismatches)
