"""Billing test mode: off by default and in production, admin only, limited, marked, and it runs the real money paths."""

import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from api import constants
from api.db import db_client
from api.app import app
from api.services.auth.depends import get_superuser, get_user
from api.services.billing import config, service, test_mode
from api.services.platform import plans

pytestmark = pytest.mark.asyncio

TABLES = (
    "usage_events",
    "subscription_events",
    "organization_subscriptions",
    "billing_ledger_entries",
    "billing_orders",
)


@pytest.fixture
async def org(setup_test_database):
    from sqlalchemy import text

    tag = uuid.uuid4().hex[:8]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"tm_u_{tag}")
    organization, _ = await db_client.get_or_create_organization_by_provider_id(
        f"tm_o_{tag}", user.id
    )
    made = SimpleNamespace(id=organization.id, user=user, code=f"tm{tag}")
    yield made
    async with db_client.async_session() as session:
        for table in TABLES:
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id=:o"), {"o": made.id}
            )
        await session.execute(
            text("DELETE FROM billing_plans WHERE code=:c"), {"c": made.code}
        )
        await session.commit()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(config, "BILLING_TEST_MODE_ENABLED", True)
    monkeypatch.setattr(constants, "ENVIRONMENT", "test")


async def _entries(org):
    return (
        await db_client.list_ledger_entries(organization_id=org.id, page=1, limit=100)
    ).entries


async def _balance(org):
    return int((await db_client.get_wallet(org.id)).balance_minor)


def test_it_is_off_by_default_and_never_on_in_production(monkeypatch):
    monkeypatch.setattr(config, "BILLING_TEST_MODE_ENABLED", False)
    assert not test_mode.enabled()
    monkeypatch.setattr(config, "BILLING_TEST_MODE_ENABLED", True)
    monkeypatch.setattr(constants, "ENVIRONMENT", "production")
    assert not test_mode.enabled()
    monkeypatch.setattr(constants, "ENVIRONMENT", "local")
    assert test_mode.enabled()


async def test_a_test_grant_is_marked_and_limited(org, on, monkeypatch):
    out = await test_mode.grant(org.id, 50_000, "demo", org.user.id)
    assert out["balance_minor"] == 50_000
    (entry,) = await _entries(org)
    assert entry.origin == "test" and test_mode.is_test_entry(entry)

    with pytest.raises(service.BillingError):
        await test_mode.grant(
            org.id, config.BILLING_TEST_MAX_GRANT_MINOR + 1, None, org.user.id
        )
    monkeypatch.setattr(config, "BILLING_TEST_DAILY_CAP_MINOR", 60_000)
    with pytest.raises(service.BillingError) as cap:
        await test_mode.grant(org.id, 20_000, None, org.user.id)
    assert cap.value.status_code == 429
    assert await _balance(org) == 50_000


async def test_a_simulated_payment_credits_and_gives_the_bonus_once(org, on):
    out = await test_mode.simulate_payment(org.id, 250_000, "success", 3, org.user.id)
    # three identical webhooks, one purchase and one bonus (Rs 2,500 earns 10%)
    assert out["order_status"] == "paid"
    assert out["bonus_minor"] == 25_000 and await _balance(org) == 275_000
    kinds = sorted((e.entry_type, e.origin) for e in await _entries(org))
    assert kinds == [("grant", "bonus"), ("purchase", "razorpay")]
    assert all(test_mode.is_test_entry(e) for e in await _entries(org))
    assert await service.reconcile(org.id) == []


async def test_failed_and_wrong_amount_payments_credit_nothing(org, on):
    failed = await test_mode.simulate_payment(org.id, 100_000, "failed", 1, org.user.id)
    wrong = await test_mode.simulate_payment(
        org.id, 100_000, "amount_mismatch", 2, org.user.id
    )
    assert failed["order_status"] == "failed"
    assert wrong["order_status"] == "created"
    assert await _balance(org) == 0
    assert await _entries(org) == []


