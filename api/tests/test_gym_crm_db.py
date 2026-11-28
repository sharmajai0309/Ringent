"""The gym CRM on a real database, through the real routes and roles: members, plans,
memberships (renewal, extension, cancellation, history), freeze policy and allowance,
payments, attendance, trainers, sessions and bookings, and the dashboard figures."""

import asyncio
import uuid
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text

from api.app import app
from api.db import db_client
from api.db.models import AuditEventModel
from api.services.auth.depends import get_user

pytestmark = pytest.mark.real_permissions

IST = ZoneInfo("Asia/Kolkata")
TABLES = (
    "gym_session_bookings",
    "gym_sessions",
    "gym_payments",
    "gym_membership_events",
    "gym_membership_freezes",
    "gym_attendance",
    "gym_memberships",
    "gym_member_profiles",
    "gym_plans",
    "organization_template_installations",
    "crm_custom_field_definitions",
    "crm_appointments",
    "crm_tasks",
    "crm_staff_time_off",
    "crm_staff_shifts",
    "crm_staff",
    "crm_activities",
    "crm_contacts",
    "crm_lead_sources",
    "crm_pipeline_stages",
    "business_workspace_members",
    "business_workspaces",
)


def _today() -> date:
    return datetime.now(IST).date()


async def _user(tag, org_id, role):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"gy_u_{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"gy_u_{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


@pytest.fixture
async def world(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    owner, _ = await db_client.get_or_create_user_by_provider_id(f"gy_u_o{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"gy_o{tag}", owner.id
    )
    w = SimpleNamespace(org=org.id)
    w.owner = await _user(f"o{tag}", org.id, "owner")
    w.desk = await _user(f"d{tag}", org.id, "front_desk")
    w.gym = (
        await db_client.create_business_workspace(
            org.id, "FitZone Gym", user_id=w.owner.id
        )
    ).id
    w.estate = (
        await db_client.create_business_workspace(
            org.id, "Prime Estate", user_id=w.owner.id
        )
    ).id
    await db_client.add_business_member(org.id, w.gym, w.desk.id)
    yield w
    async with db_client.async_session() as session:
        for table in TABLES:
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id = :o"), {"o": org.id}
            )
        await session.execute(
            delete(AuditEventModel).where(AuditEventModel.organization_id == org.id)
        )
        await session.commit()


@pytest.fixture
async def api():
    """One client per (user, business); the user travels in a header so clients made for
    different users can be used side by side."""
    clients, users = [], {}

    def current_user(request: Request):
        return users[request.headers["x-test-user"]]

    app.dependency_overrides[get_user] = current_user

    def as_user(user, business):
        users[str(user.id)] = user
        c = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://t/api/v1",
            headers={"X-Business-Id": str(business), "X-Test-User": str(user.id)},
        )
        clients.append(c)
        return c

    yield as_user
    app.dependency_overrides.pop(get_user, None)
    for c in clients:
        await c.aclose()


@pytest.fixture
async def gym(world, api):
    """The gym business with the template installed, a trainer, and two plans."""
    owner = api(world.owner, world.gym)
    assert (
        await owner.post(
            f"/businesses/{world.gym}/template", json={"template_key": "gym"}
        )
    ).status_code == 200
    trainer = (
        await owner.post(
            "/crm/staff",
            json={"name": "Ravi", "job_title": "Trainer", "specialization": "Strength"},
        )
    ).json()
    monthly = (
        await owner.post(
            "/crm/gym/plans",
            json={
                "name": "Monthly",
                "duration_days": 30,
                "price": "1500.00",
                "plan_type": "monthly",
                "facilities": ["Cardio", "Weights"],
                "freeze_days_allowed": 10,
            },
        )
    ).json()
    annual = (
        await owner.post(
            "/crm/gym/plans",
            json={
                "name": "Annual",
                "duration_days": 365,
                "price": "12000.00",
                "plan_type": "annual",
                "session_allowance": 24,
            },
        )
    ).json()
    return SimpleNamespace(
        world=world,
        owner=owner,
        desk=api(world.desk, world.gym),
        trainer=trainer,
        monthly=monthly,
        annual=annual,
        api=api,
    )


