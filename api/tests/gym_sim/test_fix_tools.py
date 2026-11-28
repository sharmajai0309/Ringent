"""The gym agent's new CRM operations (post-simulation fix): hours and prices, freeze days, own appointments
(list / reschedule / cancel) and complaints. Real operations against the database, scripted arguments."""

from datetime import datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest

from api.db import db_client
from api.services.crm import availability
from api.services.workflow.tools import crm as crm_tool
from api.tests.gym_sim.fixfix import RUN_ID, api, fx, gym  # noqa: F401
from api.tests.gym_sim.otp import enable_test_sender, verify

pytestmark = pytest.mark.real_permissions
IST = ZoneInfo("Asia/Kolkata")
OPS = [
    "send_verification_code",
    "verify_code",
    "find_customer",
    "check_availability",
    "book_appointment",
    "business_info",
    "freeze_status",
    "my_appointments",
    "reschedule_appointment",
    "cancel_appointment",
    "log_complaint",
    "create_follow_up",
]


def tool(*ops, **config):
    return SimpleNamespace(
        name="Gym CRM",
        tool_uuid="t-fix",
        definition={
            "type": "crm",
            "config": {
                "operations": list(ops or OPS),
                "appointment_minutes": 60,
                **config,
            },
        },
    )


def slot(days=1, hour=7):
    d = datetime.now(IST).date() + timedelta(days=days)
    return datetime.combine(d, time(hour), tzinfo=IST)


@pytest.fixture
async def agent(gym):
    fx = gym.fx
    shifts = [
        {"weekday": d, "start_time": "05:00:00", "end_time": "13:00:00"}
        for d in range(7)
    ]
    a = SimpleNamespace(gym=gym, fx=fx)
    a.trainer = (
        await gym.owner.post(
            "/crm/staff", json={"name": "Ravi", "job_title": "Trainer"}
        )
    ).json()["id"]
    assert (
        await gym.owner.put(f"/crm/staff/{a.trainer}/shifts", json=shifts)
    ).status_code == 200
    a.members = {}
    for key, name, phone in (
        ("priya", "Priya Sharma", "9876500101"),
        ("rohan", "Rohan Mehta", "9876500102"),
    ):
        r = await gym.owner.post(
            "/crm/gym/members",
            json={"name": name, "phone": phone, "plan_id": gym.monthly["id"]},
        )
        assert r.status_code == 201, r.text
        a.members[key] = r.json()
    wf = await db_client.create_workflow(
        f"{RUN_ID}-fx-agent", {"nodes": [], "edges": []}, fx.owner.id, fx.org
    )
    await db_client.assign_resource_to_business(type(wf), fx.org, wf.id, fx.gym)
    run = await db_client.create_workflow_run(
        f"{RUN_ID}-fx-run", wf.id, "smstest", fx.owner.id, organization_id=fx.org
    )
    a.ctx = crm_tool.call_context(
        fx.org,
        run.id,
        {
            "provider": "twilio",
            "direction": "inbound",
            "caller_number": "+919876500101",
        },
    )
    with patch.object(availability, "organization_tz", AsyncMock(return_value=IST)):
        yield a


@pytest.fixture(autouse=True)
def _otp(monkeypatch):
    enable_test_sender(monkeypatch)


PHONES = {"priya": "+919876500101", "rohan": "+919876500102"}


async def verified(a, who):
    await verify(tool(), a.ctx, a.members[who]["contact_id"], PHONES[who])


async def run(a, op, **args):
    return await crm_tool.run_crm_operation(tool(), op, args, a.ctx)


def cid(a, who):
    return a.members[who]["contact_id"]


# ------------------------------------------------------------------ hours and prices


