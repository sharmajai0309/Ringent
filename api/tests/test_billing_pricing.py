"""Prices, top-up bonus, payments and included minutes.

The margin tests are the guard: they fail if a price, a bonus tier or a plan is changed so that a minute earns less
than a 30% CONTRIBUTION margin. Contribution margin = what is left of a minute's price after GST, the payment fee
and the variable cost of the minute (measured models 2.30 + phone line 0.45 rupees). It is NOT a fully loaded gross
margin: paid TTS, the real Plivo bill, number rental, infrastructure and support are not in it, because those costs
are not confirmed yet. Nothing here should be quoted as a gross margin until they are."""

import asyncio
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from fractions import Fraction
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from api.db import db_client
from api.services.billing import config, service
from api.services.platform import plans
from api.services.platform.default_plans import PLANS

# All money below is in paise and exact (Fraction), so no float rounding can move a margin across the floor.
COST_PER_MINUTE = Fraction(
    275
)  # models 230 (measured, OPTIMIZATION_NOTES.md) + phone line 45 (Plivo India 0.38, rounded up)
GST, PAYMENT_FEE, FLOOR = Fraction(18, 100), Fraction(25, 1000), Fraction(30, 100)


def margin(price_per_minute_paise, cost=COST_PER_MINUTE) -> Fraction:
    """Contribution margin of a minute sold at ``price_per_minute_paise`` (GST included).

    The payment fee is charged on what the customer pays, GST included, so it is taken off the full price; GST
    itself is not revenue."""
    price = Fraction(price_per_minute_paise)
    revenue = price / (1 + GST)
    return (revenue - price * PAYMENT_FEE - cost) / revenue


