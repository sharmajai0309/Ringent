"""First-run profile: validation, saving a step, completion and the trial credit."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.routes import onboarding as onboarding_routes
from api.schemas.onboarding_profile import (
    ProfileUpdate,
    normalize_phone,
    normalize_website,
)
from api.services.onboarding import profile as profile_service

# --- validation ---------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("98765 43210", "+919876543210"),
        ("+91 98765-43210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("+44 20 7946 0958", "+442079460958"),
    ],
)
def test_phone_numbers_are_normalised(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "raw", ["12345", "5876543210", "abcdefghij", "+12", "98765 4321"]
)
def test_bad_phone_numbers_are_refused(raw):
    with pytest.raises(ValueError):
        normalize_phone(raw)


def test_website_gets_a_scheme_and_must_look_like_a_site():
    assert normalize_website("www.example.com") == "https://www.example.com"
    assert normalize_website("http://shop.in/x") == "http://shop.in/x"
    for bad in ("nodots", "ftp://example.com", "https://"):
        with pytest.raises(ValueError):
            normalize_website(bad)


def test_names_are_trimmed_and_cannot_be_blank_but_optional_fields_can_be_cleared():
    update = ProfileUpdate(
        name="  Asha   Rao ",
        company_name="Glow  Salon",
        phone="",
        website="",
        job_title="",
    )
    assert update.name == "Asha Rao" and update.company_name == "Glow Salon"
    assert update.phone == "" and update.website == "" and update.job_title == ""
    with pytest.raises(ValidationError):
        ProfileUpdate(name="   ")
    with pytest.raises(ValidationError):
        ProfileUpdate(company_name="")


def test_unknown_choices_are_rejected():
    for field, value in [
        ("business_type", "bank"),
        ("call_use", "sms"),
        ("monthly_calls", "lots"),
        ("team_size", "1000"),
        ("source", "tv"),
        ("account_type", "reseller"),
        ("job_title", "ceo"),
    ]:
        with pytest.raises(ValidationError):
            ProfileUpdate(**{field: value})


# --- saving -------------------------------------------------------------------


def _user():
    return SimpleNamespace(id=7, selected_organization_id=42, name=None)


def _org(**overrides):
    values = dict(
        id=42,
        name=None,
        profile=None,
        account_type="business",
        account_type_locked=False,
        profile_completed_at=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class _Db:
    """A tiny in-memory stand-in for the two database calls the service makes."""

    def __init__(self, monkeypatch, org, user_name=None):
        self.org = org
        self.user = SimpleNamespace(id=7, name=user_name, phone=None, job_title=None)
        self.grants = AsyncMock(return_value=25000)
        db = profile_service.db_client
        monkeypatch.setattr(
            db, "get_user_by_id", AsyncMock(side_effect=lambda _id: self.user)
        )
        monkeypatch.setattr(
            db, "get_organization_by_id", AsyncMock(side_effect=lambda _id: self.org)
        )
        monkeypatch.setattr(
            db, "update_user_profile", AsyncMock(side_effect=self._update_user)
        )
        monkeypatch.setattr(
            db, "update_organization_profile", AsyncMock(side_effect=self._update_org)
        )
        monkeypatch.setattr(
            db, "set_organization_account_type", AsyncMock(side_effect=self._set_type)
        )
        monkeypatch.setattr(
            profile_service.platform_settings,
            "grant_business_trial_credit",
            self.grants,
        )

    async def _update_user(self, _id, **fields):
        for key, value in fields.items():
            setattr(self.user, key, value)

    async def _update_org(self, _id, *, name=None, profile=None, complete=False):
        if name is not None:
            self.org.name = name
        if profile:
            self.org.profile = {**(self.org.profile or {}), **profile}
        if complete and self.org.profile_completed_at is None:
            self.org.profile_completed_at = object()
            return True
        return False

    async def _set_type(self, _id, account_type=None, locked=None):
        if account_type:
            self.org.account_type = account_type


@pytest.mark.asyncio
async def test_step_two_saves_but_does_not_complete(monkeypatch):
    db = _Db(monkeypatch, _org(), user_name="Asha Rao")
    profile, changes = await profile_service.save_profile(
        _user(),
        ProfileUpdate(company_name="Glow Salon", phone="98765 43210", city="Pune"),
        can_edit_company=True,
    )
    assert (
        profile.company_name == "Glow Salon"
        and profile.phone == "+919876543210"
        and profile.city == "Pune"
    )
    assert profile.completed is False and changes["completed"] is False
    db.grants.assert_not_awaited()


@pytest.mark.asyncio
async def test_step_three_completes_and_a_business_gets_the_trial_credit_once(
    monkeypatch,
):
    db = _Db(monkeypatch, _org(name="Glow Salon"), user_name="Asha Rao")

    profile, changes = await profile_service.save_profile(
        _user(),
        ProfileUpdate(
            account_type="business", business_type="salon", monthly_calls="under_500"
        ),
        can_edit_company=True,
    )
    assert profile.completed and changes["completed"] is True
    assert profile.trial_credit_minor == 25000
    db.grants.assert_awaited_once_with(42)

    # Editing later never grants again.
    again, changes = await profile_service.save_profile(
        _user(), ProfileUpdate(city="Mumbai"), can_edit_company=True
    )
    assert again.trial_credit_minor == 0 and changes["completed"] is False
    db.grants.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("account_type", ["developer", "enterprise"])
async def test_other_types_get_no_trial_credit(monkeypatch, account_type):
    db = _Db(monkeypatch, _org(name="Acme", account_type="business"), user_name="Dev")
    profile, _ = await profile_service.save_profile(
        _user(),
        ProfileUpdate(account_type=account_type, business_type="other"),
        can_edit_company=True,
    )
    assert profile.completed and profile.account_type == account_type
    db.grants.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_locked_type_is_kept_but_the_rest_still_saves(monkeypatch):
    db = _Db(
        monkeypatch,
        _org(name="Acme", account_type="enterprise", account_type_locked=True),
        user_name="Dev",
    )
    profile, _ = await profile_service.save_profile(
        _user(),
        ProfileUpdate(account_type="business", business_type="other"),
        can_edit_company=True,
    )
    assert profile.account_type == "enterprise" and profile.business_type == "other"
    db.grants.assert_not_awaited()


@pytest.mark.asyncio
async def test_completion_needs_name_company_and_business_type(monkeypatch):
    _Db(monkeypatch, _org(name="Acme"), user_name=None)
    profile, _ = await profile_service.save_profile(
        _user(), ProfileUpdate(business_type="shop"), can_edit_company=True
    )
    assert profile.completed is False  # no person name yet


@pytest.mark.asyncio
async def test_a_member_cannot_change_company_details_but_can_change_their_own(
    monkeypatch,
):
    _Db(monkeypatch, _org(name="Acme"), user_name="Old")
    with pytest.raises(profile_service.CompanyEditNotAllowed):
        await profile_service.save_profile(
            _user(), ProfileUpdate(company_name="Hijack"), can_edit_company=False
        )
    profile, _ = await profile_service.save_profile(
        _user(),
        ProfileUpdate(name="New Name", job_title="developer"),
        can_edit_company=False,
    )
    assert profile.name == "New Name" and profile.job_title == "developer"


@pytest.mark.asyncio
async def test_clearing_an_optional_field_removes_it(monkeypatch):
    _Db(
        monkeypatch,
        _org(name="Acme", profile={"city": "Pune", "business_type": "shop"}),
        user_name="A",
    )
    profile, _ = await profile_service.save_profile(
        _user(), ProfileUpdate(city=""), can_edit_company=True
    )
    assert profile.city is None and profile.business_type == "shop"


# --- the route ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_route_turns_a_company_edit_without_permission_into_403(monkeypatch):
    monkeypatch.setattr(
        onboarding_routes, "_can_edit_company", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(
        onboarding_routes.profile_service,
        "save_profile",
        AsyncMock(side_effect=profile_service.CompanyEditNotAllowed()),
    )
    with pytest.raises(HTTPException) as exc:
        await onboarding_routes.save_profile(
            ProfileUpdate(company_name="X"), SimpleNamespace(), _user()
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_route_audits_the_change(monkeypatch):
    monkeypatch.setattr(
        onboarding_routes, "_can_edit_company", AsyncMock(return_value=True)
    )
    result = SimpleNamespace(completed=True)
    monkeypatch.setattr(
        onboarding_routes.profile_service,
        "save_profile",
        AsyncMock(return_value=(result, {"fields": ["name"], "completed": True})),
    )
    record = AsyncMock()
    monkeypatch.setattr(onboarding_routes.audit, "record", record)

    assert (
        await onboarding_routes.save_profile(
            ProfileUpdate(name="A"), SimpleNamespace(), _user()
        )
        is result
    )
    assert record.await_args.args == (onboarding_routes.audit.PROFILE_UPDATED,)
    assert record.await_args.kwargs["details"] == {
        "fields": ["name"],
        "completed": True,
    }