async def test_business_info_reads_the_business_settings_and_never_invents(agent):
    a = agent
    unset = await run(a, "business_info", date="today")
    assert unset["status"] == "hours_not_set" and unset["hours"] is None
    assert [(p["name"], p["price"]) for p in unset["plans"]] == [
        ("Monthly", "2000.00")
    ]  # prices are the real plan prices

    hours = {
        "mon": "05:00-23:00",
        "tue": "05:00-23:00",
        "wed": "05:00-23:00",
        "thu": "05:00-23:00",
        "fri": "05:00-23:00",
        "sat": "05:00-23:00",
        "sun": "06:00-12:00",
    }
    day = slot(3).date()
    holiday = slot(4).date()
    r = await a.gym.owner.patch(
        f"/businesses/{a.fx.gym}",
        json={
            "hours": hours,
            "holidays": [{"day": holiday.isoformat(), "note": "Diwali"}],
        },
    )
    assert r.status_code == 200, r.text
    sunday = next(slot(i).date() for i in range(1, 8) if slot(i).date().weekday() == 6)
    got = await run(a, "business_info", date=sunday.isoformat())
    assert (
        got["status"] == "ok"
        and got["hours"] == "06:00-12:00"
        and "Sunday" in got["date"]
    )
    other = next(
        d
        for d in (slot(i).date() for i in range(1, 8))
        if d.weekday() == 1 and d != holiday
    )
    assert (await run(a, "business_info", date=other.isoformat()))[
        "hours"
    ] == "05:00-23:00"
    closed = await run(a, "business_info", date=holiday.isoformat())
    assert closed["hours"] == "closed" and closed["holiday"] == "Diwali"
    del day

    # a price change shows up at once; a plan taken off sale disappears
    await a.gym.owner.patch(
        f"/crm/gym/plans/{a.gym.monthly['id']}", json={"price": "2200.00"}
    )
    assert (await run(a, "business_info"))["plans"][0]["price"] == "2200.00"
    await a.gym.owner.patch(
        f"/crm/gym/plans/{a.gym.monthly['id']}", json={"active": False}
    )
    assert (await run(a, "business_info"))["plans"] == []


async def test_business_hours_are_validated_and_owner_only(agent):
    a = agent
    bad = await a.gym.owner.patch(
        f"/businesses/{a.fx.gym}", json={"hours": {"mon": "9 to 5"}}
    )
    assert bad.status_code == 422
    assert (
        await a.gym.owner.patch(
            f"/businesses/{a.fx.gym}", json={"hours": {"funday": "05:00-06:00"}}
        )
    ).status_code == 422
    assert (
        await a.gym.desk.patch(
            f"/businesses/{a.fx.gym}", json={"hours": {"mon": "closed"}}
        )
    ).status_code == 403


async def test_business_info_stays_inside_its_business(agent):
    a = agent
    await a.gym.owner.patch(
        f"/businesses/{a.fx.gym}", json={"hours": {"mon": "05:00-23:00"}}
    )
    # the estate business has no plans and no hours, and the gym's are not shown there
    est_wf = await db_client.create_workflow(
        f"{RUN_ID}-fx-est", {"nodes": [], "edges": []}, a.fx.owner.id, a.fx.org
    )
    await db_client.assign_resource_to_business(
        type(est_wf), a.fx.org, est_wf.id, a.fx.estate
    )
    est_run = await db_client.create_workflow_run(
        f"{RUN_ID}-fx-estrun",
        est_wf.id,
        "smstest",
        a.fx.owner.id,
        organization_id=a.fx.org,
    )
    ctx = crm_tool.call_context(a.fx.org, est_run.id, {})
    got = await crm_tool.run_crm_operation(
        tool(), "business_info", {"date": "today"}, ctx
    )
    assert got["plans"] == [] and got["hours"] is None


# ------------------------------------------------------------------ freeze days


