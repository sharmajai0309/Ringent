"""Platform approval of organizations: pending, approved, rejected, suspended."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api import constants
from api.services import organization_status, quota_service
from api.services.auth import depends as auth_depends
from api.services.organization_status import StatusChangeError
from api.utils.auth import create_jwt_token, hash_password


def _user(**overrides):
    values = dict(
        id=7,
        email="owner@example.com",
        provider_id="oss_7",
        password_hash=hash_password("Correct#Pass1"),
        selected_organization_id=42,
        session_version=0,
        is_superuser=False,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _status(monkeypatch, value):
    monkeypatch.setattr(
        organization_status.db_client,
        "get_organization_status",
        AsyncMock(return_value=value),
    )


# --------------------------------------------------------------------------
# New organizations
# --------------------------------------------------------------------------


def test_new_organizations_wait_for_approval_when_required(monkeypatch):
    monkeypatch.setattr(constants, "REQUIRE_ORGANIZATION_APPROVAL", True)
    assert organization_status.initial_status() == "pending"
    monkeypatch.setattr(constants, "REQUIRE_ORGANIZATION_APPROVAL", False)
    assert organization_status.initial_status() == "approved"


# --------------------------------------------------------------------------
# API enforcement
# --------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["pending", "rejected", "suspended", None])
async def test_blocked_organizations_get_403(monkeypatch, status):
    _status(monkeypatch, status)
    with pytest.raises(HTTPException) as exc:
        await auth_depends.ensure_organization_active(_user())
    assert exc.value.status_code == 403
    assert exc.value.detail == organization_status.blocked_message(status)


@pytest.mark.asyncio
async def test_approved_organizations_pass(monkeypatch):
    _status(monkeypatch, "approved")
    await auth_depends.ensure_organization_active(_user())


@pytest.mark.asyncio
async def test_superusers_are_never_blocked(monkeypatch):
    lookup = AsyncMock(return_value="suspended")
    monkeypatch.setattr(
        organization_status.db_client, "get_organization_status", lookup
    )
    await auth_depends.ensure_organization_active(_user(is_superuser=True))
    lookup.assert_not_awaited()


@pytest.mark.asyncio
async def test_session_of_a_suspended_member_is_refused(monkeypatch):
    user = _user()
    token = create_jwt_token(user.id, user.email, user.password_hash, 0)
    monkeypatch.setattr(auth_depends, "AUTH_PROVIDER", "local")
    monkeypatch.setattr(
        auth_depends.db_client, "get_user_by_id", AsyncMock(return_value=user)
    )
    monkeypatch.setattr(auth_depends, "ensure_organization_bootstrapped", AsyncMock())
    _status(monkeypatch, "suspended")

    with pytest.raises(HTTPException) as exc:
        await auth_depends.get_user(authorization=f"Bearer {token}")
    assert exc.value.status_code == 403

    # Who-am-I, sign out and team switching still work.
    assert (
        await auth_depends.get_user_any_status(authorization=f"Bearer {token}") is user
    )


@pytest.mark.asyncio
async def test_api_key_of_a_pending_organization_is_refused(monkeypatch):
    user = _user(selected_organization_id=None)
    monkeypatch.setattr(
        auth_depends.db_client,
        "validate_api_key",
        AsyncMock(
            return_value=SimpleNamespace(
                created_by=user.id, organization_id=42, key_prefix="rs_"
            )
        ),
    )
    monkeypatch.setattr(
        auth_depends.db_client, "get_user_by_id", AsyncMock(return_value=user)
    )
    _status(monkeypatch, "pending")

    with pytest.raises(HTTPException) as exc:
        await auth_depends.get_user(x_api_key="rs_secret")
    assert exc.value.status_code == 403


# --------------------------------------------------------------------------
# Calls (telephony, campaigns, embeds and public triggers share this check)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["pending", "rejected", "suspended"])
async def test_calls_are_refused_for_blocked_organizations(monkeypatch, status):
    monkeypatch.setattr(
        quota_service.db_client,
        "get_workflow",
        AsyncMock(return_value=SimpleNamespace(id=3, user_id=9)),
    )
    monkeypatch.setattr(
        quota_service.db_client,
        "get_user_by_id",
        AsyncMock(return_value=SimpleNamespace(id=9)),
    )
    _status(monkeypatch, status)

    result = await quota_service.authorize_workflow_run_start(
        workflow_id=3, organization_id=42
    )

    assert not result.has_quota
    assert result.error_code == "organization_not_active"


# --------------------------------------------------------------------------
# Status changes
# --------------------------------------------------------------------------


def _transition(monkeypatch, current, *, applied=True):
    _status(monkeypatch, current)
    setter = AsyncMock(return_value=applied)
    monkeypatch.setattr(
        organization_status.db_client, "set_organization_status", setter
    )
    return setter


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "current,target",
    [
        ("pending", "approved"),
        ("pending", "rejected"),
        ("approved", "suspended"),
        ("suspended", "approved"),
        ("rejected", "approved"),
    ],
)
async def test_allowed_status_changes(monkeypatch, current, target):
    setter = _transition(monkeypatch, current)
    change = await organization_status.change_status(
        42, target, actor_user_id=1, reason="  checked KYC  "
    )
    assert (change.previous, change.status) == (current, target)
    setter.assert_awaited_once_with(
        42, status=target, expected_status=current, reason="checked KYC", changed_by=1
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "current,target",
    [
        ("pending", "suspended"),
        ("rejected", "suspended"),
        ("suspended", "rejected"),
        ("approved", "rejected"),
    ],
)
async def test_disallowed_status_changes(monkeypatch, current, target):
    setter = _transition(monkeypatch, current)
    with pytest.raises(StatusChangeError) as exc:
        await organization_status.change_status(42, target, actor_user_id=1)
    assert exc.value.status_code == 409
    setter.assert_not_awaited()


@pytest.mark.asyncio
async def test_status_change_errors(monkeypatch):
    _transition(monkeypatch, "approved")
    with pytest.raises(StatusChangeError) as exc:
        await organization_status.change_status(42, "approved", actor_user_id=1)
    assert exc.value.status_code == 409

    with pytest.raises(StatusChangeError) as exc:
        await organization_status.change_status(42, "pending", actor_user_id=1)
    assert exc.value.status_code == 400

    _transition(monkeypatch, None)
    with pytest.raises(StatusChangeError) as exc:
        await organization_status.change_status(42, "approved", actor_user_id=1)
    assert exc.value.status_code == 404

    # Another superuser changed it between the read and the write.
    _transition(monkeypatch, "pending", applied=False)
    with pytest.raises(StatusChangeError) as exc:
        await organization_status.change_status(42, "approved", actor_user_id=1)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_owners_hear_about_a_restore(monkeypatch):
    monkeypatch.setattr(
        organization_status.db_client,
        "get_organization_owner_emails",
        AsyncMock(return_value=["owner@example.com"]),
    )
    sent = []

    async def fake_send(email):
        sent.append(email)

    monkeypatch.setattr("api.services.email.send_email", fake_send)
    await organization_status.notify_owners(
        organization_status.StatusChange(42, "suspended", "approved")
    )
    assert [e.to for e in sent] == ["owner@example.com"]
    assert "active again" in sent[0].subject


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_status_is_stored_and_listed(db_session):
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        org_provider_id=f"approval-{uuid.uuid4().hex}",
        user_id=None,
        status="pending",
    )
    assert await db_session.get_organization_status(org.id) == "pending"

    rows, total = await db_session.list_organizations_for_review(
        status="pending", offset=0, limit=100, organization_id=org.id
    )
    assert total == 1
    assert rows[0]["id"] == org.id
    assert rows[0]["member_count"] == 0

    assert await db_session.set_organization_status(
        org.id,
        status="approved",
        expected_status="pending",
        reason=None,
        changed_by=None,
    )
    # A stale expected status doesn't overwrite the newer one.
    assert not await db_session.set_organization_status(
        org.id,
        status="rejected",
        expected_status="pending",
        reason=None,
        changed_by=None,
    )
    assert await db_session.get_organization_status(org.id) == "approved"
    assert (await db_session.count_organizations_by_status()).get("approved", 0) >= 1


@pytest.mark.asyncio
async def test_existing_style_organizations_default_to_approved(db_session):
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        org_provider_id=f"approval-{uuid.uuid4().hex}", user_id=None
    )
    assert await db_session.get_organization_status(org.id) == "approved"
