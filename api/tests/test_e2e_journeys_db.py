"""Whole journeys through the real routes, roles and database (no mocks), the way a person
would walk them. Journey B (agents, numbers, knowledge per business) is covered end to end in
test_business_resources_db.py and journey C (billing top-up, bonus, refund, call usage) in
test_billing_test_mode_db.py; this file covers A (a gym from empty to a paid, checked-in member)
and D (support) and the attempts to cross a business or organization with a manipulated id."""

import uuid
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from api.app import app
from api.db import db_client
from api.services.auth.depends import get_user

pytestmark = pytest.mark.real_permissions

TABLES = (
    "support_tickets",
    "gym_session_bookings",
    "gym_sessions",
    "gym_payments",
    "gym_membership_events",
    "gym_membership_freezes",
    "gym_attendance",
    "gym_memberships",
    "gym_member_profiles",
    "gym_plans",
    "estate_properties",
    "organization_template_installations",
    "crm_custom_field_definitions",
    "crm_appointments",
    "crm_tasks",
    "crm_staff",
    "crm_activities",
    "crm_contacts",
    "crm_lead_sources",
    "crm_pipeline_stages",
    "business_workspace_members",
    "business_workspaces",
    "audit_events",
)


async def _org(tag, role="owner"):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"e2e_u_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"e2e_o_{tag}", user.id
    )
    await db_client.add_user_to_organization(user.id, org.id, role=role)
    await db_client.set_organization_member_role(user.id, org.id, role)
    return SimpleNamespace(
        org=org.id,
        user=SimpleNamespace(
            id=user.id,
            provider_id=f"e2e_u_{tag}",
            email=f"{tag}@example.com",
            selected_organization_id=org.id,
            is_superuser=False,
        ),
    )


@pytest.fixture
async def world(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    a, b = await _org(f"a{tag}"), await _org(f"b{tag}")
    a.gym = (
        await db_client.create_business_workspace(a.org, "FitZone", user_id=a.user.id)
    ).id
    a.estate = (
        await db_client.create_business_workspace(a.org, "Prime", user_id=a.user.id)
    ).id
    b.gym = (
        await db_client.create_business_workspace(b.org, "Other Gym", user_id=b.user.id)
    ).id
    yield SimpleNamespace(a=a, b=b)
    async with db_client.async_session() as session:
        await session.execute(
            text(
                "DELETE FROM support_ticket_notes WHERE ticket_id IN "
                "(SELECT id FROM support_tickets WHERE organization_id = ANY(:o))"
            ),
            {"o": [a.org, b.org]},
        )
        for table in TABLES:
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id = ANY(:o)"),
                {"o": [a.org, b.org]},
            )
        await session.commit()


@pytest.fixture
async def api():
    clients, users = [], {}
    app.dependency_overrides[get_user] = lambda request: users[
        request.headers["x-test-user"]
    ]
    # FastAPI needs the annotation to inject the request into the override.
    app.dependency_overrides[get_user] = _current(users)

    def as_user(user, business=None):
        users[str(user.id)] = user
        headers = {"X-Test-User": str(user.id)}
        if business is not None:
            headers["X-Business-Id"] = str(business)
        c = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://t/api/v1",
            headers=headers,
        )
        clients.append(c)
        return c

    yield as_user
    app.dependency_overrides.pop(get_user, None)
    for c in clients:
        await c.aclose()


def _current(users):
    def current_user(request: Request):
        return users[request.headers["x-test-user"]]

    return current_user


