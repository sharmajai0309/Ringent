from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.services.auth import admin_bootstrap


@pytest.mark.asyncio
async def test_skips_when_no_admin_credentials_configured(monkeypatch):
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_EMAIL", None)
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_PASSWORD", None)
    any_superuser_exists = AsyncMock()
    monkeypatch.setattr(
        admin_bootstrap.db_client, "any_superuser_exists", any_superuser_exists
    )

    await admin_bootstrap.ensure_default_admin_exists()

    any_superuser_exists.assert_not_awaited()


@pytest.mark.asyncio
async def test_skips_when_a_superuser_already_exists(monkeypatch):
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_PASSWORD", "secret")
    monkeypatch.setattr(
        admin_bootstrap.db_client, "any_superuser_exists", AsyncMock(return_value=True)
    )
    get_or_create = AsyncMock()
    monkeypatch.setattr(
        admin_bootstrap.db_client, "get_or_create_superuser_with_email", get_or_create
    )

    await admin_bootstrap.ensure_default_admin_exists()

    get_or_create.assert_not_awaited()


@pytest.mark.asyncio
async def test_seeds_superuser_and_a_personal_organization_when_missing(monkeypatch):
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_PASSWORD", "secret")
    monkeypatch.setattr(
        admin_bootstrap.db_client, "any_superuser_exists", AsyncMock(return_value=False)
    )
    created_user = SimpleNamespace(
        id=1,
        email="admin@example.com",
        provider_id="oss_1_abc",
        selected_organization_id=None,
    )
    monkeypatch.setattr(
        admin_bootstrap.db_client,
        "get_or_create_superuser_with_email",
        AsyncMock(return_value=created_user),
    )
    create_personal_organization = AsyncMock(return_value=99)
    monkeypatch.setattr(
        admin_bootstrap, "create_personal_organization", create_personal_organization
    )
    profile = AsyncMock()
    monkeypatch.setattr(
        admin_bootstrap.db_client, "update_organization_profile", profile
    )

    await admin_bootstrap.ensure_default_admin_exists()

    create_personal_organization.assert_awaited_once_with(created_user)
    # The admin skips the customer first-run steps.
    profile.assert_awaited_once_with(99, name="Ringent admin", complete=True)


@pytest.mark.asyncio
async def test_does_not_create_a_second_organization_for_an_existing_admin(
    monkeypatch,
):
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setattr(admin_bootstrap.constants, "ADMIN_PASSWORD", "secret")
    monkeypatch.setattr(
        admin_bootstrap.db_client, "any_superuser_exists", AsyncMock(return_value=False)
    )
    promoted_user = SimpleNamespace(
        id=1,
        email="admin@example.com",
        provider_id="oss_1_abc",
        selected_organization_id=7,
    )
    monkeypatch.setattr(
        admin_bootstrap.db_client,
        "get_or_create_superuser_with_email",
        AsyncMock(return_value=promoted_user),
    )
    create_personal_organization = AsyncMock()
    monkeypatch.setattr(
        admin_bootstrap, "create_personal_organization", create_personal_organization
    )

    await admin_bootstrap.ensure_default_admin_exists()

    create_personal_organization.assert_not_awaited()