def effective_minute_price(threshold: int, percent: int) -> Fraction:
    """What a managed minute earns when a pack of ``threshold`` paise gives ``percent`` bonus (bonus floored)."""
    managed = config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR
    return Fraction(managed * threshold, threshold + threshold * percent // 100)


def test_every_top_up_tier_and_every_plan_keeps_the_margin_floor():
    managed = config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR
    assert managed == 600
    for threshold, percent in config.BILLING_TOPUP_BONUS_TIERS:
        assert margin(effective_minute_price(threshold, percent)) >= FLOOR, (
            threshold,
            percent,
        )
    biggest = Fraction(
        managed * 100, 100 + max(p for _, p in config.BILLING_TOPUP_BONUS_TIERS)
    )
    for plan in PLANS:
        per_minute = Fraction(plan["price_minor"], plan["limits"]["included_minutes"])
        assert margin(per_minute) >= FLOOR, plan["code"]
        # The wallet has the cheapest minutes: a plan never undercuts the biggest top-up pack.
        assert per_minute >= biggest - 1, plan["code"]
    # Own-keys calls cost us the phone line only.
    assert margin(config.BILLING_PRICE_PER_MINUTE_MINOR, cost=Fraction(45)) >= FLOOR


def test_the_old_price_would_have_failed_the_guard():
    assert (
        margin(400) < FLOOR
    )  # about 16%: why the managed price moved from 4 to 6 rupees


def test_the_margin_numbers_the_owner_is_told():
    """The contribution margins quoted in the pricing report; if a price moves, this shows by how much."""

    def pct(x):
        return round(float(x) * 100, 1)

    assert pct(margin(600)) == 43.0  # managed, pay as you go
    assert (
        pct(margin(effective_minute_price(1_000_000, 20))) == 32.1
    )  # the largest pack: the tightest tier
    assert [
        pct(margin(Fraction(p["price_minor"], p["limits"]["included_minutes"])))
        for p in PLANS
    ] == [
        40.2,
        32.1,
        32.1,
    ]
    assert pct(margin(200, cost=Fraction(45))) == 70.5  # own keys


def test_the_bonus_is_the_highest_tier_reached_on_the_whole_payment():
    bonus = service.topup_bonus_minor
    assert bonus(10_000) == 0 and bonus(50_000) == 0
    assert bonus(100_000) == 5_000 and bonus(99_999) == 0
    assert (
        bonus(250_000) == 25_000
        and bonus(500_000) == 75_000
        and bonus(1_000_000) == 200_000
    )
    assert (
        bonus(1_500_000) == 300_000
    )  # above the last tier the last tier goes on applying


def test_the_five_approved_packs_and_their_bonus():
    """The pack list is the config list: 500 -> 0%, 1,000 -> 5%, 2,500 -> 10%, 5,000 -> 15%, 10,000 -> 20%."""
    assert config.BILLING_TOPUP_BONUS_TIERS == [
        (50_000, 0),
        (100_000, 5),
        (250_000, 10),
        (500_000, 15),
        (1_000_000, 20),
    ]
    got = {
        a // 100: service.topup_bonus_minor(a) // 100
        for a, _ in config.BILLING_TOPUP_BONUS_TIERS
    }
    assert got == {500: 0, 1000: 50, 2500: 250, 5000: 750, 10000: 2000}


def test_custom_amounts_today_get_the_tier_they_reach_on_the_whole_amount():
    """CURRENT behaviour, pending an owner decision (the original brief said custom amounts get no bonus)."""
    bonus = service.topup_bonus_minor
    assert bonus(99_999) == 0  # Rs 999.99: below the 5% tier
    assert bonus(100_000) == 5_000  # Rs 1,000: exactly on it
    assert bonus(249_999) == 12_499  # Rs 2,499.99: 5% (floored from 12,499.95)
    assert bonus(250_000) == 25_000
    assert bonus(999_999) == 149_999  # Rs 9,999.99: 15%, floored from 149,999.85
    assert bonus(1_000_000) == 200_000
    assert (
        bonus(5_000_000) == 1_000_000
    )  # Rs 50,000: 20%, the last tier goes on applying


def test_the_bonus_is_whole_paise_and_never_rounds_up():
    for amount in (100_001, 100_019, 123_457, 777_777, 1_000_003):
        percent = max(p for a, p in config.BILLING_TOPUP_BONUS_TIERS if amount >= a)
        assert service.topup_bonus_minor(amount) == amount * percent // 100
        assert isinstance(service.topup_bonus_minor(amount), int)
        assert (
            service.topup_bonus_minor(amount) * 100 <= amount * percent
        )  # floored, in the house's favour


def test_a_bad_tier_list_in_the_environment_falls_back_to_the_default(monkeypatch):
    default = config._bonus_tiers()
    for bad in (
        "not json",
        "[[1000]]",
        "[[0, 5]]",
        "[[100000, 300]]",
        "[[100000, -1]]",
        '{"a": 1}',
    ):
        monkeypatch.setenv("BILLING_TOPUP_BONUS_TIERS", bad)
        assert config._bonus_tiers() == default, bad
    monkeypatch.setenv("BILLING_TOPUP_BONUS_TIERS", "[[200000, 8], [100000, 3]]")
    assert config._bonus_tiers() == [(100_000, 3), (200_000, 8)]  # sorted


# ---- on a real database ---------------------------------------------------------------------
async def _make_org():
    tag = uuid.uuid4().hex[:8]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"price_u_{tag}")
    organization, _ = await db_client.get_or_create_organization_by_provider_id(
        f"price_o_{tag}", user.id
    )
    return SimpleNamespace(id=organization.id, user=user, codes=[f"p{tag}"])


async def _drop_org_rows(org):
    from sqlalchemy import text

    async with db_client.async_session() as session:
        for table in (
            "usage_events",
            "subscription_events",
            "organization_subscriptions",
            "billing_ledger_entries",
            "billing_orders",
        ):
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id=:o"), {"o": org.id}
            )
        await session.execute(
            text("DELETE FROM billing_plans WHERE code = ANY(:c)"), {"c": org.codes}
        )
        await session.commit()


@pytest.fixture
async def org(setup_test_database):
    made = await _make_org()
    yield made
    await _drop_org_rows(made)


@pytest.fixture
async def other_org(setup_test_database):
    made = await _make_org()
    yield made
    await _drop_org_rows(made)


