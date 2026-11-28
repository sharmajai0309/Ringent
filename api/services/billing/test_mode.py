"""Billing test mode: lets a platform admin try the money paths without a real payment.

Only available when ``BILLING_TEST_MODE_ENABLED=true`` and ``ENVIRONMENT`` is not production
(``enabled()``; the routes refuse otherwise). Nothing here has its own accounting: payments go through
``process_razorpay_event`` and ``credit_topup`` like a real webhook, and call usage through the same
decision as a real call (``call_decision``), so what a test shows is what production would do. The
only difference is the marking: test orders are ``test_order_*``, payments ``test_pay_*``, ledger rows
carry ``origin="test"`` or ``meta.test``, and the ledger view flags them.
"""

import uuid

from api import constants
from api.db import db_client
from api.enums import Environment
from api.services.billing import config
from api.services.billing.service import (
    BILLING_TIER_MANAGED,
    BillingError,
    call_decision,
    get_or_create_wallet,
    process_razorpay_event,
    topup_bonus_minor,
)
from api.services.platform import plans

TEST_ORDER_PREFIX = "test_order_"
TEST_PAYMENT_PREFIX = "test_pay_"


def enabled() -> bool:
    return (
        config.BILLING_TEST_MODE_ENABLED
        and constants.ENVIRONMENT != Environment.PRODUCTION.value
    )


def is_test_entry(entry) -> bool:
    meta = entry.meta or {}
    return bool(
        entry.origin == "test"
        or meta.get("test")
        or meta.get("source") == "test"
        or (entry.razorpay_order_id or "").startswith(TEST_ORDER_PREFIX)
    )


def status() -> dict:
    return {
        "enabled": enabled(),
        "environment": constants.ENVIRONMENT,
        "max_grant_minor": config.BILLING_TEST_MAX_GRANT_MINOR,
        "daily_cap_minor": config.BILLING_TEST_DAILY_CAP_MINOR,
        "min_topup_minor": config.BILLING_MIN_TOPUP_MINOR,
        "currency": config.BILLING_CURRENCY,
        "gateway_configured": config.razorpay_configured(),
    }


def bonus_preview(amount_minor: int) -> dict:
    bonus = topup_bonus_minor(amount_minor)
    return {
        "amount_minor": amount_minor,
        "bonus_minor": bonus,
        "credit_minor": amount_minor + bonus,
    }


async def grant(
    organization_id: int, amount_minor: int, note: str | None, user_id: int
) -> dict:
    if amount_minor <= 0:
        raise BillingError("The amount must be more than zero.")
    if amount_minor > config.BILLING_TEST_MAX_GRANT_MINOR:
        raise BillingError("This is above the largest test credit allowed at once.")
    today = await db_client.test_granted_today(organization_id)
    if today + amount_minor > config.BILLING_TEST_DAILY_CAP_MINOR:
        raise BillingError("This organization reached today's test credit limit.", 429)
    await get_or_create_wallet(organization_id)
    entry = await db_client.test_grant(organization_id, amount_minor, note, user_id)
    return {"entry_id": entry.id, "balance_minor": int(entry.balance_after_minor)}


async def simulate_payment(
    organization_id: int, amount_minor: int, outcome: str, deliveries: int, user_id: int
) -> dict:
    """A test order, then ``deliveries`` identical webhooks for it. ``outcome``: ``success``, ``failed``
    or ``amount_mismatch`` (the payment is for another amount than the order, which must credit nothing)."""
    if amount_minor < config.BILLING_MIN_TOPUP_MINOR:
        raise BillingError(
            f"Minimum top-up is {config.BILLING_MIN_TOPUP_MINOR / 100:.0f} {config.BILLING_CURRENCY}."
        )
    if amount_minor > config.BILLING_TEST_MAX_GRANT_MINOR:
        raise BillingError("This is above the largest test payment allowed.")
    await get_or_create_wallet(organization_id)
    order_id = f"{TEST_ORDER_PREFIX}{uuid.uuid4().hex[:16]}"
    payment_id = f"{TEST_PAYMENT_PREFIX}{uuid.uuid4().hex[:16]}"
    await db_client.create_billing_order(
        organization_id=organization_id,
        razorpay_order_id=order_id,
        amount_minor=amount_minor,
        currency=config.BILLING_CURRENCY,
        created_by_user_id=user_id,
    )
    paid = amount_minor + 100 if outcome == "amount_mismatch" else amount_minor
    kind = "payment.failed" if outcome == "failed" else "payment.captured"
    event = {
        "event": kind,
        "payload": {
            "payment": {
                "entity": {"id": payment_id, "order_id": order_id, "amount": paid}
            }
        },
    }
    for _ in range(max(1, deliveries)):
        await process_razorpay_event(event)
    order = await db_client.get_billing_order(order_id)
    wallet = await db_client.get_wallet(organization_id)
    return {
        "order_id": order_id,
        "payment_id": payment_id,
        "order_status": order.status,
        "deliveries": max(1, deliveries),
        "balance_minor": int(wallet.balance_minor),
        **bonus_preview(amount_minor),
    }


async def simulate_refund(organization_id: int, payment_id: str) -> dict:
    """Refund a test payment in full (``refund.processed``); real payments cannot be refunded here."""
    if not payment_id.startswith(TEST_PAYMENT_PREFIX):
        raise BillingError("Only test payments can be refunded here.", 403)
    entry = await db_client.get_purchase_by_payment(payment_id)
    if entry is None or entry.organization_id != organization_id:
        raise BillingError("Test payment not found.", 404)
    await process_razorpay_event(
        {
            "event": "refund.processed",
            "payload": {
                "refund": {
                    "entity": {
                        "id": f"test_rfnd_{uuid.uuid4().hex[:12]}",
                        "payment_id": payment_id,
                        "amount": int(entry.amount_minor),
                    }
                }
            },
        }
    )
    wallet = await db_client.get_wallet(organization_id)
    return {"balance_minor": int(wallet.balance_minor)}


async def simulate_call(organization_id: int, seconds: int, managed: bool) -> dict:
    """A finished call of ``seconds``: included plan minutes first, then the wallet, as for a real call."""
    if not 1 <= seconds <= 3 * 3600:
        raise BillingError("A test call is between 1 second and 3 hours.")
    await get_or_create_wallet(organization_id)
    allowance = await plans.included_allowance(organization_id)
    tier = BILLING_TIER_MANAGED if managed else None
    decide, price = call_decision(seconds, tier, allowance)
    entry = await db_client.test_call_debit(
        organization_id,
        plan_period_start=allowance[1] if allowance else None,
        decide=decide,
    )
    wallet = await db_client.get_wallet(organization_id)
    return {
        "price_per_minute_minor": price,
        "charged_minor": -int(entry.amount_minor) if entry else 0,
        "covered_by_plan_seconds": (
            (entry.meta or {}).get("covered_by_plan_seconds", 0) if entry else 0
        ),
        "balance_minor": int(wallet.balance_minor),
    }


async def change_plan(organization_id: int, plan_code: str, user_id: int) -> dict:
    sub = await plans.change_plan(organization_id, plan_code, user_id, as_platform=True)
    return {"plan_id": sub.plan_id, "status": sub.status}
