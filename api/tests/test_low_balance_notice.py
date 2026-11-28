"""The owner hears once when a call takes the wallet low or empty."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.services.billing import config, service


@pytest.fixture(autouse=True)
def _rates(monkeypatch):
    monkeypatch.setattr(config, "BILLING_MIN_BALANCE_MINOR", 400)
    monkeypatch.setattr(config, "BILLING_LOW_BALANCE_MINUTES", 10)


def test_crossing_the_warning_line_says_low_once():
    # 10 minutes at 400 paise a minute = 4000.
    assert service.balance_notice_kind(4100, 3700, 400) == "low"
    assert service.balance_notice_kind(3700, 3300, 400) is None  # already below
    assert service.balance_notice_kind(9000, 8600, 400) is None  # still well above


def test_calls_being_refused_says_empty_even_when_low_was_already_sent():
    assert service.balance_notice_kind(600, 100, 400) == "empty"
    assert service.balance_notice_kind(100, -300, 400) is None  # already empty


def test_one_big_call_from_plenty_to_empty_sends_only_empty():
    assert service.balance_notice_kind(9000, 0, 400) == "empty"


def test_the_warning_is_off_when_set_to_zero_minutes(monkeypatch):
    monkeypatch.setattr(config, "BILLING_LOW_BALANCE_MINUTES", 0)
    assert service.balance_notice_kind(4100, 3700, 400) is None


async def test_owners_are_emailed_and_a_mail_failure_is_swallowed(monkeypatch):
    sent = []

    async def send(email):
        sent.append(email)
        if len(sent) == 2:
            raise RuntimeError("smtp down")

    monkeypatch.setattr(
        service.db_client,
        "get_organization_owner_emails",
        AsyncMock(return_value=["a@example.com", "b@example.com", "c@example.com"]),
    )
    monkeypatch.setattr("api.services.email.send_email", send)

    await service._notify_balance(7, "low", 3700, 400)

    assert [e.to for e in sent] == ["a@example.com", "b@example.com"]
    assert "₹37.00" in sent[0].text and "9 more minutes" in sent[0].text


async def test_charging_a_run_that_crosses_the_line_sends_the_mail(monkeypatch):
    monkeypatch.setattr(config, "BILLING_ENABLED", True)
    entry = SimpleNamespace(balance_after_minor=3700, amount_minor=-200)
    monkeypatch.setattr(service, "get_or_create_wallet", AsyncMock())
    monkeypatch.setattr(
        service.db_client, "apply_call_debit", AsyncMock(return_value=entry)
    )
    notify = AsyncMock()
    monkeypatch.setattr(service, "_notify_balance", notify)
    run = SimpleNamespace(
        id=1,
        mode="twilio",
        workflow=SimpleNamespace(organization_id=7),
        usage_info={"call_duration_seconds": 60},
        extra={},
    )

    await service.charge_completed_run(run)

    # 60 s at the default 200 paise a minute: 3900 before, 3700 after; low line is 2000.
    notify.assert_not_awaited()
    entry.balance_after_minor = 1900
    await service.charge_completed_run(run)
    notify.assert_awaited_once_with(
        7, "low", 1900, config.BILLING_PRICE_PER_MINUTE_MINOR
    )