async def _balance(org_id):
    return int((await db_client.get_wallet(org_id)).balance_minor)


async def test_a_top_up_gives_its_bonus_once_even_if_confirmed_twice(org):
    await service.get_or_create_wallet(org.id)
    order = await db_client.create_billing_order(
        organization_id=org.id,
        razorpay_order_id=f"order_{uuid.uuid4().hex[:10]}",
        amount_minor=250_000,
        currency="INR",
        created_by_user_id=org.user.id,
    )
    paid = f"pay_{uuid.uuid4().hex[:10]}"
    assert await service._credit_paid_order(order, paid, "checkout")
    assert not await service._credit_paid_order(
        order, paid, "webhook"
    )  # the same payment again: nothing new
    assert await _balance(org.id) == 250_000 + 25_000
    # A retry under another payment id for the same order still gives no second bonus.
    await service._credit_paid_order(order, "pay_other", "webhook")
    entries = await db_client.list_ledger_entries(
        organization_id=org.id, page=1, limit=50
    )
    bonus_rows = [e for e in entries.entries if e.origin == "bonus"]
    assert len(bonus_rows) == 1 and bonus_rows[0].amount_minor == 25_000
    # A small top-up gets no bonus row at all.
    small = await db_client.create_billing_order(
        organization_id=org.id,
        razorpay_order_id=f"order_{uuid.uuid4().hex[:10]}",
        amount_minor=20_000,
        currency="INR",
        created_by_user_id=org.user.id,
    )
    await service._credit_paid_order(small, f"pay_{uuid.uuid4().hex[:10]}", "checkout")
    entries = await db_client.list_ledger_entries(
        organization_id=org.id, page=1, limit=50
    )
    assert len([e for e in entries.entries if e.origin == "bonus"]) == 1


async def _run(org, seconds):
    wf = await db_client.create_workflow(
        "w", {"nodes": [], "edges": []}, org.user.id, org.id
    )
    run = await db_client.create_workflow_run("r", wf.id, "twilio", org.user.id)
    return SimpleNamespace(
        id=run.id,
        workflow=SimpleNamespace(organization_id=org.id),
        mode="twilio",
        extra={service.BILLING_TIER_KEY: "managed"},
        usage_info={"call_duration_seconds": seconds},
        created_at=datetime.now(UTC),
    )


async def _metered(org, run, seconds):
    await db_client.add_usage_events(
        [
            {
                "organization_id": org.id,
                "event_key": f"run:{run.id}:call_seconds",
                "kind": "call_seconds",
                "quantity": seconds,
                "workflow_run_id": run.id,
                "occurred_at": datetime.now(UTC),
                "meta": {},
            }
        ]
    )


async def test_minutes_included_in_the_plan_are_not_taken_from_the_wallet(org):
    await db_client.save_plan(
        org.codes[0], name="Tiny", price_minor=None, limits={"included_minutes": 2}
    )
    await plans.change_plan(org.id, org.codes[0], None, as_platform=True)
    await service.get_or_create_wallet(org.id)
    await db_client.apply_ledger_entry(
        organization_id=org.id,
        entry_type="grant",
        origin="admin",
        amount_minor=100_000,
        description="test",
    )
    start = await _balance(org.id)

    with patch.object(config, "BILLING_ENABLED", True):
        first = await _run(org, 90)  # 1.5 min: fully inside the 2 included minutes
        await _metered(org, first, 90)
        await service.charge_completed_run(first)
        assert await _balance(org.id) == start

        second = await _run(
            org, 90
        )  # 0.5 min left included, 1 min from the wallet at Rs 6
        await _metered(org, second, 90)
        await service.charge_completed_run(second)
        assert await _balance(org.id) == start - 600
        await service.charge_completed_run(second)  # run twice: charged once
        assert await _balance(org.id) == start - 600

        third = await _run(
            org, 60
        )  # all included minutes are used: Rs 6 for the minute
        await _metered(org, third, 60)
        await service.charge_completed_run(third)
        assert await _balance(org.id) == start - 1200

    entries = (
        await db_client.list_ledger_entries(organization_id=org.id, page=1, limit=50)
    ).entries
    assert any("included in your plan" in (e.description or "") for e in entries)
    # Without a plan in force nothing is covered.
    await db_client.save_subscription(org.id, status="expired")
    assert await plans.included_allowance(org.id) is None