async def test_a_refund_takes_back_the_purchase_and_its_bonus(org, on):
    paid = await test_mode.simulate_payment(org.id, 100_000, "success", 1, org.user.id)
    assert await _balance(org) == 105_000
    await test_mode.simulate_refund(org.id, paid["payment_id"])
    assert await _balance(org) == 0
    with pytest.raises(service.BillingError):
        await test_mode.simulate_refund(
            org.id, "pay_real_one"
        )  # real payments: refused


async def test_call_usage_uses_included_minutes_then_the_wallet(org, on):
    await db_client.save_plan(
        org.code, name="T", price_minor=None, limits={"included_minutes": 2}
    )
    await plans.change_plan(org.id, org.code, None, as_platform=True)
    await test_mode.grant(org.id, 100_000, None, org.user.id)

    inside = await test_mode.simulate_call(org.id, 90, managed=True)
    assert inside["charged_minor"] == 0  # 1.5 of the 2 included minutes
    over = await test_mode.simulate_call(org.id, 90, managed=True)
    # 30 s were left in the plan, 60 s are charged at Rs 6/min
    assert over["covered_by_plan_seconds"] == 30
    assert over["charged_minor"] == 600
    assert over["balance_minor"] == 100_000 - 600
    calls = [e for e in await _entries(org) if e.origin == "call"]
    assert calls and all(test_mode.is_test_entry(e) for e in calls)


# ---- the routes -----------------------------------------------------------------------------------------
@pytest.fixture
async def client():
    admin = SimpleNamespace(
        id=1, email="a@x.co", is_superuser=True, selected_organization_id=None
    )
    app.dependency_overrides[get_superuser] = lambda: admin
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://t/api/v1")
    yield c
    app.dependency_overrides.pop(get_superuser, None)
    await c.aclose()


async def test_routes_answer_404_while_test_mode_is_off(client, org, monkeypatch):
    monkeypatch.setattr(config, "BILLING_TEST_MODE_ENABLED", False)
    status = await client.get("/superuser/billing-test/status")
    assert status.status_code == 200 and status.json()["enabled"] is False
    for method, path, body in (
        ("get", "/superuser/billing-test/organizations", None),
        (
            "post",
            "/superuser/billing-test/grant",
            {"organization_id": org.id, "amount_minor": 100},
        ),
        (
            "post",
            "/superuser/billing-test/payments",
            {"organization_id": org.id, "amount_minor": 10000},
        ),
    ):
        r = await getattr(client, method)(path, **({"json": body} if body else {}))
        assert r.status_code == 404, path
    assert await db_client.get_wallet(org.id) is None


async def test_routes_work_when_on_and_are_audited(client, org, on):
    r = await client.post(
        "/superuser/billing-test/grant",
        json={"organization_id": org.id, "amount_minor": 20_000, "note": "x"},
    )
    assert r.status_code == 200 and r.json()["balance_minor"] == 20_000
    too_big = await client.post(
        "/superuser/billing-test/grant",
        json={"organization_id": org.id, "amount_minor": 10**9},
    )
    assert too_big.status_code == 400
    wallet = await client.get(f"/superuser/billing-test/organizations/{org.id}")
    assert wallet.json()["ledger"][0]["is_test"] is True
    events, _ = await db_client.list_audit_events(org.id, action_prefix="billing_test.")
    assert [e.action for e in events] == ["billing_test.grant"]
    assert events[0].details["test"] is True


async def test_a_normal_user_cannot_reach_test_mode(org, on):
    app.dependency_overrides.pop(get_superuser, None)
    normal = SimpleNamespace(
        id=2, email="n@x.co", is_superuser=False, selected_organization_id=org.id
    )
    app.dependency_overrides[get_user] = lambda: normal
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://t/api/v1"
        ) as c:
            for path in ("/status", f"/organizations/{org.id}"):
                r = await c.get(f"/superuser/billing-test{path}")
                assert r.status_code in (401, 403), path
            r = await c.post(
                "/superuser/billing-test/grant",
                json={"organization_id": org.id, "amount_minor": 100},
            )
            assert r.status_code in (401, 403)
    finally:
        app.dependency_overrides.pop(get_user, None)
    assert await db_client.get_wallet(org.id) is None
