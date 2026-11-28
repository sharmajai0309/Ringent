"""Prepaid wallet billing.

Organizations top up a wallet through Razorpay. Each completed call is charged
per second at ``BILLING_PRICE_PER_MINUTE_MINOR`` (own provider keys) or
``BILLING_MANAGED_PRICE_PER_MINUTE_MINOR`` (Ringent-managed models), by the
tier recorded on the run when it started; new calls are refused while
the balance is below ``BILLING_MIN_BALANCE_MINOR``. With ``BILLING_ENABLED``
off (the default for self-hosted and development installs) calls are never
blocked or charged, but top-ups still work if Razorpay is configured.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from typing import Any, Optional

from loguru import logger

from api.db import db_client
from api.enums import WorkflowRunMode
from api.services.billing import config, razorpay
from api.services.platform import plans


class BillingError(Exception):
    """A user-facing billing failure."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class CallAuthorization:
    allowed: bool
    message: str = ""


INSUFFICIENT_BALANCE_MESSAGE = (
    "Your wallet balance is too low to start a call. Please add credits from "
    "the Billing page."
)


BILLING_TIER_KEY = "billing_tier"
# Set on runs that started with billing on, so the unbilled-run sweep never
# charges calls made before an operator enabled billing.
BILLING_ENABLED_KEY = "billing_enabled"
BILLING_TIER_BYOK = "byok"
BILLING_TIER_MANAGED = "managed"


def price_per_minute_for_tier(tier: str | None) -> int:
    if tier == BILLING_TIER_MANAGED:
        return config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR
    return config.BILLING_PRICE_PER_MINUTE_MINOR


