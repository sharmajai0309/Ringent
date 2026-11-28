"""Account types (business / developer / enterprise): signup, self-service switch, superuser control."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.routes import auth as auth_routes
from api.routes import organization as organization_routes
from api.routes import superuser as superuser_routes
from api.schemas.auth import SignupRequest
from api.services import account_type as account_types
from api.services.auth import account
from api.services.security import audit


def _user(**overrides):
    values = dict(
        id=7,
        email="owner@example.com",
        provider_id="oss_7",
        selected_organization_id=42,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _org(**overrides):
    values = dict(
        id=42,
        account_type="developer",
        account_type_locked=False,
        profile_completed_at=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def test_signup_defaults_to_developer_and_rejects_unknown_types():
    base = dict(email="a@example.com", password="Correct#Pass1")
    assert SignupRequest(**base).account_type == "developer"
    for value in account_types.ACCOUNT_TYPES:
        assert SignupRequest(**base, account_type=value).account_type == value
    with pytest.raises(ValidationError):
        SignupRequest(**base, account_type="reseller")


@pytest.mark.asyncio
async def test_new_organization_gets_the_chosen_type(monkeypatch):
    get_or_create = AsyncMock(return_value=(SimpleNamespace(id=42), True))
    monkeypatch.setattr(
        account.db_client, "get_or_create_organization_by_provider_id", get_or_create
    )
    monkeypatch.setattr(account.db_client, "add_user_to_organization", AsyncMock())
    monkeypatch.setattr(
        account.db_client, "update_user_selected_organization", AsyncMock()
    )
    monkeypatch.setattr(account, "ensure_organization_bootstrapped", AsyncMock())

    await account.create_personal_organization(_user(), account_type="business")

    assert get_or_create.await_args.kwargs["account_type"] == "business"


@pytest.mark.asyncio
async def test_member_can_switch_type_and_it_is_audited(monkeypatch):
    monkeypatch.setattr(
        organization_routes.db_client,
        "get_organization_by_id",
        AsyncMock(return_value=_org()),
    )
    setter = AsyncMock()
    monkeypatch.setattr(
        organization_routes.db_client, "set_organization_account_type", setter
    )
    record = AsyncMock()
    monkeypatch.setattr(organization_routes.audit, "record", record)

    response = await organization_routes.change_account_type(
        organization_routes.AccountTypeRequest(account_type="business"),
        MagicMock(),
        _user(),
    )

    assert response.account_type == "business"
    setter.assert_awaited_once_with(42, account_type="business")
    assert record.await_args.args == (audit.ACCOUNT_TYPE_CHANGED,)
    assert record.await_args.kwargs["details"] == {
        "from": "developer",
        "to": "business",
    }


@pytest.mark.asyncio
async def test_switching_to_the_same_type_writes_nothing(monkeypatch):
    monkeypatch.setattr(
        organization_routes.db_client,
        "get_organization_by_id",
        AsyncMock(return_value=_org()),
    )
    setter = AsyncMock()
    monkeypatch.setattr(
        organization_routes.db_client, "set_organization_account_type", setter
    )
    record = AsyncMock()
    monkeypatch.setattr(organization_routes.audit, "record", record)

    await organization_routes.change_account_type(
        organization_routes.AccountTypeRequest(account_type="developer"),
        MagicMock(),
        _user(),
    )

    setter.assert_not_awaited()
    record.assert_not_awaited()


@pytest.mark.asyncio
async def test_locked_type_cannot_be_switched_by_members(monkeypatch):
    monkeypatch.setattr(
        organization_routes.db_client,
        "get_organization_by_id",
        AsyncMock(return_value=_org(account_type_locked=True)),
    )
    setter = AsyncMock()
    monkeypatch.setattr(
        organization_routes.db_client, "set_organization_account_type", setter
    )

    with pytest.raises(HTTPException) as exc:
        await organization_routes.change_account_type(
            organization_routes.AccountTypeRequest(account_type="enterprise"),
            MagicMock(),
            _user(),
        )

    assert exc.value.status_code == 403
    setter.assert_not_awaited()


@pytest.mark.asyncio
async def test_superuser_sets_type_and_lock_and_it_is_audited(monkeypatch):
    monkeypatch.setattr(
        superuser_routes.db_client,
        "get_organization_by_id",
        AsyncMock(return_value=_org()),
    )
    setter = AsyncMock()
    monkeypatch.setattr(
        superuser_routes.db_client, "set_organization_account_type", setter
    )
    row = dict(
        id=42,
        status="approved",
        status_reason=None,
        status_changed_at=None,
        created_at=None,
        owner_email="owner@example.com",
        member_count=1,
        account_type="business",
        account_type_locked=True,
    )
    monkeypatch.setattr(
        superuser_routes.db_client,
        "list_organizations_for_review",
        AsyncMock(return_value=([row], 1)),
    )
    record = AsyncMock()
    monkeypatch.setattr(superuser_routes.audit, "record", record)

    response = await superuser_routes.change_organization_account_type(
        42,
        superuser_routes.OrganizationAccountTypeRequest(
            account_type="business", locked=True
        ),
        MagicMock(),
        _user(is_superuser=True),
    )

    setter.assert_awaited_once_with(42, account_type="business", locked=True)
    assert response.account_type == "business" and response.account_type_locked is True
    assert record.await_args.kwargs["details"] == {
        "from": "developer",
        "to": "business",
        "locked": True,
    }


@pytest.mark.asyncio
async def test_superuser_change_of_unknown_organization_is_404(monkeypatch):
    monkeypatch.setattr(
        superuser_routes.db_client,
        "get_organization_by_id",
        AsyncMock(return_value=None),
    )
    with pytest.raises(HTTPException) as exc:
        await superuser_routes.change_organization_account_type(
            999,
            superuser_routes.OrganizationAccountTypeRequest(locked=True),
            MagicMock(),
            _user(is_superuser=True),
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_me_reports_type_and_lock(monkeypatch):
    monkeypatch.setattr(auth_routes, "get_role", AsyncMock(return_value="owner"))
    monkeypatch.setattr(
        auth_routes.db_client,
        "get_organization_by_id",
        AsyncMock(
            return_value=_org(account_type="enterprise", account_type_locked=True)
        ),
    )
    monkeypatch.setattr(
        auth_routes.organization_status,
        "get_status",
        AsyncMock(return_value="approved"),
    )
    user = _user(email_verified_at=None, password_hash=None, is_superuser=False)

    me = await auth_routes.get_current_user(user)

    assert me.account_type == "enterprise" and me.account_type_locked is True
    assert me.profile_completed is False
