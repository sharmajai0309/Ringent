"""Trial credit for new business accounts, set from the admin panel."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from api.routes import superuser as superuser_routes
from api.services import platform_settings
from api.services.security import audit


def _db(monkeypatch, **methods):
    for name, mock in methods.items():
        monkeypatch.setattr(platform_settings.db_client, name, mock)


@pytest.mark.asyncio
async def test_unset_or_invalid_setting_means_no_credit(monkeypatch):
    for stored in (None, 0, -5, "100"):
        _db(monkeypatch, get_platform_setting=AsyncMock(return_value=stored))
        assert await platform_settings.get_business_trial_credit_minor() == 0


@pytest.mark.asyncio
async def test_grant_uses_the_admin_amount_and_reports_it(monkeypatch):
    grant = AsyncMock(return_value=SimpleNamespace(id=1))
    _db(
        monkeypatch,
        get_platform_setting=AsyncMock(return_value=25000),
        grant_credit_once=grant,
    )

    assert await platform_settings.grant_business_trial_credit(42) == 25000
    assert grant.await_args.kwargs == {
        "organization_id": 42,
        "origin": "trial",
        "amount_minor": 25000,
        "description": "Trial credit",
    }


@pytest.mark.asyncio
async def test_grant_already_made_reports_zero(monkeypatch):
    _db(
        monkeypatch,
        get_platform_setting=AsyncMock(return_value=25000),
        grant_credit_once=AsyncMock(return_value=None),
    )
    assert await platform_settings.grant_business_trial_credit(42) == 0


@pytest.mark.asyncio
async def test_amount_above_the_cap_is_refused(monkeypatch):
    save = AsyncMock()
    _db(monkeypatch, set_platform_setting=save)
    with pytest.raises(ValueError):
        await platform_settings.set_business_trial_credit_minor(
            platform_settings.MAX_TRIAL_CREDIT_MINOR + 1, updated_by=1
        )
    save.assert_not_awaited()


def test_negative_amount_is_rejected_by_the_admin_endpoint_model():
    with pytest.raises(ValidationError):
        superuser_routes.PlatformSettings(business_trial_credit_minor=-1)
    with pytest.raises(ValidationError):
        superuser_routes.PlatformSettings(
            business_trial_credit_minor=platform_settings.MAX_TRIAL_CREDIT_MINOR + 1
        )


@pytest.mark.asyncio
async def test_admin_saves_the_amount_and_it_is_audited(monkeypatch):
    monkeypatch.setattr(
        superuser_routes.platform_settings,
        "get_business_trial_credit_minor",
        AsyncMock(return_value=0),
    )
    save = AsyncMock()
    monkeypatch.setattr(
        superuser_routes.platform_settings, "set_business_trial_credit_minor", save
    )
    record = AsyncMock()
    monkeypatch.setattr(superuser_routes.audit, "record", record)

    response = await superuser_routes.save_platform_settings(
        superuser_routes.PlatformSettings(business_trial_credit_minor=50000),
        MagicMock(),
        SimpleNamespace(id=1),
    )

    assert response.business_trial_credit_minor == 50000
    save.assert_awaited_once_with(50000, updated_by=1)
    assert record.await_args.args == (audit.PLATFORM_SETTINGS_CHANGED,)
    assert record.await_args.kwargs["details"]["from"] == 0
    assert record.await_args.kwargs["details"]["to"] == 50000