def charge_for_seconds(
    seconds: float, price_per_minute_minor: int | None = None
) -> int:
    """Platform charge in minor units for a call of ``seconds`` duration."""
    if seconds <= 0:
        return 0
    if price_per_minute_minor is None:
        price_per_minute_minor = config.BILLING_PRICE_PER_MINUTE_MINOR
    # Whole milliseconds and integer division: 33.3 s at Rs 6 is exactly 333 paise, never 334 from float noise.
    return -(-round(seconds * 1000) * price_per_minute_minor // 60_000)


async def record_billing_tier(workflow_run_id: int, *, is_managed: bool) -> None:
    """Remember at call start which rate the run is billed at, so switching
    the organization's model mode mid-call doesn't change the charge."""
    tier = BILLING_TIER_MANAGED if is_managed else BILLING_TIER_BYOK
    await db_client.update_workflow_run(
        workflow_run_id,
        extra={BILLING_TIER_KEY: tier, BILLING_ENABLED_KEY: config.BILLING_ENABLED},
    )


async def get_or_create_wallet(organization_id: int):
    return await db_client.ensure_wallet(
        organization_id, signup_credit_minor=config.BILLING_SIGNUP_CREDIT_MINOR
    )


def _reserve_minor() -> int:
    """What one running call holds back, at the higher (managed) rate so it is never too little."""
    return (
        config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR
        * config.BILLING_CALL_RESERVE_MINUTES
    )


async def available_balance(
    organization_id: int, exclude_run_id: int | None = None
) -> int:
    """The balance minus what the organization's other running calls hold back."""
    wallet = await get_or_create_wallet(organization_id)
    running = await db_client.running_calls(organization_id, exclude_run_id)
    return int(wallet.balance_minor) - running * _reserve_minor()


async def authorize_call(
    organization_id: int, exclude_run_id: int | None = None
) -> CallAuthorization:
    if not config.BILLING_ENABLED:
        return CallAuthorization(allowed=True)
    if (
        await available_balance(organization_id, exclude_run_id)
        < config.BILLING_MIN_BALANCE_MINOR
    ):
        return CallAuthorization(allowed=False, message=INSUFFICIENT_BALANCE_MESSAGE)
    return CallAuthorization(allowed=True)


async def call_budget_seconds(
    organization_id: int,
    workflow_run_id: int,
    tier: str | None,
    configured_seconds: int,
) -> int:
    """How long this call may last: its configured maximum, shortened to what the wallet can pay for after the
    other running calls' reservations. Minutes still included in the plan are added on top (they cost the
    wallet nothing). Billing off: the configured maximum, unchanged."""
    if not config.BILLING_ENABLED:
        return configured_seconds
    price = price_per_minute_for_tier(tier)
    if price <= 0:
        return configured_seconds
    available = await available_balance(organization_id, workflow_run_id)
    included = 0.0
    allowance = await plans.included_allowance(organization_id)
    if allowance:
        included = max(
            0.0,
            allowance[0] / 1000
            - await db_client.plan_seconds_used(organization_id, allowance[1]),
        )
    affordable = max(0, available) * 60 // price + int(included)
    return int(max(0, min(configured_seconds, affordable)))


def _call_duration_seconds(workflow_run) -> Optional[float]:
    usage_info: dict[str, Any] = getattr(workflow_run, "usage_info", None) or {}
    try:
        duration = float(usage_info.get("call_duration_seconds"))
    except (TypeError, ValueError):
        return None
    return duration if duration > 0 else None


def balance_notice_kind(
    before_minor: int, after_minor: int, price_per_minute_minor: int
) -> str | None:
    """ "empty" when a debit made new calls refused, "low" when it took the balance
    under the warning level. Only the debit that crosses a line says anything,
    so the owner is not mailed again after every call; a top-up re-arms it."""
    if before_minor >= config.BILLING_MIN_BALANCE_MINOR > after_minor:
        return "empty"
    low = config.BILLING_LOW_BALANCE_MINUTES * price_per_minute_minor
    if low > 0 and before_minor >= low > after_minor:
        return "low"
    return None


def _money(minor: int) -> str:
    if config.BILLING_CURRENCY == "INR":
        return f"₹{max(minor, 0) / 100:,.2f}"
    return f"{max(minor, 0) / 100:,.2f} {config.BILLING_CURRENCY}"


async def _notify_balance(
    organization_id: int, kind: str, balance_minor: int, price_per_minute_minor: int
) -> None:
    """Email the owners and admins. Never raises: a mail problem must not undo a charge."""
    from api import constants
    from api.services.email import low_balance_email, send_email

    minutes = balance_minor // price_per_minute_minor if price_per_minute_minor else 0
    link = constants.UI_APP_URL.rstrip("/") + "/billing"
    try:
        for to in await db_client.get_organization_owner_emails(organization_id):
            await send_email(
                low_balance_email(to, kind, _money(balance_minor), minutes, link)
            )
    except Exception as exc:
        logger.warning(
            f"Couldn't send the {kind}-balance mail for org {organization_id}: {exc}"
        )


def call_decision(seconds: float, tier: str | None, allowance):
    """How a finished call is charged: the plan's included minutes first, the wallet for the rest.
    Returns ``(decide, price_per_minute)``; ``decide(used_ms)`` is run under the wallet lock."""
    price_per_minute = price_per_minute_for_tier(tier)
    duration_ms = round(seconds * 1000)

    def decide(used_ms: int):
        left_ms = max(0, allowance[0] - used_ms) if allowance else 0
        covered_ms = min(duration_ms, left_ms)
        owed = charge_for_seconds((duration_ms - covered_ms) / 1000, price_per_minute)
        if owed <= 0 and covered_ms <= 0:
            return None
        return (
            owed,
            math.ceil(seconds),
            (
                "Call usage (included in your plan)"
                if owed <= 0
                else "Call usage (managed models)"
                if tier == BILLING_TIER_MANAGED
                else "Call usage"
            ),
            {
                "price_per_minute_minor": price_per_minute,
                BILLING_TIER_KEY: tier or BILLING_TIER_BYOK,
                **(
                    {
                        "covered_by_plan_ms": covered_ms,
                        "covered_by_plan_seconds": covered_ms / 1000,
                    }
                    if covered_ms
                    else {}
                ),
            },
        )

    return decide, price_per_minute


async def charge_completed_run(workflow_run) -> None:
    """Debit the wallet for a completed run. Safe to call more than once."""
    if not config.BILLING_ENABLED:
        return
    if getattr(workflow_run, "mode", None) == WorkflowRunMode.TEXTCHAT.value:
        return
    workflow = getattr(workflow_run, "workflow", None)
    organization_id = getattr(workflow, "organization_id", None)
    if organization_id is None:
        logger.warning(f"Cannot bill workflow run {workflow_run.id}: no organization")
        return
    seconds = _call_duration_seconds(workflow_run)
    if seconds is None:
        return
    tier = (getattr(workflow_run, "extra", None) or {}).get(BILLING_TIER_KEY)
    # Minutes included in the organization's plan are not taken from the wallet; only the rest is. The
    # allowance is settled in the same transaction as the debit, under the wallet lock, so calls ending
    # together cannot both use the same included minutes.
    allowance = await plans.included_allowance(organization_id)
    decide, price_per_minute = call_decision(seconds, tier, allowance)

    await get_or_create_wallet(organization_id)
    entry = await db_client.apply_call_debit(
        organization_id=organization_id,
        workflow_run_id=workflow_run.id,
        plan_period_start=allowance[1] if allowance else None,
        decide=decide,
    )
    amount = -int(entry.amount_minor) if entry is not None else 0
    if entry is not None and amount > 0:
        logger.info(
            f"Charged {amount} {config.BILLING_CURRENCY} minor units for run "
            f"{workflow_run.id} ({seconds:.0f}s), balance {entry.balance_after_minor}"
        )
        kind = balance_notice_kind(
            entry.balance_after_minor + amount,
            entry.balance_after_minor,
            price_per_minute,
        )
        if kind:
            await _notify_balance(
                organization_id, kind, entry.balance_after_minor, price_per_minute
            )


async def create_topup_order(
    *, organization_id: int, amount_minor: int, user_id: Optional[int]
) -> dict:
    if not config.razorpay_configured():
        raise BillingError("Online payments are not set up yet.", status_code=503)
    if amount_minor < config.BILLING_MIN_TOPUP_MINOR:
        raise BillingError(
            f"Minimum top-up is {config.BILLING_MIN_TOPUP_MINOR / 100:.0f} "
            f"{config.BILLING_CURRENCY}."
        )
    if amount_minor > config.BILLING_MAX_TOPUP_MINOR:
        raise BillingError("This amount is above the maximum allowed top-up.")

    await get_or_create_wallet(organization_id)
    try:
        order = await razorpay.create_order(
            amount_minor=amount_minor,
            currency=config.BILLING_CURRENCY,
            receipt=f"org{organization_id}-{int(time.time())}",
            notes={"organization_id": str(organization_id)},
        )
    except razorpay.RazorpayError as e:
        logger.error(f"Razorpay order creation failed for org {organization_id}: {e}")
        raise BillingError("Could not start the payment. Please try again.", 502)

    await db_client.create_billing_order(
        organization_id=organization_id,
        razorpay_order_id=order["id"],
        amount_minor=amount_minor,
        currency=config.BILLING_CURRENCY,
        created_by_user_id=user_id,
    )
    return {
        "order_id": order["id"],
        "amount_minor": amount_minor,
        "currency": config.BILLING_CURRENCY,
        "key_id": config.RAZORPAY_KEY_ID,
    }


def topup_bonus_minor(amount_minor: int) -> int:
    """Bonus credit for a payment of ``amount_minor``: the highest tier it reaches, on the whole amount."""
    percent = 0
    for threshold, tier_percent in config.BILLING_TOPUP_BONUS_TIERS:
        if amount_minor >= threshold:
            percent = tier_percent
    return amount_minor * percent // 100


async def _credit_paid_order(order, payment_id: str, source: str) -> bool:
    """Purchase, bonus and the order's ``paid`` mark in one transaction (see ``credit_topup``). The bonus
    is worked out here, from our stored order amount, never from anything the client or Razorpay sent."""
    purchase, _ = await db_client.credit_topup(
        organization_id=order.organization_id,
        razorpay_order_id=order.razorpay_order_id,
        razorpay_payment_id=payment_id,
        amount_minor=int(order.amount_minor),
        bonus_minor=topup_bonus_minor(int(order.amount_minor)),
        source=source,
    )
    return purchase is not None


async def confirm_checkout_payment(
    *, organization_id: int, order_id: str, payment_id: str, signature: str
) -> None:
    """Credit the wallet after Razorpay Checkout reports success."""
    if not razorpay.verify_checkout_signature(order_id, payment_id, signature):
        raise BillingError("Payment verification failed.")
    order = await db_client.get_billing_order(order_id)
    if order is None or order.organization_id != organization_id:
        raise BillingError("Order not found.", status_code=404)
    # The credited amount always comes from our stored order, never the client.
    await _credit_paid_order(order, payment_id, source="checkout")


async def handle_razorpay_webhook(raw_body: bytes, signature: str) -> None:
    if not razorpay.verify_webhook_signature(raw_body, signature):
        raise BillingError("Invalid webhook signature.", status_code=401)
    await process_razorpay_event(json.loads(raw_body or b"{}"))


async def process_razorpay_event(event: dict) -> None:
    """Act on one verified Razorpay event. Split from ``handle_razorpay_webhook`` (which checks
    the signature) so billing test mode can deliver the same event twice and show that it is
    credited once."""
    kind = event.get("event")
    payload = event.get("payload", {}) or {}
    if kind == "refund.processed":
        await _handle_refund((payload.get("refund", {}) or {}).get("entity", {}) or {})
        return
    if kind not in ("payment.captured", "order.paid", "payment.failed"):
        return
    payment = (payload.get("payment", {}) or {}).get("entity", {}) or {}
    if kind == "payment.failed":
        if payment.get("order_id"):
            await db_client.mark_order_failed(payment["order_id"])
        return
    order_id = payment.get("order_id")
    payment_id = payment.get("id")
    if not order_id or not payment_id:
        return
    order = await db_client.get_billing_order(order_id)
    if order is None:
        logger.warning(f"Razorpay webhook for unknown order {order_id}")
        return
    if int(payment.get("amount", 0)) != int(order.amount_minor):
        logger.error(
            f"Razorpay amount mismatch for order {order_id}: "
            f"paid {payment.get('amount')} vs order {order.amount_minor}"
        )
        return
    await _credit_paid_order(order, payment_id, source="webhook")


async def _handle_refund(refund: dict) -> None:
    """A processed refund. A full refund takes back the purchase and its bonus; a partial one changes
    nothing and is logged for a person to decide."""
    payment_id, refund_id = refund.get("payment_id"), refund.get("id")
    if not payment_id or not refund_id:
        return
    result = await db_client.reverse_topup(
        razorpay_payment_id=payment_id,
        refund_id=refund_id,
        refunded_minor=int(refund.get("amount", 0)),
    )
    if result == "partial":
        logger.warning(
            f"Partial refund {refund_id} on payment {payment_id}: the wallet was not changed"
        )
    elif result == "unknown":
        logger.warning(f"Refund {refund_id} for unknown payment {payment_id}")


async def reconcile(organization_id: int | None = None) -> list[dict]:
    """Compare Razorpay orders with the ledger and each wallet with its ledger. An empty list means
    everything agrees; otherwise each finding names the order or organization and what differs."""
    orders, wallets = await db_client.reconciliation_rows(organization_id)
    findings: list[dict] = []
    for o in orders:
        base = {
            "order_id": o["razorpay_order_id"],
            "organization_id": o["organization_id"],
        }
        paid_once = o["purchase_n"] >= 1
        if o["purchase_n"] > 1:
            findings.append(
                {**base, "issue": "duplicate_purchase", "count": o["purchase_n"]}
            )
        if o["bonus_n"] > 1:
            findings.append({**base, "issue": "duplicate_bonus", "count": o["bonus_n"]})
        if o["status"] == "paid" and not paid_once:
            findings.append({**base, "issue": "paid_order_without_purchase"})
        if paid_once and o["purchase_minor"] != o["amount_minor"] * o["purchase_n"]:
            findings.append(
                {
                    **base,
                    "issue": "purchase_amount_mismatch",
                    "ledger": o["purchase_minor"],
                    "order": o["amount_minor"],
                }
            )
        if o["status"] == "refunded":
            if o["refund_n"] == 0:
                findings.append({**base, "issue": "refunded_without_reversal"})
        elif paid_once and o["bonus_minor"] != topup_bonus_minor(
            int(o["amount_minor"])
        ):
            findings.append(
                {
                    **base,
                    "issue": "bonus_mismatch",
                    "ledger": o["bonus_minor"],
                    "expected_now": topup_bonus_minor(int(o["amount_minor"])),
                }
            )
    for w in wallets:
        if int(w["balance_minor"]) != int(w["ledger_minor"]):
            findings.append(
                {
                    "organization_id": w["organization_id"],
                    "issue": "wallet_mismatch",
                    "wallet": int(w["balance_minor"]),
                    "ledger": int(w["ledger_minor"]),
                }
            )
    return findings
