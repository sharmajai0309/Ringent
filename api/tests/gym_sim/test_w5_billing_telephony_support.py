"""W5: FitZone billing test mode, telephony/records wiring, support. Local test DB only; real Plivo/Razorpay NOT TESTED."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from api import constants
from api.app import app
from api.db import db_client
from api.services.auth.depends import get_user
from api.services.billing import config, service, test_mode
from api.services.platform import plans
from api.tests.gym_sim.common import RUN_ID, guard

pytestmark = [pytest.mark.asyncio, pytest.mark.real_permissions]

PFX = RUN_ID + "-w5"
TABLES = (
    "usage_events",
    "subscription_events",
    "organization_subscriptions",
    "billing_ledger_entries",
    "billing_orders",
)


@pytest.fixture
async def w(setup_test_database):
    guard()
    tag = uuid.uuid4().hex[:6]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"{PFX}-u{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{PFX}-o{tag}", user.id
    )
    ouser, _ = await db_client.get_or_create_user_by_provider_id(f"{PFX}-x{tag}")
    oorg, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{PFX}-ox{tag}", ouser.id
    )
    await db_client.add_user_to_organization(user.id, org.id, role="owner")
    await db_client.set_organization_member_role(user.id, org.id, "owner")
    await db_client.add_user_to_organization(ouser.id, oorg.id, role="owner")
    await db_client.set_organization_member_role(ouser.id, oorg.id, "owner")

    def mk(u, o):
        return SimpleNamespace(
            id=u.id,
            provider_id=u.provider_id,
            email=f"{u.id}@example.com",
            selected_organization_id=o.id,
            is_superuser=False,
        )

    s = SimpleNamespace(
        org=org.id,
        other_org=oorg.id,
        user=mk(user, org),
        other=mk(ouser, oorg),
        code=f"w5{tag}",
    )
    s.gym = (
        await db_client.create_business_workspace(org.id, "FitZone", user_id=user.id)
    ).id
    s.estate = (
        await db_client.create_business_workspace(
            org.id, "Prime Estate", user_id=user.id
        )
    ).id
    yield s
    ids = [org.id, oorg.id]
    async with db_client.async_session() as se:
        q = lambda sql: se.execute(text(sql), {"i": ids})
        await q(
            "DELETE FROM support_ticket_notes WHERE ticket_id IN (SELECT id FROM support_tickets WHERE organization_id = ANY(:i))"
        )
        await q("DELETE FROM support_tickets WHERE organization_id = ANY(:i)")
        await q("DELETE FROM inbound_call_claims WHERE organization_id = ANY(:i)")
        await q(
            "DELETE FROM workflow_runs WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
        )
        await q(
            "UPDATE telephony_phone_numbers SET inbound_workflow_id = NULL WHERE organization_id = ANY(:i)"
        )
        await q(
            "UPDATE workflows SET released_definition_id = NULL WHERE organization_id = ANY(:i)"
        )
        await q(
            "DELETE FROM workflow_definitions WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
        )
        await q("DELETE FROM workflows WHERE organization_id = ANY(:i)")
        await q("DELETE FROM telephony_phone_numbers WHERE organization_id = ANY(:i)")
        await q("DELETE FROM telephony_configurations WHERE organization_id = ANY(:i)")
        for t in TABLES:
            await q(f"DELETE FROM {t} WHERE organization_id = ANY(:i)")
        await q("DELETE FROM business_workspaces WHERE organization_id = ANY(:i)")
        await q("DELETE FROM audit_events WHERE organization_id = ANY(:i)")
        await se.execute(text("DELETE FROM billing_plans WHERE code=:c"), {"c": s.code})
        await se.commit()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(config, "BILLING_TEST_MODE_ENABLED", True)
    monkeypatch.setattr(constants, "ENVIRONMENT", "test")


@pytest.fixture
async def api():
    clients, users = [], {}

    def cur(request: Request):
        return users[request.headers["x-test-user"]]

    app.dependency_overrides[get_user] = cur

    def as_user(u, business=None):
        users[str(u.id)] = u
        h = {"X-Test-User": str(u.id)}
        if business is not None:
            h["X-Business-Id"] = str(business)
        c = AsyncClient(
            transport=ASGITransport(app=app), base_url="http://t/api/v1", headers=h
        )
        clients.append(c)
        return c

    yield as_user
    app.dependency_overrides.pop(get_user, None)
    for c in clients:
        await c.aclose()


async def _entries(org):
    return (
        await db_client.list_ledger_entries(organization_id=org, page=1, limit=200)
    ).entries


async def _bal(org):
    return int((await db_client.get_wallet(org)).balance_minor)


# ---------------------------------------------------------------- billing
@pytest.mark.parametrize(
    "rupees,pct", [(500, 0), (1000, 5), (2500, 10), (5000, 15), (10000, 20)]
)
async def test_topup_bonus_tier(w, on, rupees, pct):
    paise = rupees * 100
    out = await test_mode.simulate_payment(w.org, paise, "success", 1, w.user.id)
    assert out["order_status"] == "paid"
    assert out["bonus_minor"] == paise * pct // 100
    assert await _bal(w.org) == paise + paise * pct // 100
    assert await service.reconcile(w.org) == []
    assert all(test_mode.is_test_entry(e) for e in await _entries(w.org))


async def test_failed_payment_and_duplicate_webhooks(w, on):
    f = await test_mode.simulate_payment(w.org, 100_000, "failed", 2, w.user.id)
    assert f["order_status"] == "failed" and await _entries(w.org) == []
    out = await test_mode.simulate_payment(
        w.org, 100_000, "success", 5, w.user.id
    )  # 5 identical webhooks
    es = await _entries(w.org)
    assert sorted((e.entry_type, e.origin) for e in es) == [
        ("grant", "bonus"),
        ("purchase", "razorpay"),
    ]
    assert await _bal(w.org) == 105_000 and out["bonus_minor"] == 5_000


async def test_reconcile_empty_for_fresh_org_and_test_credit_always_marked(w, on):
    assert await service.reconcile(w.org) == []
    await test_mode.grant(w.org, 50_000, "w5", w.user.id)
    await test_mode.simulate_payment(w.org, 250_000, "success", 1, w.user.id)
    es = await _entries(w.org)
    # no razorpay-origin entry exists without the test marker
    assert [
        e for e in es if e.origin == "razorpay" and not test_mode.is_test_entry(e)
    ] == []
    assert es and all(test_mode.is_test_entry(e) for e in es)


async def test_included_minutes_then_overage_six_rupees_a_minute(w, on):
    await db_client.save_plan(
        w.code, name="FZ", price_minor=None, limits={"included_minutes": 2}
    )
    await plans.change_plan(w.org, w.code, None, as_platform=True)
    await test_mode.grant(w.org, 100_000, None, w.user.id)
    a = await test_mode.simulate_call(w.org, 120, managed=True)
    assert a["charged_minor"] == 0
    b = await test_mode.simulate_call(w.org, 120, managed=True)
    assert b["charged_minor"] == 1200  # 2 min * Rs 6
    assert await _bal(w.org) == 100_000 - 1200
    assert await service.reconcile(w.org) == []


# ---------------------------------------------------------------- telephony / records
def _defn():
    return {
        "nodes": [
            {
                "id": "start",
                "type": "startCall",
                "position": {"x": 0, "y": 0},
                "data": {"name": "Start", "prompt": "Hi"},
            }
        ],
        "edges": [],
    }


async def _agent(w, name, org=None, user=None):
    return (
        await db_client.create_workflow(
            name, _defn(), (user or w.user).id, org or w.org
        )
    ).id


async def _number(w, addr, agent=None):
    cfg = await db_client.create_telephony_configuration(
        w.org,
        f"Plivo {addr}",
        "plivo",
        {"auth_id": f"MA{addr[-4:]}", "auth_token": "t"},
    )
    return (
        await db_client.create_phone_number(
            w.org, cfg.id, addr, "IN", inbound_workflow_id=agent
        )
    ).id


def _assign(c, b, kind, rid, assign=True):
    return c.post(
        f"/businesses/{b}/resources",
        json={"resource_type": kind, "resource_id": rid, "assign": assign},
    )


async def test_fitzone_numbers_agents_connections_and_runs(w, api):
    c = api(w.user)
    rec = await _agent(w, "FitZone Receptionist")
    fup = await _agent(w, "FitZone Follow-up")
    est = await _agent(w, "Estate Agent")
    n_in = await _number(w, "+919800050001", rec)
    n_stray = await _number(w, "+919800050002")
    for kind, rid in (
        ("agent", rec),
        ("agent", fup),
        ("phone_number", n_in),
        ("phone_number", n_stray),
    ):
        assert (await _assign(c, w.gym, kind, rid)).status_code == 200
    assert (await _assign(c, w.estate, "agent", est)).status_code == 200

    v = (await c.get(f"/businesses/{w.gym}/connections")).json()
    agents = {a["name"]: a for a in v["agents"]}
    assert set(agents) == {
        "FitZone Receptionist",
        "FitZone Follow-up",
    }  # estate agent not listed
    assert agents["FitZone Receptionist"]["direction"] == "inbound"
    assert (
        agents["FitZone Follow-up"]["direction"] == "none"
    )  # honest: no number, not outbound-configured
    nums = {n["address"]: n for n in v["numbers"]}
    assert (
        nums["+919800050001"]["status"] == "connected"
        and nums["+919800050001"]["inbound_agent"] == "FitZone Receptionist"
    )
    assert nums["+919800050002"]["status"] == "configuration_required"
    assert (await c.get(f"/businesses/{w.estate}/connections")).json()["numbers"] == []

    # number cannot be pointed at (moved with) an agent of another business
    r = await _assign(c, w.estate, "phone_number", n_in)
    assert r.status_code == 409
    r = await _assign(c, w.estate, "agent", rec)
    assert r.status_code == 409

    # simulated runs, linked to right agent; list per agent (= per business via its agents)
    for i in range(3):
        await db_client.create_workflow_run(
            f"fz-{i}", rec, "webrtc", w.user.id, organization_id=w.org
        )
    await db_client.create_workflow_run(
        "fz-out", fup, "webrtc", w.user.id, organization_id=w.org
    )
    await db_client.create_workflow_run(
        "est-0", est, "webrtc", w.user.id, organization_id=w.org
    )
    g = api(w.user, w.gym)
    r1 = (await g.get(f"/workflow/{rec}/runs")).json()
    assert r1["total_count"] == 3 and all(
        x["name"].startswith("fz-") for x in r1["runs"]
    )
    assert (await g.get(f"/workflow/{fup}/runs")).json()["total_count"] == 1


async def test_runs_of_another_business_agent_hidden(w, api):
    est = await _agent(w, "Estate Agent")
    c = api(w.user)
    await _assign(c, w.estate, "agent", est)
    await db_client.create_workflow_run(
        "est-0", est, "webrtc", w.user.id, organization_id=w.org
    )
    cross = await api(w.user, w.gym).get(f"/workflow/{est}/runs")
    assert cross.status_code in (403, 404) or cross.json().get("total_count") == 0


async def test_no_businessid_filter_on_runs_is_a_gap(w, api):
    """Records the finding: runs list takes no businessId; the allowed filter attributes exclude it."""
    c = api(w.user, w.gym)
    a = await _agent(w, "A")
    r = await c.get(
        f"/workflow/{a}/runs",
        params={"filters": '[{"attribute":"businessId","value":1}]'},
    )
    assert r.status_code == 403


async def test_duplicate_inbound_callback_claims_once(w):
    a = await _agent(w, "Rec")
    first = await db_client.claim_inbound_call(
        organization_id=w.org,
        provider="plivo",
        external_call_id=f"{PFX}-CA1",
        workflow_id=a,
        lease_seconds=30.0,
    )
    second = await db_client.claim_inbound_call(
        organization_id=w.org,
        provider="plivo",
        external_call_id=f"{PFX}-CA1",
        workflow_id=a,
        lease_seconds=30.0,
    )
    assert (first[1], second[1]) == (True, False) and first[0].id == second[0].id


# ---------------------------------------------------------------- support
async def test_support_flow_filter_and_isolation(w, api):
    mine, theirs = api(w.user), api(w.other)
    t = (
        await mine.post(
            "/support/tickets",
            json={
                "subject": "FitZone call quality",
                "body": "Echo on calls",
                "category": "call_quality",
            },
        )
    ).json()
    t2 = (
        await mine.post(
            "/support/tickets",
            json={
                "subject": "FitZone billing q",
                "body": "Bonus missing?",
                "category": "billing",
                "priority": "high",
            },
        )
    ).json()
    assert (await mine.get("/support/tickets")).json()["total"] == 2
    assert (await mine.get("/support/tickets?status=open")).json()["total"] == 2
    assert (await mine.get("/support/tickets?status=resolved")).json()["total"] == 0
    await db_client.update_ticket(t2["id"], status="resolved")
    assert (await mine.get("/support/tickets?status=resolved")).json()["total"] == 1
    r = await mine.post(
        f"/support/tickets/{t2['id']}/replies", json={"body": "still broken"}
    )
    assert (
        r.status_code == 200
        and r.json()["status"] == "open"
        and r.json()["notes"][-1]["body"] == "still broken"
    )
    await db_client.update_ticket(t["id"], status="closed")
    assert (
        await mine.post(f"/support/tickets/{t['id']}/replies", json={"body": "x"})
    ).status_code == 409
    assert (await theirs.get("/support/tickets")).json()["total"] == 0
    assert (await theirs.get(f"/support/tickets/{t['id']}")).status_code == 404
