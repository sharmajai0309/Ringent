"""Final FitZone acceptance (run id gymsim-fix): one lead becomes a member and goes through a month of the things a
gym and its phone agent do, through the real routes and the real agent operations, and every step is on the
CRM history. Telephony is simulated (a workflow run stands for the call); the OTP goes through the test sender."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from api.services import clock
from api.services.crm import verification
from api.services.workflow.tools import crm as crm_tool
from api.tests.gym_sim.fixfix import api, fx, gym  # noqa: F401
from api.tests.gym_sim.otp import enable_test_sender
from api.tests.gym_sim.test_fix_tools import OPS, agent, tool  # noqa: F401

pytestmark = pytest.mark.real_permissions
IST = ZoneInfo("Asia/Kolkata")


async def test_fitzone_acceptance(agent, monkeypatch):
    enable_test_sender(monkeypatch)
    a, owner = agent, agent.gym.owner
    run = lambda op, **args: crm_tool.run_crm_operation(
        tool(*OPS, "membership_status"), op, args, a.ctx
    )  # noqa: E731
    today = clock.today(IST)

    # 1-3 a lead, converted, with a membership
    lead = (
        await owner.post(
            "/crm/contacts",
            json={"name": "Kavya Iyer", "phone": "9876500150", "lifecycle": "lead"},
        )
    ).json()["id"]
    conv = await a.gym.desk.post(
        f"/crm/gym/members/{lead}/convert", json={"plan_id": a.gym.monthly["id"]}
    )
    assert conv.status_code == 200 and not conv.json()["already_member"]
    mid = conv.json()["membership_id"]
    # 4 attendance
    assert (
        await a.gym.desk.post("/crm/gym/attendance", json={"contact_id": lead})
    ).status_code in (200, 201)
    # 5-6 a freeze, approved, moves the expiry by its length
    before = (await owner.get(f"/crm/gym/memberships/{mid}")).json()["ends_on"]
    fr = await a.gym.manager.post(
        f"/crm/gym/memberships/{mid}/freezes",
        json={
            "starts_on": (today + timedelta(days=3)).isoformat(),
            "ends_on": (today + timedelta(days=5)).isoformat(),
            "reason": "exam",
        },
    )
    assert fr.status_code == 201, fr.text
    if fr.json()["status"] != "approved":
        assert (
            await owner.post(f"/crm/gym/freezes/{fr.json()['id']}/approve")
        ).status_code == 200
    after = (await owner.get(f"/crm/gym/memberships/{mid}")).json()["ends_on"]
    assert (datetime.fromisoformat(after) - datetime.fromisoformat(before)).days == 3

    # 7-8 public hours and prices, no verification needed
    await owner.put(
        f"/businesses/{a.fx.gym}/hours",
        json={
            "hours": {
                d: "05:00-23:00" for d in ("mon", "tue", "wed", "thu", "fri", "sat")
            }
            | {"sun": "06:00-12:00"},
            "holidays": [],
        },
    )
    info = await run("business_info", date="today")
    assert info["status"] == "ok" and info["hours"] in ("05:00-23:00", "06:00-12:00")
    assert info["plans"] == [
        {"name": "Monthly", "duration_days": 30, "price": "2000.00"}
    ]

    # 9-10 the caller (calling from Kavya's number is not proof) verifies with the code and hears her own details
    assert (await run("membership_status", contact_id=lead))["status"] == "not_verified"
    await run("send_verification_code", contact_id=lead)
    assert (
        await run(
            "verify_code",
            contact_id=lead,
            code=verification.TestOtpSender.outbox["+919876500150"],
        )
    )["status"] == "verified"
    mine = await run("membership_status", contact_id=lead)
    assert mine["plan"] == "Monthly" and mine["ends_on"] == after
    freeze = await run("freeze_status", contact_id=lead)
    assert freeze["freeze_days_used"] == 3

    # 11-12 another member's details stay closed in the same call
    other = a.members["rohan"]["contact_id"]
    assert (await run("membership_status", contact_id=other))[
        "status"
    ] == "not_verified"
    assert (await run("freeze_status", contact_id=other))["status"] == "not_verified"

    # 13 book, then reschedule
    slot = lambda h: datetime.combine(today + timedelta(days=1), time(h), tzinfo=IST)  # noqa: E731
    booked = await run(
        "book_appointment",
        contact_id=lead,
        starts_at=slot(7).isoformat(),
        staff_id=a.trainer,
    )
    assert booked["status"] == "booked"
    moved = await run(
        "reschedule_appointment",
        contact_id=lead,
        appointment_id=booked["appointment_id"],
        starts_at=slot(9).isoformat(),
        staff_id=a.trainer,
    )
    assert moved["status"] == "rescheduled"

    # 14 a complaint becomes a task
    comp = await run(
        "log_complaint",
        contact_id=lead,
        category="facility",
        description="AC in the cardio room is not working.",
    )
    assert comp["status"] == "logged"

    # 15 all of it is on the CRM history
    items = (await owner.get(f"/crm/activities?contact_id={lead}&limit=100")).json()[
        "items"
    ]
    text = " | ".join(f"{i['kind']}:{i.get('summary') or ''}" for i in items)
    for expected in ("customer", "appointment", "moved from", "Complaint (facility)"):
        assert expected.lower() in text.lower(), (expected, text)
    tasks = (await owner.get(f"/crm/tasks?contact_id={lead}")).json()["items"]
    assert any(t["title"].startswith("Complaint (facility)") for t in tasks)
    member = (await owner.get(f"/crm/gym/members/{lead}")).json()
    assert member["memberships"][0]["ends_on"] == after
    day = (await owner.get("/crm/gym/attendance/day")).json()
    assert lead in [v["contact_id"] for v in day["visits"]]