async def test_freeze_status_needs_a_verified_code_and_shows_only_own_numbers(agent):
    a = agent
    priya = cid(a, "priya")
    for name in ("", "Priya", "Rohan Mehta"):
        r = await run(a, "freeze_status", contact_id=priya, name_on_record=name)
        assert r["status"] == "not_verified" and "freeze" not in str(r).replace(
            "freeze (", ""
        )
    await verified(a, "priya")  # a one-time code, not the name, opens it
    ok = await run(a, "freeze_status", contact_id=priya)
    assert (
        ok["status"] == "ok"
        and ok["freeze_days_allowed"] == 10
        and ok["freeze_days_used"] == 0
        and ok["freeze_days_left"] == 10
    )

    mid = a.members["priya"]["membership_id"]
    start = (datetime.now(IST).date() + timedelta(days=2)).isoformat()
    end = (datetime.now(IST).date() + timedelta(days=5)).isoformat()
    r = await a.gym.manager.post(
        f"/crm/gym/memberships/{mid}/freezes",
        json={"starts_on": start, "ends_on": end, "reason": "travel"},
    )
    assert r.status_code == 201, r.text
    after = await run(
        a, "freeze_status", contact_id=priya, name_on_record="Priya Sharma"
    )
    assert (after["freeze_days_used"], after["freeze_days_left"]) == (4, 6)
    # another member's numbers do not come back for Priya's name
    assert (
        await run(
            a,
            "freeze_status",
            contact_id=cid(a, "rohan"),
            name_on_record="Priya Sharma",
        )
    )["status"] == "not_verified"


# ------------------------------------------------------------------ appointments


async def _book(a, who, when):
    r = await run(
        a,
        "book_appointment",
        contact_id=cid(a, who),
        starts_at=when.isoformat(),
        staff_id=a.trainer,
    )
    assert r["status"] == "booked", r
    return r["appointment_id"]


async def test_own_appointments_reschedule_and_cancel(agent):
    a = agent
    priya = cid(a, "priya")
    first = await _book(a, "priya", slot(1, 7))
    other = await _book(a, "rohan", slot(1, 9))
    assert (await run(a, "my_appointments", contact_id=priya))[
        "status"
    ] == "not_verified"
    await verified(a, "priya")

    listed = await run(
        a, "my_appointments", contact_id=priya, name_on_record="Priya Sharma"
    )
    assert [x["appointment_id"] for x in listed["appointments"]] == [
        first
    ]  # not Rohan's

    # a taken slot is refused and nothing moves
    clash = await run(
        a,
        "reschedule_appointment",
        contact_id=priya,
        name_on_record="Priya Sharma",
        appointment_id=first,
        starts_at=slot(1, 9).isoformat(),
        staff_id=a.trainer,
    )
    assert clash["status"] == "error" and "rescheduled" not in str(clash)
    # outside the trainer's shift
    late = await run(
        a,
        "reschedule_appointment",
        contact_id=priya,
        name_on_record="Priya Sharma",
        appointment_id=first,
        starts_at=slot(1, 18).isoformat(),
        staff_id=a.trainer,
    )
    assert late["status"] == "error"
    still = await run(
        a, "my_appointments", contact_id=priya, name_on_record="Priya Sharma"
    )
    assert still["appointments"][0]["starts_at"].startswith(
        slot(1, 7).date().isoformat() + "T07:00"
    )

    moved = await run(
        a,
        "reschedule_appointment",
        contact_id=priya,
        name_on_record="Priya Sharma",
        appointment_id=first,
        starts_at=slot(1, 11).isoformat(),
        staff_id=a.trainer,
    )
    assert moved["status"] == "rescheduled" and "T11:00" in moved["starts_at"]
    acts = (await a.gym.owner.get(f"/crm/activities?contact_id={priya}")).json()[
        "items"
    ]
    assert any("moved from" in (x["summary"] or "") for x in acts)  # history kept
    # the freed 07:00 slot can be booked again; the 11:00 one cannot
    assert (
        await run(
            a,
            "book_appointment",
            contact_id=cid(a, "rohan"),
            starts_at=slot(1, 7).isoformat(),
            staff_id=a.trainer,
        )
    )["status"] == "booked"
    assert (
        await run(
            a,
            "book_appointment",
            contact_id=cid(a, "rohan"),
            starts_at=slot(1, 11).isoformat(),
            staff_id=a.trainer,
        )
    )["status"] == "error"

    # someone else's appointment id reads as missing, and changes nothing
    steal = await run(
        a,
        "cancel_appointment",
        contact_id=priya,
        name_on_record="Priya Sharma",
        appointment_id=other,
    )
    assert steal["status"] == "error"
    steal2 = await run(
        a,
        "reschedule_appointment",
        contact_id=priya,
        name_on_record="Priya Sharma",
        appointment_id=other,
        starts_at=slot(2, 7).isoformat(),
        staff_id=a.trainer,
    )
    assert steal2["status"] == "error"
    # Priya's verification does not open Rohan's appointments
    assert (await run(a, "my_appointments", contact_id=cid(a, "rohan")))[
        "status"
    ] == "not_verified"
    await verified(a, "rohan")
    rohan = await run(a, "my_appointments", contact_id=cid(a, "rohan"))
    assert other in [x["appointment_id"] for x in rohan["appointments"]]

    # cancel (verified) works, twice is harmless
    assert (
        await run(
            a,
            "cancel_appointment",
            contact_id=priya,
            name_on_record="Priya Sharma",
            appointment_id=first,
        )
    )["status"] == "cancelled"
    assert (
        await run(
            a,
            "cancel_appointment",
            contact_id=priya,
            name_on_record="Priya Sharma",
            appointment_id=first,
        )
    )["status"] == "cancelled"
    assert (
        await run(a, "my_appointments", contact_id=priya, name_on_record="Priya Sharma")
    )["appointments"] == []
    # the cancelled 11:00 slot is free again
    assert (
        await run(
            a,
            "book_appointment",
            contact_id=cid(a, "rohan"),
            starts_at=slot(1, 11).isoformat(),
            staff_id=a.trainer,
        )
    )["status"] == "booked"