async def test_an_organization_without_a_plan_pays_the_wallet_for_every_second(org):
    await service.get_or_create_wallet(org.id)
    await db_client.apply_ledger_entry(
        organization_id=org.id,
        entry_type="grant",
        origin="admin",
        amount_minor=100_000,
        description="t",
    )
    start = await _balance(org.id)
    with patch.object(config, "BILLING_ENABLED", True):
        run = await _run(org, 60)
        await service.charge_completed_run(run)
    assert (
        await _balance(org.id) == start - config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR
    )


# ---- payments: atomic credit, retries, concurrency, failures, refunds, reconciliation -------------------------
async def _order(org, amount_minor):
    return await db_client.create_billing_order(
        organization_id=org.id,
        razorpay_order_id=f"order_{uuid.uuid4().hex[:10]}",
        amount_minor=amount_minor,
        currency="INR",
        created_by_user_id=org.user.id,
    )


def _pay_id():
    return f"pay_{uuid.uuid4().hex[:10]}"


def _captured(order, payment_id, amount=None):
    return json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": payment_id,
                        "order_id": order.razorpay_order_id,
                        "amount": int(order.amount_minor) if amount is None else amount,
                    }
                }
            },
        }
    ).encode()


def _failed(order):
    return json.dumps(
        {
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {"id": _pay_id(), "order_id": order.razorpay_order_id}
                }
            },
        }
    ).encode()


def _refund(payment_id, amount, refund_id="rfnd_1"):
    return json.dumps(
        {
            "event": "refund.processed",
            "payload": {
                "refund": {
                    "entity": {
                        "id": refund_id,
                        "payment_id": payment_id,
                        "amount": amount,
                    }
                }
            },
        }
    ).encode()


WEBHOOK_SECRET = "whsec_pricing_tests"


@pytest.fixture(autouse=True)
def _webhook_secret(monkeypatch):
    monkeypatch.setattr(config, "RAZORPAY_WEBHOOK_SECRET", WEBHOOK_SECRET)


async def _hook(raw, signature=None):
    """Deliver a webhook the way Razorpay does: signed with the shared secret (verified for real, not mocked)."""
    signature = (
        signature or hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    )
    await service.handle_razorpay_webhook(raw, signature)


async def _entries(org):
    return (
        await db_client.list_ledger_entries(organization_id=org.id, page=1, limit=200)
    ).entries