async def test_journey_a_a_gym_from_empty_to_a_paid_checked_in_member(world, api):
    owner = api(world.a.user, world.a.gym)
    assert (
        await owner.post(
            f"/businesses/{world.a.gym}/template", json={"template_key": "gym"}
        )
    ).status_code == 200
    plan = (
        await owner.post(
            "/crm/gym/plans",
            json={
                "name": "Monthly",
                "duration_days": 30,
                "price": "1500.00",
                "plan_type": "monthly",
            },
        )
    ).json()
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    member = (
        await owner.post(
            "/crm/gym/members",
            json={
                "name": "Rahul Verma",
                "phone": "9876501001",
                "plan_id": plan["id"],
                "starts_on": str(today),
            },
        )
    ).json()
    cid = member["contact_id"]

    paid = await owner.post(
        "/crm/gym/payments",
        json={
            "contact_id": cid,
            "membership_id": member["membership_id"],
            "amount": "1000.00",
            "method": "upi",
        },
    )
    assert paid.status_code == 201
    detail = (await owner.get(f"/crm/gym/members/{cid}")).json()
    card = detail["memberships"][0]
    assert card["state"] == "active"
    assert (card["price"], card["due"]) == ("1500.00", "500.00")

    checked = await owner.post("/crm/gym/attendance", json={"contact_id": cid})
    assert checked.status_code in (200, 201)
    day = (await owner.get("/crm/gym/attendance/day")).json()
    assert [v["contact_id"] for v in day["visits"]] == [cid]
    outstanding = (await owner.get("/crm/gym/outstanding")).json()
    assert "500.00" in str(outstanding)


async def test_manipulated_ids_never_cross_a_business_or_an_organization(world, api):
    own = api(world.a.user, world.a.gym)
    await own.post(f"/businesses/{world.a.gym}/template", json={"template_key": "gym"})
    member = (
        await own.post("/crm/gym/members", json={"name": "Asha", "phone": "9876502002"})
    ).json()
    cid = member["contact_id"]

    # The same member asked for through the other business of the same organization.
    estate = api(world.a.user, world.a.estate)
    r = await estate.get(f"/crm/gym/members/{cid}")
    assert r.status_code in (403, 404)
    # ...and with a business that belongs to another organization.
    foreign = api(world.a.user, world.b.gym)
    assert (await foreign.get("/crm/gym/members")).status_code in (403, 404)
    assert (await foreign.get(f"/crm/gym/members/{cid}")).status_code in (403, 404)
    # The other organization's owner cannot reach it either, with the right ids or the wrong ones.
    other = api(world.b.user, world.b.gym)
    assert (await other.get(f"/crm/gym/members/{cid}")).status_code in (403, 404)
    assert (
        await other.post("/crm/gym/attendance", json={"contact_id": cid})
    ).status_code in (403, 404)
    assert (
        await other.patch(f"/crm/gym/members/{cid}", json={"name": "Hacked"})
    ).status_code in (403, 404)
    # The member is unchanged.
    assert (await own.get(f"/crm/gym/members/{cid}")).json()["name"] == "Asha"


async def test_journey_d_support_stays_inside_the_organization(world, api):
    mine, theirs = api(world.a.user), api(world.b.user)
    made = await mine.post(
        "/support/tickets",
        json={
            "subject": "Wallet not updated",
            "body": "Paid but no credit. My password: Sup3rSecret!99 and key sk-live-abcdefghijklmnopqrstuv",
            "category": "billing",
            "priority": "high",
        },
    )
    assert made.status_code == 200
    ticket = made.json()
    assert "Sup3rSecret" not in ticket["body"]
    assert "sk-live-abcdefghijklmnopqrstuv" not in ticket["body"]

    listed = (await mine.get("/support/tickets")).json()
    assert [t["id"] for t in listed["items"]] == [ticket["id"]]
    assert (await mine.get("/support/tickets?status=open")).json()["total"] == 1
    assert (await mine.get("/support/tickets?status=closed")).json()["total"] == 0
    reply = await mine.post(
        f"/support/tickets/{ticket['id']}/replies", json={"body": "Still waiting"}
    )
    assert (
        reply.status_code == 200 and reply.json()["notes"][-1]["author_kind"] != "staff"
    )

    # Another organization sees none of it, by list or by id.
    assert (await theirs.get("/support/tickets")).json()["items"] == []
    assert (await theirs.get(f"/support/tickets/{ticket['id']}")).status_code == 404
    assert (
        await theirs.post(
            f"/support/tickets/{ticket['id']}/replies", json={"body": "intruder"}
        )
    ).status_code == 404
