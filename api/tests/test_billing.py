"""Tests for the local prepaid wallet billing and Razorpay integration."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import update

from api.db.models import WorkflowRunModel
from api.services import billing
from api.services.billing import config as billing_config
from api.services.billing import razorpay, service
from api.services.quota_service import authorize_workflow_run_start
from api.tasks.workflow_completion import sweep_unbilled_workflow_runs


async def _org(db_session):
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        org_provider_id=f"billing-{uuid.uuid4().hex}",
        user_id=None,
    )
    return org


def _sign(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


# --------------------------------------------------------------------------
# Wallet and ledger (database)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_wallet_signup_credit_is_granted_once(db_session):
    org = await _org(db_session)

    wallet = await db_session.ensure_wallet(org.id, signup_credit_minor=5000)
    again = await db_session.ensure_wallet(org.id, signup_credit_minor=5000)

    assert wallet.balance_minor == 5000
    assert again.balance_minor == 5000
    ledger = await db_session.list_ledger_entries(
        organization_id=org.id, page=1, limit=10
    )
    assert [(e.entry_type, e.origin, e.amount_minor) for e in ledger.entries] == [
        ("grant", "signup", 5000)
    ]


@pytest.mark.asyncio
async def test_ledger_tracks_balance_and_payment_is_credited_once(db_session):
    org_id = (await _org(db_session)).id
    await db_session.ensure_wallet(org_id)

    first = await db_session.apply_ledger_entry(
        organization_id=org_id,
        entry_type="purchase",
        amount_minor=20000,
        razorpay_payment_id="pay_1",
    )
    assert first.balance_after_minor == 20000
    duplicate = await db_session.apply_ledger_entry(
        organization_id=org_id,
        entry_type="purchase",
        amount_minor=20000,
        razorpay_payment_id="pay_1",
    )
    debit = await db_session.apply_ledger_entry(
        organization_id=org_id, entry_type="debit", amount_minor=-350
    )

    assert duplicate is None
    assert debit.balance_after_minor == 19650
    wallet = await db_session.get_wallet(org_id)
    assert wallet.balance_minor == 19650

    page = await db_session.list_ledger_entries(
        organization_id=org_id, page=1, limit=10, entry_types=["debit"]
    )
    assert page.total_count == 1
    assert page.total_debits_minor == 350


# --------------------------------------------------------------------------
# Charging and authorization
# --------------------------------------------------------------------------


def test_charge_is_per_second_and_rounds_up(monkeypatch):
    monkeypatch.setattr(billing_config, "BILLING_PRICE_PER_MINUTE_MINOR", 200)
    assert service.charge_for_seconds(0) == 0
    assert service.charge_for_seconds(60) == 200
    assert service.charge_for_seconds(61) == 204  # 203.33 -> 204
    assert service.charge_for_seconds(1) == 4


def _run(seconds, mode="webrtc"):
    return SimpleNamespace(
        id=11,
        mode=mode,
        usage_info={"call_duration_seconds": seconds},
        workflow=SimpleNamespace(organization_id=5),
    )


@pytest.mark.asyncio
async def test_completed_run_is_debited_when_billing_enabled(monkeypatch):
    monkeypatch.setattr(billing_config, "BILLING_ENABLED", True)
    monkeypatch.setattr(billing_config, "BILLING_PRICE_PER_MINUTE_MINOR", 120)
    debit = AsyncMock(
        return_value=SimpleNamespace(amount_minor=-180, balance_after_minor=0)
    )
    with (
        patch.object(service, "get_or_create_wallet", AsyncMock()),
        patch.object(service.db_client, "apply_call_debit", debit),
    ):
        await service.charge_completed_run(_run(90))

    kwargs = debit.await_args.kwargs
    assert kwargs["workflow_run_id"] == 11
    assert kwargs["organization_id"] == 5
    assert kwargs["plan_period_start"] is None  # no plan in force: nothing is included
    amount, billable_seconds, _description, meta = kwargs["decide"](0)
    assert amount == 180
    assert billable_seconds == 90
    assert meta["price_per_minute_minor"] == 120


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enabled,run",
    [(False, _run(90)), (True, _run(90, mode="textchat")), (True, _run(0))],
)
async def test_runs_that_are_not_charged(monkeypatch, enabled, run):
    monkeypatch.setattr(billing_config, "BILLING_ENABLED", enabled)
    apply = AsyncMock()
    with patch.object(service.db_client, "apply_ledger_entry", apply):
        await service.charge_completed_run(run)
    apply.assert_not_awaited()


@pytest.mark.asyncio
async def test_authorize_call_blocks_low_balance_only_when_enabled(monkeypatch):
    monkeypatch.setattr(billing_config, "BILLING_MIN_BALANCE_MINOR", 200)
    low = AsyncMock(return_value=SimpleNamespace(balance_minor=150))

    monkeypatch.setattr(billing_config, "BILLING_ENABLED", False)
    with patch.object(service, "get_or_create_wallet", low):
        assert (await billing.authorize_call(1)).allowed

    monkeypatch.setattr(billing_config, "BILLING_ENABLED", True)
    with patch.object(service, "get_or_create_wallet", low):
        result = await billing.authorize_call(1)
    assert not result.allowed
    assert "Billing" in result.message


@pytest.mark.asyncio
async def test_quota_check_reports_insufficient_credits(monkeypatch):
    from api.services import quota_service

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
    monkeypatch.setattr(
        quota_service.db_client,
        "get_organization_status",
        AsyncMock(return_value="approved"),
    )
    monkeypatch.setattr(
        quota_service,
        "authorize_call",
        AsyncMock(return_value=billing.CallAuthorization(False, "low")),
    )

    result = await authorize_workflow_run_start(workflow_id=3, organization_id=1)

    assert not result.has_quota
    assert result.error_code == "insufficient_credits"


# --------------------------------------------------------------------------
# Razorpay
# --------------------------------------------------------------------------


def test_checkout_signature_verification(monkeypatch):
    monkeypatch.setattr(billing_config, "RAZORPAY_KEY_SECRET", "secret")
    good = _sign("secret", b"order_1|pay_1")
    assert razorpay.verify_checkout_signature("order_1", "pay_1", good)
    assert not razorpay.verify_checkout_signature("order_1", "pay_2", good)
    assert not razorpay.verify_checkout_signature("order_1", "pay_1", "")


@pytest.mark.asyncio
async def test_topup_amount_limits(monkeypatch):
    monkeypatch.setattr(billing_config, "RAZORPAY_KEY_ID", "rzp_test")
    monkeypatch.setattr(billing_config, "RAZORPAY_KEY_SECRET", "secret")
    monkeypatch.setattr(billing_config, "BILLING_MIN_TOPUP_MINOR", 10000)
    with pytest.raises(billing.BillingError, match="Minimum"):
        await billing.create_topup_order(organization_id=1, amount_minor=500, user_id=1)


@pytest.mark.asyncio
async def test_topup_requires_razorpay_configuration(monkeypatch):
    monkeypatch.setattr(billing_config, "RAZORPAY_KEY_ID", "")
    with pytest.raises(billing.BillingError) as exc:
        await billing.create_topup_order(
            organization_id=1, amount_minor=50000, user_id=1
        )
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_confirm_checkout_credits_stored_order_amount(monkeypatch):
    monkeypatch.setattr(billing_config, "RAZORPAY_KEY_SECRET", "secret")
    order = SimpleNamespace(
        organization_id=7, razorpay_order_id="order_9", amount_minor=25000
    )
    credit = AsyncMock(return_value=(SimpleNamespace(), None))
    with (
        patch.object(
            service.db_client, "get_billing_order", AsyncMock(return_value=order)
        ),
        patch.object(service.db_client, "credit_topup", credit),
    ):
        await billing.confirm_checkout_payment(
            organization_id=7,
            order_id="order_9",
            payment_id="pay_9",
            signature=_sign("secret", b"order_9|pay_9"),
        )
        with pytest.raises(billing.BillingError, match="not found"):
            await billing.confirm_checkout_payment(
                organization_id=8,
                order_id="order_9",
                payment_id="pay_9",
                signature=_sign("secret", b"order_9|pay_9"),
            )

    credit.assert_awaited_once()  # the other organization's attempt credited nothing
    kwargs = credit.await_args.kwargs
    assert kwargs["organization_id"] == 7
    assert (
        kwargs["amount_minor"] == 25000
    )  # the stored order's amount, nothing the client sent
    assert kwargs["razorpay_payment_id"] == "pay_9"
    assert kwargs["razorpay_order_id"] == "order_9"
    assert kwargs["bonus_minor"] == service.topup_bonus_minor(25000)


@pytest.mark.asyncio
async def test_webhook_rejects_bad_signature_and_amount_mismatch(monkeypatch):
    monkeypatch.setattr(billing_config, "RAZORPAY_WEBHOOK_SECRET", "whsec")
    body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {"id": "pay_1", "order_id": "order_1", "amount": 100}
                }
            },
        }
    ).encode()

    with pytest.raises(billing.BillingError):
        await billing.handle_razorpay_webhook(body, "bad")

    order = SimpleNamespace(
        organization_id=1, razorpay_order_id="order_1", amount_minor=999
    )
    credit = AsyncMock()
    with (
        patch.object(
            service.db_client, "get_billing_order", AsyncMock(return_value=order)
        ),
        patch.object(service.db_client, "credit_topup", credit),
    ):
        await billing.handle_razorpay_webhook(body, _sign("whsec", body))
    credit.assert_not_awaited()


async def _completed_call(db_session, async_session, *, billing_was_on: bool):
    """A call that finished an hour ago and was never charged."""
    slug = uuid.uuid4().hex
    user, _ = await db_session.get_or_create_user_by_provider_id(f"sweep-{slug}")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"sweep-org-{slug}", user.id
    )
    workflow = await db_session.create_workflow(
        name=slug,
        workflow_definition={"nodes": [], "edges": []},
        user_id=user.id,
        organization_id=org.id,
    )
    run = await db_session.create_workflow_run(
        name=slug,
        workflow_id=workflow.id,
        mode="twilio",
        user_id=user.id,
        organization_id=org.id,
    )
    await db_session.update_workflow_run(
        run.id,
        is_completed=True,
        state="completed",
        usage_info={"call_duration_seconds": 90},
        extra={service.BILLING_ENABLED_KEY: billing_was_on},
    )
    await async_session.execute(
        update(WorkflowRunModel)
        .where(WorkflowRunModel.id == run.id)
        .values(created_at=datetime.now(UTC) - timedelta(hours=1))
    )
    return org.id, run.id


async def test_sweep_charges_a_completed_call_once(
    db_session, async_session, monkeypatch
):
    monkeypatch.setattr(billing_config, "BILLING_ENABLED", True)
    monkeypatch.setattr(billing_config, "BILLING_PRICE_PER_MINUTE_MINOR", 120)
    monkeypatch.setattr(billing_config, "BILLING_SIGNUP_CREDIT_MINOR", 0)
    org_id, _ = await _completed_call(db_session, async_session, billing_was_on=True)

    await sweep_unbilled_workflow_runs(None)
    await sweep_unbilled_workflow_runs(None)

    wallet = await db_session.ensure_wallet(org_id, signup_credit_minor=0)
    assert wallet.balance_minor == -180


async def test_sweep_ignores_calls_made_before_billing_was_enabled(
    db_session, async_session, monkeypatch
):
    monkeypatch.setattr(billing_config, "BILLING_ENABLED", True)
    monkeypatch.setattr(billing_config, "BILLING_SIGNUP_CREDIT_MINOR", 0)
    org_id, run_id = await _completed_call(
        db_session, async_session, billing_was_on=False
    )

    await sweep_unbilled_workflow_runs(None)

    now = datetime.now(UTC)
    assert run_id not in await db_session.get_unbilled_completed_run_ids(
        created_after=now - timedelta(hours=24), created_before=now
    )
    wallet = await db_session.ensure_wallet(org_id, signup_credit_minor=0)
    assert wallet.balance_minor == 0