# ------------------------------------------------------------------ complaints


async def test_a_complaint_becomes_one_task_and_one_history_entry(agent):
    a = agent
    priya = cid(a, "priya")
    r = await run(
        a,
        "log_complaint",
        contact_id=priya,
        category="trainer",
        description="Trainer was 30 minutes late twice.",
    )
    assert r["status"] == "logged" and r["task_id"] and r["activity_id"]
    again = await run(
        a,
        "log_complaint",
        contact_id=priya,
        category="trainer",
        description="Trainer was 30 minutes late twice.",
    )
    assert again["task_id"] == r["task_id"]
    tasks = (await a.gym.owner.get(f"/crm/tasks?contact_id={priya}")).json()["items"]
    assert [t["title"] for t in tasks if t["title"].startswith("Complaint")] == [
        "Complaint (trainer): Trainer was 30 minutes late twice."
    ]
    assert "resolved" not in str(r).lower()  # nothing claims it is fixed
    assert (
        await run(
            a, "log_complaint", contact_id=priya, category="weather", description="x"
        )
    )["status"] == "error"
    assert (
        await run(
            a, "log_complaint", contact_id=priya, category="billing", description="  "
        )
    )["status"] == "error"
    # an id from another business is not reachable
    estate_lead = (
        await a.gym.api(a.fx.owner, a.fx.estate).post(
            "/crm/contacts", json={"name": "Buyer", "phone": "9876500199"}
        )
    ).json()["id"]
    assert (
        await run(
            a,
            "log_complaint",
            contact_id=estate_lead,
            category="other",
            description="x",
        )
    )["status"] == "error"


def test_new_operations_are_offered_only_when_enabled():
    names = [
        f["operation"]
        for f in crm_tool.crm_function_definitions(
            tool("business_info", "log_complaint")
        )
    ]
    assert names == ["business_info", "log_complaint"]