async def _member(
    g, name="Rahul Verma", phone="9876501001", plan=None, starts=None, **extra
):
    body = {"name": name, "phone": phone, **extra}
    if plan:
        body["plan_id"] = plan["id"]
        body["starts_on"] = str(starts or _today())
    r = await g.owner.post("/crm/gym/members", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------------ plans, members


async def test_plans_keep_their_type_facilities_and_allowances(gym):
    plans = (await gym.owner.get("/crm/gym/plans")).json()
    monthly = next(p for p in plans if p["name"] == "Monthly")
    assert monthly["plan_type"] == "monthly" and monthly["facilities"] == [
        "Cardio",
        "Weights",
    ]
    assert monthly["freeze_days_allowed"] == 10 and monthly["session_allowance"] is None
    # The front desk sees the plan but not its price.
    assert (await gym.desk.get("/crm/gym/plans")).json()[0]["price"] is None
    r = await gym.owner.patch(f"/crm/gym/plans/{monthly['id']}", json={"active": False})
    assert r.json()["active"] is False
    assert (
        await gym.owner.post(
            "/crm/gym/plans", json={"name": "Monthly", "duration_days": 30}
        )
    ).status_code == 409


async def test_a_member_gets_a_code_a_membership_and_a_history(gym):
    m = await _member(
        gym,
        plan=gym.monthly,
        address="12 MG Road",
        assigned_trainer_id=gym.trainer["id"],
        emergency_contact_name="Sunita",
    )
    assert m["member_code"] == "M0001" and m["membership_id"]
    second = await _member(gym, name="Asha Rao", phone="9876501002")
    assert second["member_code"] == "M0002" and second["membership_id"] is None

    detail = (await gym.owner.get(f"/crm/gym/members/{m['contact_id']}")).json()
    assert detail["trainer"]["name"] == "Ravi" and detail["address"] == "12 MG Road"
    card = detail["memberships"][0]
    assert card["state"] == "active" and card["plan_name"] == "Monthly"
    assert card["ends_on"] == str(_today() + timedelta(days=29))  # inclusive dates
    assert card["price"] == "1500.00" and card["due"] == "1500.00"
    history = (
        await gym.owner.get(f"/crm/gym/memberships/{m['membership_id']}")
    ).json()["history"]
    assert [h["kind"] for h in history] == ["created"]

    # Money is hidden from the front desk.
    desk_view = (await gym.desk.get(f"/crm/gym/members/{m['contact_id']}")).json()
    assert (
        desk_view["payments"] is None and desk_view["memberships"][0]["price"] is None
    )


async def test_phone_rules_and_duplicates(gym):
    await _member(gym, phone="+91 98765 01010")
    r = await gym.owner.post(
        "/crm/gym/members", json={"name": "Again", "phone": "09876501010"}
    )
    assert r.status_code == 409 and "contact #" in r.json()["detail"]
    assert (
        await gym.owner.post("/crm/gym/members", json={"name": "Bad", "phone": "12345"})
    ).status_code == 400
    assert (
        await gym.owner.post("/crm/gym/members", json={"name": "Nobody"})
    ).status_code == 422  # a phone is needed


async def test_member_list_search_filter_sort_and_pages(gym):
    a = await _member(gym, name="Anil", phone="9876502001", plan=gym.monthly)
    b = await _member(
        gym,
        name="Bela",
        phone="9876502002",
        plan=gym.monthly,
        starts=_today() - timedelta(days=40),
    )
    await _member(gym, name="Chirag", phone="9876502003")
    everyone = (await gym.owner.get("/crm/gym/members?page_size=2&page=1")).json()
    assert everyone["total"] == 3 and [i["name"] for i in everyone["items"]] == [
        "Anil",
        "Bela",
    ]
    assert [
        i["name"]
        for i in (await gym.owner.get("/crm/gym/members?page_size=2&page=2")).json()[
            "items"
        ]
    ] == ["Chirag"]
    assert [
        i["name"]
        for i in (await gym.owner.get("/crm/gym/members?q=bela")).json()["items"]
    ] == ["Bela"]
    assert [
        i["name"]
        for i in (await gym.owner.get("/crm/gym/members?q=M0003")).json()["items"]
    ] == ["Chirag"]
    assert [
        i["name"]
        for i in (await gym.owner.get("/crm/gym/members?state=active")).json()["items"]
    ] == ["Anil"]
    assert [
        i["name"]
        for i in (await gym.owner.get("/crm/gym/members?state=expired")).json()["items"]
    ] == ["Bela"]
    assert [
        i["name"]
        for i in (await gym.owner.get("/crm/gym/members?state=no_membership")).json()[
            "items"
        ]
    ] == ["Chirag"]
    assert [
        i["name"]
        for i in (
            await gym.owner.get("/crm/gym/members?sort=name&descending=true")
        ).json()["items"]
    ][0] == "Chirag"
    assert a["contact_id"] != b["contact_id"]


# ------------------------------------------------------------------------ renewal, extension, cancel


async def test_renewal_extension_and_cancellation_keep_a_trail(gym):
    m = await _member(gym, plan=gym.monthly, starts=_today() - timedelta(days=10))
    mid = m["membership_id"]
    old_end = _today() + timedelta(days=19)
    # Renew early: the new term starts the day after the current one ends.
    renewed = (
        await gym.owner.post(
            f"/crm/gym/memberships/{mid}/renew", json={"plan_id": gym.annual["id"]}
        )
    ).json()
    assert renewed["starts_on"] == str(old_end + timedelta(days=1))
    assert renewed["ends_on"] == str(old_end + timedelta(days=365))
    new_detail = (
        await gym.owner.get(f"/crm/gym/memberships/{renewed['membership_id']}")
    ).json()
    assert new_detail["renewed_from_id"] == mid and new_detail["state"] == "upcoming"
    assert [h["kind"] for h in new_detail["history"]] == ["renewed"]

    ext = (
        await gym.owner.post(
            f"/crm/gym/memberships/{mid}/extend",
            json={"days": 5, "reason": "gym closed for repairs"},
        )
    ).json()
    assert ext["ends_on"] == str(old_end + timedelta(days=5))
    kinds = [
        h["kind"]
        for h in (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()["history"]
    ]
    assert kinds == ["extended", "created"]
    # Extending is for managers.
    assert (
        await gym.desk.post(f"/crm/gym/memberships/{mid}/extend", json={"days": 1})
    ).status_code == 403

    cancelled = (
        await gym.owner.post(
            f"/crm/gym/memberships/{mid}/cancel", json={"reason": "moved city"}
        )
    ).json()
    assert cancelled["status"] == "cancelled"
    assert (
        await gym.owner.post(f"/crm/gym/memberships/{mid}/cancel", json={})
    ).status_code == 409
    assert (
        await gym.owner.post(f"/crm/gym/memberships/{mid}/extend", json={"days": 1})
    ).status_code == 409


# ------------------------------------------------------------------------ freeze and hold


async def _freeze(g, membership_id, start, end, client=None, **extra):
    return await (client or g.owner).post(
        f"/crm/gym/memberships/{membership_id}/freezes",
        json={"starts_on": str(start), "ends_on": str(end), **extra},
    )


async def test_freeze_needs_approval_then_moves_the_expiry_by_the_days_frozen(gym):
    m = await _member(gym, plan=gym.monthly)  # allowance 10 days on this plan
    mid = m["membership_id"]
    end_before = _today() + timedelta(days=29)
    s = _today() + timedelta(days=3)
    r = await _freeze(
        gym, mid, s, s + timedelta(days=4), client=gym.desk, reason="travel"
    )  # 5 days
    assert r.status_code == 201 and r.json()["status"] == "requested"
    freeze_id = r.json()["id"]
    # Requested only: the expiry has not moved, and the desk cannot approve.
    assert (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()[
        "ends_on"
    ] == str(end_before)
    assert (
        await gym.desk.post(f"/crm/gym/freezes/{freeze_id}/approve")
    ).status_code == 403

    approved = (await gym.owner.post(f"/crm/gym/freezes/{freeze_id}/approve")).json()
    assert approved["status"] == "approved" and approved["extended_days"] == 5
    detail = (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()
    assert detail["ends_on"] == str(end_before + timedelta(days=5))
    assert detail["original_ends_on"] == str(
        end_before
    )  # what the member bought is kept
    assert detail["freeze_allowance"] == {
        "allowance_days": 10,
        "used_days": 5,
        "remaining_days": 5,
    }
    assert "frozen" in [h["kind"] for h in detail["history"]]
    assert (
        await gym.owner.post(f"/crm/gym/freezes/{freeze_id}/approve")
    ).status_code == 409  # decided once


async def test_freeze_limits_overlaps_and_early_return(gym):
    m = await _member(gym, plan=gym.monthly)
    mid = m["membership_id"]
    start = _today()
    first = (
        await _freeze(gym, mid, start, start + timedelta(days=5), approve_now=True)
    ).json()  # 6 days, approved now
    assert first["status"] == "approved"
    # Overlap with the live freeze, past dates, outside the term and over the allowance are refused.
    assert (
        await _freeze(gym, mid, start + timedelta(days=3), start + timedelta(days=6))
    ).status_code == 409
    assert (
        await _freeze(gym, mid, start - timedelta(days=3), start - timedelta(days=1))
    ).status_code == 409
    assert (
        await _freeze(gym, mid, start + timedelta(days=40), start + timedelta(days=41))
    ).status_code == 409
    too_long = await _freeze(
        gym, mid, start + timedelta(days=10), start + timedelta(days=14)
    )  # 5 more = 11 > 10
    assert too_long.status_code == 409 and "left" in too_long.json()["detail"]
    ok = await _freeze(
        gym, mid, start + timedelta(days=10), start + timedelta(days=13)
    )  # 4 more = 10
    assert ok.status_code == 201

    # While the first freeze runs the membership is on hold, and filtered as such.
    assert (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()[
        "state"
    ] == "on_hold"
    assert [
        i["state"]
        for i in (await gym.owner.get("/crm/gym/members?state=on_hold")).json()["items"]
    ] == ["on_hold"]

    # The member is back on day 3 of 6: the 3 unused days come off the expiry.
    end_with_freeze = date.fromisoformat(
        (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()["ends_on"]
    )
    # (Simulate "day 3" by freezing from two days ago in the database: starts_on cannot be in the past through the API.)
    async with db_client.async_session() as session:
        await session.execute(
            text(
                "UPDATE gym_membership_freezes SET starts_on = :s, ends_on = :e WHERE id = :i"
            ),
            {
                "s": start - timedelta(days=2),
                "e": start + timedelta(days=3),
                "i": first["id"],
            },
        )
        await session.commit()
    ended = (await gym.owner.post(f"/crm/gym/freezes/{first['id']}/end")).json()
    assert (
        ended["status"] == "ended"
        and ended["days"] == 2
        and ended["extended_days"] == 2
    )
    after = date.fromisoformat(
        (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()["ends_on"]
    )
    assert after == end_with_freeze - timedelta(days=4)  # 6 extended, 2 kept


async def test_freeze_policy_is_the_gyms_own(gym):
    assert (await gym.owner.get("/crm/gym/freeze-policy")).json()[
        "allowance_days"
    ] == 15
    assert (
        await gym.desk.put("/crm/gym/freeze-policy", json={"allowance_days": 99})
    ).status_code == 403
    r = await gym.owner.put(
        "/crm/gym/freeze-policy",
        json={
            "allowance_days": 30,
            "requires_approval": False,
            "extend_expiry": False,
            "max_days_per_freeze": 7,
        },
    )
    assert r.json()["extend_expiry"] is False
    m = await _member(
        gym, plan=gym.annual
    )  # no plan allowance: the policy's 30 days apply
    mid = m["membership_id"]
    s = _today() + timedelta(days=1)
    assert (
        await _freeze(gym, mid, s, s + timedelta(days=9))
    ).status_code == 409  # 10 > 7 per freeze
    auto = await _freeze(gym, mid, s, s + timedelta(days=6), client=gym.desk)
    assert auto.json()["status"] == "approved" and auto.json()["extended_days"] == 0
    detail = (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()
    assert (
        detail["ends_on"] == detail["original_ends_on"]
    )  # policy: expiry does not move


# ------------------------------------------------------------------------ payments


async def test_partial_payment_balance_refund_and_privacy(gym):
    m = await _member(gym, plan=gym.monthly)
    cid, mid = m["contact_id"], m["membership_id"]

    async def pay(**kw):
        return await gym.owner.post(
            "/crm/gym/payments", json={"contact_id": cid, "membership_id": mid, **kw}
        )

    assert (
        await pay(amount="500.00", method="upi", reference="UPI123")
    ).status_code == 201
    detail = (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()
    assert (
        detail["payment_status"] == "partial"
        and detail["paid"] == "500.00"
        and detail["due"] == "1000.00"
    )
    owing = (await gym.owner.get("/crm/gym/outstanding")).json()
    assert [(o["name"], o["due"]) for o in owing] == [("Rahul Verma", "1000.00")]
    assert (await pay(amount="1000.00")).status_code == 201
    assert (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()[
        "payment_status"
    ] == "paid"
    assert (await gym.owner.get("/crm/gym/outstanding")).json() == []

    assert (
        await pay(kind="refund", amount="9999.00")
    ).status_code == 409  # more than was paid
    assert (await pay(kind="refund", amount="300.00")).status_code == 201
    after = (await gym.owner.get(f"/crm/gym/memberships/{mid}")).json()
    assert after["payment_status"] == "partial" and after["paid"] == "1200.00"
    assert (await pay(amount="0")).status_code == 400
    kinds = [h["kind"] for h in after["history"]]
    assert kinds.count("payment") == 3

    # Payments are not for the front desk, and never touch the platform wallet.
    assert (await gym.desk.get("/crm/gym/payments")).status_code == 403
    assert (
        await gym.desk.post(
            "/crm/gym/payments", json={"contact_id": cid, "amount": "10"}
        )
    ).status_code == 403
    rows = (await gym.owner.get(f"/crm/gym/payments?contact_id={cid}")).json()
    assert len(rows) == 3


# ------------------------------------------------------------------------ attendance


async def test_check_in_out_day_list_summary_and_calendar(gym):
    m = await _member(gym, plan=gym.monthly)
    cid = m["contact_id"]
    first = await gym.desk.post("/crm/gym/attendance", json={"contact_id": cid})
    assert first.status_code == 200
    assert (
        await gym.desk.post("/crm/gym/attendance", json={"contact_id": cid})
    ).status_code == 409  # still inside
    out = await gym.desk.post(f"/crm/gym/attendance/{first.json()['id']}/check-out")
    assert out.status_code == 200 and out.json()["checked_out_at"]
    assert (
        await gym.desk.post(f"/crm/gym/attendance/{first.json()['id']}/check-out")
    ).status_code == 409
    assert (
        await gym.desk.post("/crm/gym/attendance", json={"contact_id": cid})
    ).status_code == 200  # a second visit is fine

    day = (await gym.desk.get("/crm/gym/attendance/day")).json()
    assert len(day["visits"]) == 2 and day["visits"][0]["name"] == "Rahul Verma"
    summary = (await gym.owner.get("/crm/gym/attendance/summary")).json()
    assert summary["days"][-1]["visits"] == 2 and summary["days"][-1]["members"] == 1
    calendar = (await gym.owner.get(f"/crm/gym/members/{cid}/attendance")).json()
    assert calendar["attended_days"] == [str(_today())]
    assert (await gym.owner.get(f"/crm/gym/members/{cid}")).json()["attendance"][
        "visits_last_30_days"
    ] == 1


# ------------------------------------------------------------------------ trainers, sessions


def _at(day_offset, hour, minute=0):
    d = _today() + timedelta(days=day_offset)
    return datetime.combine(d, time(hour, minute), tzinfo=IST).isoformat()


async def test_sessions_trainer_clash_capacity_membership_and_absence(gym):
    tid = gym.trainer["id"]
    session = (
        await gym.owner.post(
            "/crm/gym/sessions",
            json={
                "kind": "group_class",
                "title": "Morning HIIT",
                "staff_id": tid,
                "starts_at": _at(1, 7),
                "ends_at": _at(1, 8),
                "capacity": 2,
            },
        )
    ).json()
    clash = await gym.owner.post(
        "/crm/gym/sessions",
        json={
            "title": "Yoga",
            "staff_id": tid,
            "starts_at": _at(1, 7, 30),
            "ends_at": _at(1, 8, 30),
        },
    )
    assert clash.status_code == 409 and "another session" in clash.json()["detail"]

    members = [
        await _member(gym, name=f"M{i}", phone=f"98765030{i:02d}", plan=gym.monthly)
        for i in range(3)
    ]
    expired = await _member(
        gym,
        name="Old",
        phone="9876503099",
        plan=gym.monthly,
        starts=_today() - timedelta(days=60),
    )
    book = lambda m: gym.desk.post(
        f"/crm/gym/sessions/{session['id']}/bookings",
        json={"contact_id": m["contact_id"]},
    )  # noqa: E731
    first, second = await book(members[0]), await book(members[1])
    assert first.status_code == 201 and second.status_code == 201
    assert (await book(members[0])).status_code == 409  # already booked
    full = await book(members[2])
    assert full.status_code == 409 and "full" in full.json()["detail"]
    assert (await book(expired)).status_code == 409  # no active membership that day

    end_before = (
        await gym.owner.get(f"/crm/gym/memberships/{members[0]['membership_id']}")
    ).json()["ends_on"]
    absent = await gym.desk.patch(
        f"/crm/gym/bookings/{first.json()['id']}", json={"status": "absent"}
    )
    assert absent.json()["status"] == "absent"
    # An absence is not a freeze: the expiry does not move.
    assert (
        await gym.owner.get(f"/crm/gym/memberships/{members[0]['membership_id']}")
    ).json()["ends_on"] == end_before
    assert (await gym.owner.get(f"/crm/gym/members/{members[0]['contact_id']}")).json()[
        "attendance"
    ]["absences"] == 1
    # The seat is still held by an absent member's record, but a cancelled booking frees it.
    cancelled = await gym.desk.patch(
        f"/crm/gym/bookings/{second.json()['id']}", json={"status": "cancelled"}
    )
    assert cancelled.json()["status"] == "cancelled"
    assert (await book(members[2])).status_code == 201
    attended = await gym.desk.patch(
        f"/crm/gym/bookings/{(await gym.owner.get(f'/crm/gym/sessions/{session['id']}/bookings')).json()[-1]['id']}",
        json={"status": "attended"},
    )
    assert attended.json()["status"] == "attended"
    assert (
        len(
            (
                await gym.desk.get(
                    "/crm/gym/attendance/day",
                    params={"day": str(_today() + timedelta(days=0))},
                )
            ).json()["visits"]
        )
        >= 1
    )

    listed = (
        await gym.owner.get(
            "/crm/gym/sessions", params={"from": _at(0, 0), "to": _at(3, 0)}
        )
    ).json()
    assert listed[0]["trainer"] == "Ravi" and listed[0]["booked"] >= 1


async def test_two_people_cannot_both_take_the_last_seat(gym):
    session = (
        await gym.owner.post(
            "/crm/gym/sessions",
            json={
                "kind": "group_class",
                "title": "Last seat",
                "starts_at": _at(2, 18),
                "ends_at": _at(2, 19),
                "capacity": 1,
            },
        )
    ).json()
    people = [
        await _member(gym, name=f"P{i}", phone=f"98765040{i:02d}", plan=gym.monthly)
        for i in range(4)
    ]
    results = await asyncio.gather(
        *[
            gym.owner.post(
                f"/crm/gym/sessions/{session['id']}/bookings",
                json={"contact_id": p["contact_id"]},
            )
            for p in people
        ]
    )
    assert sorted(r.status_code for r in results) == [201, 409, 409, 409]


async def test_trainer_availability_follows_shifts_and_leave(gym):
    tid = gym.trainer["id"]
    weekday = _today().weekday()
    r = await gym.owner.put(
        f"/crm/staff/{tid}/shifts",
        json=[{"weekday": weekday, "start_time": "06:00:00", "end_time": "14:00:00"}],
    )
    assert r.status_code == 200
    row = next(
        t for t in (await gym.owner.get("/crm/gym/trainers")).json() if t["id"] == tid
    )
    assert row["available_today"] is True and row["shifts_today"] == [
        {"start": "06:00", "end": "14:00"}
    ]
    await _member(gym, plan=gym.monthly, assigned_trainer_id=tid)
    assert (
        next(
            t
            for t in (await gym.owner.get("/crm/gym/trainers")).json()
            if t["id"] == tid
        )["assigned_members"]
        == 1
    )
    start = datetime.combine(_today(), time(0, 0), tzinfo=IST)
    leave = await gym.owner.post(
        f"/crm/staff/{tid}/time-off",
        json={
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(days=1)).isoformat(),
            "reason": "sick",
        },
    )
    assert leave.status_code in (200, 201)
    row = next(
        t for t in (await gym.owner.get("/crm/gym/trainers")).json() if t["id"] == tid
    )
    assert row["on_leave_today"] is True and row["available_today"] is False
    # A session during leave is refused.
    clash = await gym.owner.post(
        "/crm/gym/sessions",
        json={
            "title": "Leave",
            "staff_id": tid,
            "starts_at": _at(0, 9),
            "ends_at": _at(0, 10),
        },
    )
    assert clash.status_code == 409 and "leave" in clash.json()["detail"]


async def test_bulk_trainer_assignment_needs_confirmation(gym):
    ids = [
        (await _member(gym, name=f"B{i}", phone=f"98765050{i:02d}"))["contact_id"]
        for i in range(3)
    ]
    body = {
        "contact_ids": ids,
        "action": "assign_trainer",
        "trainer_id": gym.trainer["id"],
    }
    assert (await gym.owner.post("/crm/gym/members/bulk", json=body)).status_code == 400
    done = await gym.owner.post("/crm/gym/members/bulk", json={**body, "confirm": True})
    assert done.json() == {"changed": 3}
    assert (
        await gym.desk.post("/crm/gym/members/bulk", json={**body, "confirm": True})
    ).status_code == 403
    assert all(
        i["trainer_name"] == "Ravi"
        for i in (await gym.owner.get("/crm/gym/members")).json()["items"]
    )


async def test_member_export_is_csv_safe_and_audited(gym):
    await _member(gym, name="=cmd|' /C calc'!A0", phone="9876506001")
    r = await gym.owner.get("/crm/gym/members/export")
    assert r.status_code == 200 and "'=cmd" in r.text and "\n=cmd" not in r.text
    assert (
        await gym.desk.get("/crm/gym/members/export")
    ).status_code == 200  # front desk may manage contacts
    async with db_client.async_session() as session:
        n = (
            await session.execute(
                text(
                    "SELECT count(*) FROM audit_events WHERE organization_id=:o AND action='crm.contacts_exported'"
                ),
                {"o": gym.world.org},
            )
        ).scalar_one()
    assert n >= 1


# ------------------------------------------------------------------------ dashboard, isolation


async def test_dashboard_figures_come_from_the_rows(gym):
    active = await _member(gym, name="A", phone="9876507001", plan=gym.monthly)
    await _member(
        gym,
        name="E",
        phone="9876507002",
        plan=gym.monthly,
        starts=_today() - timedelta(days=50),
    )
    await _member(
        gym,
        name="S",
        phone="9876507003",
        plan=gym.monthly,
        starts=_today() - timedelta(days=25),
    )  # ends in 4 days
    await _member(gym, name="N", phone="9876507004")  # no membership
    await gym.owner.post(
        "/crm/gym/payments",
        json={
            "contact_id": active["contact_id"],
            "membership_id": active["membership_id"],
            "amount": "400.00",
        },
    )
    await gym.desk.post(
        "/crm/gym/attendance", json={"contact_id": active["contact_id"]}
    )
    o = (await gym.owner.get("/crm/gym/overview")).json()
    assert o["active_members"] == 2  # A and S (S is expiring but still active)
    assert o["expiring_soon"] == 1 and o["expired"] == 1
    assert o["attendance_today"] == 1
    everything = (
        await gym.owner.get(
            "/crm/gym/overview", params={"from": str(_today() - timedelta(days=300))}
        )
    ).json()
    assert everything["new_members"] == 4
    assert o["pending_payments"] == 3  # all three memberships owe money
    assert o["outstanding_amount"] == "4100.00"  # 3 x 1500 - 400
    assert o["collected_in_period"] == "400.00"
    desk = (await gym.desk.get("/crm/gym/overview")).json()
    assert (
        "outstanding_amount" not in desk
        and "collected_in_period" not in desk
        and desk["active_members"] == 2
    )
    # A period in the past shows no new members.
    old = (
        await gym.owner.get(
            "/crm/gym/overview", params={"from": "2020-01-01", "to": "2020-01-31"}
        )
    ).json()
    assert old["new_members"] == 0
    assert (
        await gym.owner.get(
            "/crm/gym/overview", params={"from": "2026-02-01", "to": "2026-01-01"}
        )
    ).status_code == 400


async def test_gym_data_stays_inside_its_business(gym, api):
    m = await _member(gym, plan=gym.monthly)
    estate = api(gym.world.owner, gym.world.estate)
    # The gym module is not installed in the estate business, and the member is not there.
    assert (await estate.get("/crm/gym/members")).status_code == 404
    assert (await estate.get(f"/crm/gym/members/{m['contact_id']}")).status_code == 404
    assert (
        await estate.get(f"/crm/gym/memberships/{m['membership_id']}")
    ).status_code == 404
    # Even with the template installed there, the estate business sees none of the gym's members.
    assert (
        await estate.post(
            f"/businesses/{gym.world.estate}/template", json={"template_key": "gym"}
        )
    ).status_code == 200
    assert (await estate.get("/crm/gym/members")).json()["total"] == 0
    assert (await estate.get(f"/crm/gym/members/{m['contact_id']}")).status_code == 404
