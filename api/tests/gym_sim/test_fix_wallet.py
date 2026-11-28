"""Wallet protection for calls: running calls hold part of the balance, and a new call may only last as long as
what is left can pay for (plus included plan minutes). Prices are the configured ones, not changed here."""

import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import text

from api.db import db_client
from api.services.billing import config, service
from api.services.platform import plans

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def org(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    user, _ = await db_client.get_or_create_user_by_provider_id(
        f"gymsim-fix-wal-u{tag}"
    )
    o, _ = await db_client.get_or_create_organization_by_provider_id(
        f"gymsim-fix-wal-o{tag}", user.id
    )
    wf = await db_client.create_workflow(
        f"gymsim-fix-wal-{tag}", {"nodes": [], "edges": []}, user.id, o.id
    )
    made = SimpleNamespace(id=o.id, user=user, wf=wf.id, code=f"wal{tag}")
    yield made
    async with db_client.async_session() as s:
        await s.execute(
            text("DELETE FROM workflow_runs WHERE workflow_id=:w"), {"w": wf.id}
        )
        for t in (
            "billing_ledger_entries",
            "billing_wallets",
            "subscription_events",
            "organization_subscriptions",
        ):
            await s.execute(
                text(f"DELETE FROM {t} WHERE organization_id=:o"), {"o": o.id}
            )
        await s.execute(
            text("DELETE FROM billing_plans WHERE code=:c"), {"c": made.code}
        )
        await s.commit()


async def _fund(org, minor):
    await service.get_or_create_wallet(org.id)
    await db_client.apply_ledger_entry(
        organization_id=org.id,
        entry_type="grant",
        origin="admin",
        amount_minor=minor,
        description="t",
    )


async def _run(org, state="running"):
    run = await db_client.create_workflow_run(
        f"wal-{uuid.uuid4().hex[:6]}",
        org.wf,
        "webrtc",
        org.user.id,
        organization_id=org.id,
    )
    async with db_client.async_session() as s:
        await s.execute(
            text("UPDATE workflow_runs SET state=:s WHERE id=:i"),
            {"s": state, "i": run.id},
        )
        await s.commit()
    return run.id


@pytest.fixture(autouse=True)
def _billing_on(monkeypatch):
    monkeypatch.setattr(config, "BILLING_ENABLED", True)
    monkeypatch.setattr(config, "BILLING_CALL_RESERVE_MINUTES", 5)


async def test_running_calls_hold_part_of_the_wallet(org):
    reserve = config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR * 5  # Rs 30 at Rs 6/min
    await _fund(
        org, reserve * 2 + config.BILLING_MIN_BALANCE_MINOR
    )  # room for two running calls and one more start
    assert (await service.authorize_call(org.id)).allowed
    a, b = await _run(org), await _run(org)
    assert (await service.authorize_call(org.id)).allowed  # exactly the minimum left
    c = await _run(org)
    assert not (
        await service.authorize_call(org.id)
    ).allowed  # three running calls hold more than the wallet
    # the call being started does not count against itself
    assert (await service.authorize_call(org.id, exclude_run_id=c)).allowed
    # a finished call releases its share
    async with db_client.async_session() as s:
        await s.execute(
            text(
                "UPDATE workflow_runs SET state='completed', is_completed=true WHERE id=:i"
            ),
            {"i": a},
        )
        await s.commit()
    assert (await service.authorize_call(org.id)).allowed
    del b


async def test_a_call_cannot_run_longer_than_the_wallet_can_pay(org):
    await _fund(org, 1200)  # Rs 12 = 2 minutes at Rs 6
    run = await _run(org, "initialized")
    managed = service.BILLING_TIER_MANAGED
    assert await service.call_budget_seconds(org.id, run, managed, 300) == 120
    assert (
        await service.call_budget_seconds(org.id, run, managed, 60) == 60
    )  # the configured maximum stays the cap
    assert (
        await service.call_budget_seconds(org.id, run, service.BILLING_TIER_BYOK, 300)
        == 300
    )  # Rs 2/min: 6 min
    # another running call holds Rs 30 (more than the wallet): nothing is left for this one
    await _run(org)
    assert await service.call_budget_seconds(org.id, run, managed, 300) == 0
    assert not (await service.authorize_call(org.id, exclude_run_id=run)).allowed


async def test_included_plan_minutes_extend_the_budget(org):
    await db_client.save_plan(
        org.code, name="T", price_minor=None, limits={"included_minutes": 3}
    )
    await plans.change_plan(org.id, org.code, None, as_platform=True)
    await _fund(org, 600)  # 1 paid minute
    run = await _run(org, "initialized")
    assert (
        await service.call_budget_seconds(
            org.id, run, service.BILLING_TIER_MANAGED, 600
        )
        == 60 + 180
    )


async def test_billing_off_changes_nothing(org, monkeypatch):
    monkeypatch.setattr(config, "BILLING_ENABLED", False)
    run = await _run(org, "initialized")
    assert (
        await service.call_budget_seconds(
            org.id, run, service.BILLING_TIER_MANAGED, 300
        )
        == 300
    )
    assert (await service.authorize_call(org.id)).allowed


async def test_a_wallet_paid_call_stays_within_the_balance(org):
    """End to end on the ledger: a call that lasts its whole budget leaves the wallet at zero or above."""
    await _fund(org, 900)  # Rs 9
    run = await _run(org, "initialized")
    budget = await service.call_budget_seconds(
        org.id, run, service.BILLING_TIER_MANAGED, 600
    )
    with patch.object(config, "BILLING_ENABLED", True):
        charge = service.charge_for_seconds(
            budget, config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR
        )
    assert (
        charge <= 900
        and 900 - charge < config.BILLING_MANAGED_PRICE_PER_MINUTE_MINOR / 60 * 2
    )