async def test_purchase_and_bonus_are_all_or_nothing(org):
    await service.get_or_create_wallet(org.id)
    order = await _order(org, 250_000)
    pay = _pay_id()
    original, calls = type(db_client)._append_entry, []

    def crash_before_the_bonus(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("process died between the purchase and the bonus")
        return original(*args, **kwargs)

    with (
        patch.object(
            type(db_client), "_append_entry", staticmethod(crash_before_the_bonus)
        ),
        pytest.raises(RuntimeError),
    ):
        await service._credit_paid_order(order, pay, "checkout")
    assert await _balance(org.id) == 0 and await _entries(org) == []
    assert (
        await db_client.get_billing_order(order.razorpay_order_id)
    ).status == "created"
    assert await service._credit_paid_order(
        order, pay, "webhook"
    )  # the retry completes both
    assert await _balance(org.id) == 275_000
    assert (await db_client.get_billing_order(order.razorpay_order_id)).status == "paid"


async def test_concurrent_confirmations_of_one_payment_credit_it_once(org):
    await service.get_or_create_wallet(org.id)
    order = await _order(org, 1_000_000)
    pay = _pay_id()
    await asyncio.gather(
        *[
            service._credit_paid_order(order, pay, "checkout" if i % 2 else "webhook")
            for i in range(8)
        ],
        *[_hook(_captured(order, pay)) for _ in range(8)],
    )
    entries = await _entries(org)
    assert sorted((e.origin, e.amount_minor) for e in entries) == [
        ("bonus", 200_000),
        ("razorpay", 1_000_000),
    ]
    assert await _balance(org.id) == 1_200_000
    assert await service.reconcile(org.id) == []


async def test_a_second_payment_id_on_a_paid_order_credits_nothing(org):
    await service.get_or_create_wallet(org.id)
    order = await _order(org, 100_000)
    await service._credit_paid_order(order, _pay_id(), "checkout")
    assert not await service._credit_paid_order(order, _pay_id(), "webhook")
    assert await _balance(org.id) == 105_000


async def test_a_payment_id_seen_on_another_order_credits_nothing_there(org):
    await service.get_or_create_wallet(org.id)
    first, second = await _order(org, 100_000), await _order(org, 1_000_000)
    pay = _pay_id()
    await service._credit_paid_order(first, pay, "checkout")
    assert not await service._credit_paid_order(
        second, pay, "webhook"
    )  # not even its bonus
    assert await _balance(org.id) == 105_000
    assert (
        await db_client.get_billing_order(second.razorpay_order_id)
    ).status == "created"


async def test_webhook_amount_that_differs_from_the_order_credits_nothing(org):
    await service.get_or_create_wallet(org.id)
    order = await _order(org, 1_000_000)
    await _hook(_captured(order, _pay_id(), amount=100))
    assert await _balance(org.id) == 0 and await _entries(org) == []


async def test_a_failed_payment_credits_nothing_and_a_later_success_still_can(org):
    await service.get_or_create_wallet(org.id)
    order = await _order(org, 500_000)
    await _hook(_failed(order))
    assert await _balance(org.id) == 0 and await _entries(org) == []
    assert (
        await db_client.get_billing_order(order.razorpay_order_id)
    ).status == "failed"
    await _hook(
        _captured(order, _pay_id())
    )  # Razorpay lets the customer retry on the same order
    assert await _balance(org.id) == 575_000
    await _hook(_failed(order))  # a stray failure after success changes nothing
    assert (await db_client.get_billing_order(order.razorpay_order_id)).status == "paid"


async def test_a_full_refund_takes_back_the_purchase_and_the_bonus_once(org):
    await service.get_or_create_wallet(org.id)
    order, pay = await _order(org, 1_000_000), _pay_id()
    await _hook(_captured(order, pay))
    assert await _balance(org.id) == 1_200_000
    await _hook(_refund(pay, 1_000_000))
    await _hook(_refund(pay, 1_000_000))  # the same event delivered twice
    assert await _balance(org.id) == 0
    assert sorted(
        (e.entry_type, e.origin, e.amount_minor) for e in await _entries(org)
    ) == [
        ("grant", "bonus", 200_000),
        ("purchase", "razorpay", 1_000_000),
        ("refund", "bonus_reversal", -200_000),
        ("refund", "razorpay", -1_000_000),
    ]
    assert (
        await db_client.get_billing_order(order.razorpay_order_id)
    ).status == "refunded"
    await _hook(
        _captured(order, pay)
    )  # a late duplicate of the capture does not credit it again
    assert await _balance(org.id) == 0
    assert await service.reconcile(org.id) == []


async def test_a_partial_refund_changes_nothing_for_a_person_to_decide(org):
    await service.get_or_create_wallet(org.id)
    order, pay = await _order(org, 1_000_000), _pay_id()
    await _hook(_captured(order, pay))
    await _hook(_refund(pay, 400_000))
    assert await _balance(org.id) == 1_200_000
    assert (await db_client.get_billing_order(order.razorpay_order_id)).status == "paid"


async def test_refunding_credits_that_were_spent_leaves_the_wallet_below_zero_and_blocks_calls(
    org,
):
    await service.get_or_create_wallet(org.id)
    order, pay = await _order(org, 1_000_000), _pay_id()
    await _hook(_captured(order, pay))
    await db_client.apply_ledger_entry(
        organization_id=org.id,
        entry_type="debit",
        origin="call",
        amount_minor=-900_000,
        description="spent",
    )
    await _hook(_refund(pay, 1_000_000))
    assert await _balance(org.id) == -900_000
    with patch.object(config, "BILLING_ENABLED", True):
        assert not (await service.authorize_call(org.id)).allowed


async def test_reconciliation_names_each_kind_of_disagreement(org):
    await service.get_or_create_wallet(org.id)
    clean = await _order(org, 250_000)
    await service._credit_paid_order(clean, _pay_id(), "checkout")
    assert await service.reconcile(org.id) == []

    no_purchase = await _order(org, 100_000)
    await db_client.mark_billing_order(
        no_purchase.razorpay_order_id, "paid"
    )  # marked paid, nothing in the ledger
    doubled = await _order(org, 100_000)
    for _ in range(
        2
    ):  # the low-level writer does not guard the order, as a manual fix-up would not
        await db_client.apply_ledger_entry(
            organization_id=org.id,
            entry_type="purchase",
            origin="razorpay",
            amount_minor=100_000,
            razorpay_order_id=doubled.razorpay_order_id,
            razorpay_payment_id=_pay_id(),
        )
    wrong_amount = await _order(org, 100_000)
    await db_client.apply_ledger_entry(
        organization_id=org.id,
        entry_type="purchase",
        origin="razorpay",
        amount_minor=90_000,  # the ledger holds less than the order says was paid
        razorpay_order_id=wrong_amount.razorpay_order_id,
        razorpay_payment_id=_pay_id(),
    )
    no_bonus = await _order(org, 250_000)
    await db_client.apply_ledger_entry(
        organization_id=org.id,
        entry_type="purchase",
        origin="razorpay",
        amount_minor=250_000,
        razorpay_order_id=no_bonus.razorpay_order_id,
        razorpay_payment_id=_pay_id(),
    )
    from sqlalchemy import text

    async with (
        db_client.async_session() as session
    ):  # drift between the wallet and its ledger
        await session.execute(
            text(
                "UPDATE billing_wallets SET balance_minor = balance_minor + 7 WHERE organization_id=:o"
            ),
            {"o": org.id},
        )
        await session.commit()

    found = {(f.get("order_id"), f["issue"]) for f in await service.reconcile(org.id)}
    assert found == {
        (no_purchase.razorpay_order_id, "paid_order_without_purchase"),
        (doubled.razorpay_order_id, "duplicate_purchase"),
        (
            doubled.razorpay_order_id,
            "bonus_mismatch",
        ),  # 2 x Rs 1,000 paid, no 5% bonus recorded
        (wrong_amount.razorpay_order_id, "purchase_amount_mismatch"),
        (wrong_amount.razorpay_order_id, "bonus_mismatch"),
        (no_bonus.razorpay_order_id, "bonus_mismatch"),
        (None, "wallet_mismatch"),
    }
    drift = next(
        f for f in await service.reconcile(org.id) if f["issue"] == "wallet_mismatch"
    )
    assert drift["wallet"] - drift["ledger"] == 7


def test_the_per_second_charge_is_exact_and_never_rounds_down():
    charge = service.charge_for_seconds
    assert charge(60, 600) == 600 and charge(1, 600) == 10 and charge(0, 600) == 0
    assert charge(33.3, 600) == 333  # float noise must not become a 334th paisa
    assert charge(90.5, 200) == 302  # 301.67 rounds up
    assert charge(0.001, 600) == 1  # a started millisecond is never free


# ---- included minutes: one allowance per organization and period, settled with the debit ------------------
async def _on_plan(org, included_minutes, **limits):
    await db_client.save_plan(
        org.codes[0],
        name="T",
        price_minor=None,
        limits={"included_minutes": included_minutes, **limits},
    )
    await plans.change_plan(org.id, org.codes[0], None, as_platform=True)


async def _fund(org, amount=1_000_000):
    await service.get_or_create_wallet(org.id)
    await db_client.apply_ledger_entry(
        organization_id=org.id,
        entry_type="grant",
        origin="admin",
        amount_minor=amount,
        description="t",
    )
    return await _balance(org.id)


async def _covered_ms(org):
    return sum(
        int((e.meta or {}).get("covered_by_plan_ms", 0))
        for e in await _entries(org)
        if e.origin == "call"
    )


async def test_calls_ending_together_cannot_use_the_same_included_minutes(org):
    await _on_plan(org, 2)
    start = await _fund(org)
    runs = [await _run(org, 60) for _ in range(5)]
    with patch.object(config, "BILLING_ENABLED", True):
        # Newest first and all at once: the order the old "runs before this one" count could not survive.
        await asyncio.gather(*[service.charge_completed_run(r) for r in reversed(runs)])
        await asyncio.gather(
            *[service.charge_completed_run(r) for r in runs]
        )  # a second sweep: no change
    assert (
        await _covered_ms(org) == 120_000
    )  # exactly the two included minutes, never more
    assert (
        await _balance(org.id) == start - 3 * 600
    )  # the other three minutes, from the wallet
    assert len([e for e in await _entries(org) if e.origin == "call"]) == 5
    assert (await plans.snapshot(org.id))["used"]["included_minutes"] == 2.0


async def test_the_allowance_belongs_to_one_organization(org, other_org):
    await _on_plan(org, 2)
    await _on_plan(other_org, 2)
    mine, theirs = await _fund(org), await _fund(other_org)
    with patch.object(config, "BILLING_ENABLED", True):
        await asyncio.gather(
            service.charge_completed_run(await _run(org, 120)),
            service.charge_completed_run(await _run(other_org, 120)),
        )
    assert (
        await _balance(org.id) == mine and await _balance(other_org.id) == theirs
    )  # both fully included
    assert await _covered_ms(org) == 120_000 and await _covered_ms(other_org) == 120_000


async def test_a_new_period_starts_a_new_allowance_and_unused_minutes_do_not_roll_over(
    org,
):
    """Policy today: no rollover. 90 s of the first period's 120 s go unused and are simply lost."""
    await _on_plan(org, 2)
    start = await _fund(org)
    with patch.object(config, "BILLING_ENABLED", True):
        await service.charge_completed_run(await _run(org, 30))
        assert await _balance(org.id) == start
        await plans.record_payment(
            org.id, None, None
        )  # the renewal: a new period begins
        await service.charge_completed_run(await _run(org, 180))
    # 120 s covered (not 210), 60 s from the wallet.
    assert await _balance(org.id) == start - 600


async def test_an_expired_subscription_gets_no_included_minutes(org):
    await _on_plan(org, 2)
    start = await _fund(org)
    await db_client.save_subscription(org.id, status="expired")
    with patch.object(config, "BILLING_ENABLED", True):
        await service.charge_completed_run(await _run(org, 60))
    assert await _balance(org.id) == start - 600 and await _covered_ms(org) == 0


async def test_short_and_fractional_calls_settle_per_second_across_the_allowance(org):
    await _on_plan(org, 1)  # 60 s included
    start = await _fund(org)
    with patch.object(config, "BILLING_ENABLED", True):
        await service.charge_completed_run(
            await _run(org, 7)
        )  # an interrupted call: inside the allowance
        await service.charge_completed_run(
            await _run(org, 45.5)
        )  # 52.5 s used, 7.5 s left
        assert await _balance(org.id) == start
        await service.charge_completed_run(
            await _run(org, 10.5)
        )  # 7.5 s covered, 3 s from the wallet
    assert await _balance(org.id) == start - 30
    assert await _covered_ms(org) == 60_000


async def test_a_webhook_with_a_wrong_signature_credits_nothing(org):
    await service.get_or_create_wallet(org.id)
    order = await _order(org, 500_000)
    with pytest.raises(service.BillingError) as raised:
        await _hook(_captured(order, _pay_id()), signature="0" * 64)
    assert raised.value.status_code == 401
    assert await _balance(org.id) == 0 and await _entries(org) == []
