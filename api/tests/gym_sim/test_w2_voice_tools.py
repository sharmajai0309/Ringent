"""W2: voice-agent scenarios A-J for FitZone through the real CRM tool (workflow/tools/crm.py)
on the local test database. Scripted tool calls (no LLM), real DB effects asserted.

GAPS found (each documented by a passing test below):
 - GAP A/B: no tool answers opening hours / prices / trainer lists (only the knowledge base can).
 - GAP F: no freeze-days lookup or freeze request operation; membership_status omits freezes.
 - GAP G: no reschedule/cancel appointment operation.
 - GAP J: no complaint/support task type; create_follow_up is the nearest fit (plain task).
"""

import uuid
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text

from api.app import app
from api.db import db_client
from api.db.models import AuditEventModel
from api.services.auth.depends import get_user
from api.services.crm import availability
from api.services.workflow.tools import crm as crm_tool
from api.tests.gym_sim.common import RUN_ID, guard
from api.tests.gym_sim.otp import enable_test_sender, verify

pytestmark = pytest.mark.real_permissions
IST = ZoneInfo("Asia/Kolkata")
OPS = (
    "send_verification_code",
    "verify_code",
    "find_customer",
    "create_lead",
    "update_lead_status",
    "log_activity",
    "create_follow_up",
    "check_availability",
    "book_appointment",
    "membership_status",
)
TABLES = (
    "gym_session_bookings",
    "gym_sessions",
    "gym_payments",
    "gym_membership_events",
    "gym_membership_freezes",
    "gym_member_profiles",
    "gym_attendance",
    "gym_memberships",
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
)
CALLER = "+919876501001"  # Priya's number


def _tool(*ops, **config):
    return SimpleNamespace(
        name="Gym CRM",
        tool_uuid="t-w2",
        definition={
            "type": "crm",
            "config": {
                "operations": list(ops or OPS),
                "appointment_kind": "trial",
                "appointment_minutes": 60,
                **config,
            },
        },
    )


def _day(days=1, hour=7):
    d = datetime.now(IST).date() + timedelta(days=days)
    return datetime.combine(d, time(hour), tzinfo=IST)


async def _user(tag, org_id, role):
    pid = f"{RUN_ID}-w2-u-{tag}"
    user, _ = await db_client.get_or_create_user_by_provider_id(pid)
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=pid,
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


@pytest.fixture
async def w(setup_test_database):
    guard()
    tag = uuid.uuid4().hex[:6]
    boss, _ = await db_client.get_or_create_user_by_provider_id(
        f"{RUN_ID}-w2-boss{tag}"
    )
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{RUN_ID}-w2-a{tag}", boss.id
    )
    boss2, _ = await db_client.get_or_create_user_by_provider_id(
        f"{RUN_ID}-w2-boss2{tag}"
    )
    org2, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{RUN_ID}-w2-b{tag}", boss2.id
    )
    s = SimpleNamespace(org=org.id, org2=org2.id)
    s.owner = await _user(f"o{tag}", org.id, "owner")
    s.owner2 = await _user(f"p{tag}", org2.id, "owner")
    s.fit = (
        await db_client.create_business_workspace(org.id, "FitZone", user_id=s.owner.id)
    ).id
    s.estate = (
        await db_client.create_business_workspace(
            org.id, "Prime Estate", user_id=s.owner.id
        )
    ).id
    s.biz2 = (
        await db_client.create_business_workspace(
            org2.id, "Other Gym", user_id=s.owner2.id
        )
    ).id
    clients = {}

    def api(user, business=None):
        app.dependency_overrides[get_user] = lambda: user
        clients.setdefault(
            "c",
            AsyncClient(transport=ASGITransport(app=app), base_url="http://t/api/v1"),
        )
        clients["c"].headers.pop("X-Business-Id", None)
        if business:
            clients["c"].headers["X-Business-Id"] = str(business)
        return clients["c"]

    s.api = api
    fit, est = api(s.owner, s.fit), None
    assert (await fit.post("/crm/templates/gym/install")).status_code == 200
    est = api(s.owner, s.estate)
    assert (await est.post("/crm/templates/real_estate/install")).status_code == 200
    assert (
        await api(s.owner2, s.biz2).post("/crm/templates/gym/install")
    ).status_code == 200
    fit = api(s.owner, s.fit)
    trainer = (
        await fit.post("/crm/staff", json={"name": "Kiran", "job_title": "Trainer"})
    ).json()
    shifts = [
        {"weekday": d, "start_time": "05:00:00", "end_time": "13:00:00"}
        for d in range(7)
    ]
    assert (
        await fit.put(f"/crm/staff/{trainer['id']}/shifts", json=shifts)
    ).status_code == 200
    s.trainer = trainer["id"]
    plan = (
        await fit.post(
            "/crm/gym/plans",
            json={"name": "Quarterly", "duration_days": 90, "price": "4000.00"},
        )
    ).json()
    s.members = {}
    for key, name, phone in (
        ("priya", "Priya Sharma", "9876501001"),
        ("rohan", "Rohan Mehta", "9876501002"),
    ):
        c = (
            await fit.post("/crm/contacts", json={"name": name, "phone": phone})
        ).json()
        r = await fit.post(
            "/crm/gym/memberships",
            json={
                "contact_id": c["id"],
                "plan_id": plan["id"],
                "starts_on": (date.today() - timedelta(days=10)).isoformat(),
                "payment_status": "paid",
            },
        )
        assert r.status_code == 200, r.text
        s.members[key] = c["id"]
    # An estate lead in the SAME organization (other business).
    s.estate_lead = (
        await api(s.owner, s.estate).post(
            "/crm/contacts", json={"name": "Estate Buyer", "phone": "9876501099"}
        )
    ).json()["id"]

    async def mkrun(biz, org_id, owner, name):
        wf = await db_client.create_workflow(
            f"{RUN_ID}-w2-{name}", {"nodes": [], "edges": []}, owner.id, org_id
        )
        await db_client.assign_resource_to_business(type(wf), org_id, wf.id, biz)
        run = await db_client.create_workflow_run(
            f"{RUN_ID}-w2-{name}-run",
            wf.id,
            "smstest",
            owner.id,
            organization_id=org_id,
        )
        return run.id

    s.run_fit = await mkrun(s.fit, org.id, s.owner, "fit")
    s.run_estate = await mkrun(s.estate, org.id, s.owner, "est")
    s.run_other = await mkrun(s.biz2, org2.id, s.owner2, "oth")

    def ctx(run, phone=CALLER, org_id=None):
        return crm_tool.call_context(
            org_id or org.id,
            run,
            {"provider": "twilio", "direction": "inbound", "caller_number": phone}
            if phone
            else {},
        )

    s.ctx = ctx
    with patch.object(availability, "organization_tz", AsyncMock(return_value=IST)):
        yield s
    app.dependency_overrides.pop(get_user, None)
    if "c" in clients:
        await clients["c"].aclose()
    ids = [org.id, org2.id]
    async with db_client.async_session() as session:
        from api.db.business_context import unscoped

        with unscoped():
            for t in TABLES:
                await session.execute(
                    text(f"DELETE FROM {t} WHERE organization_id = ANY(:i)"), {"i": ids}
                )
            await session.execute(
                text(
                    "DELETE FROM workflow_runs WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
                ),
                {"i": ids},
            )
            await session.execute(
                text(
                    "UPDATE workflows SET released_definition_id=NULL WHERE organization_id = ANY(:i)"
                ),
                {"i": ids},
            )
            await session.execute(
                text(
                    "DELETE FROM workflow_definitions WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
                ),
                {"i": ids},
            )
            await session.execute(
                text("DELETE FROM workflows WHERE organization_id = ANY(:i)"),
                {"i": ids},
            )
            for t in ("business_workspace_members", "business_workspaces"):
                await session.execute(
                    text(f"DELETE FROM {t} WHERE organization_id = ANY(:i)"), {"i": ids}
                )
            await session.execute(
                delete(AuditEventModel).where(AuditEventModel.organization_id.in_(ids))
            )
            await session.commit()


run = crm_tool.run_crm_operation


async def _activities(w, contact_id):
    async with db_client.async_session() as s:
        from api.db.business_context import unscoped

        with unscoped():
            rows = (
                await s.execute(
                    text(
                        "SELECT contact_id, business_id, kind AS type, summary || ' ' || coalesce(body, '') AS body FROM crm_activities "
                        "WHERE organization_id=:o AND contact_id=:c"
                    ),
                    {"o": w.org, "c": contact_id},
                )
            ).all()
    return rows


async def _count(w, table, **where):
    cond = " AND ".join(f"{k}=:{k}" for k in where)
    async with db_client.async_session() as s:
        from api.db.business_context import unscoped

        with unscoped():
            return (
                await s.execute(
                    text(
                        f"SELECT count(*) FROM {table} WHERE organization_id=:o"
                        + (f" AND {cond}" if cond else "")
                    ),
                    {"o": w.org, **where},
                )
            ).scalar()


# ---------------------------------------------------------------- A/B hours, prices
async def test_AB_hours_and_prices_gap(w):
    """WAS A GAP, now closed by business_info; check_availability itself still returns no hours/prices.
    The nearest, check_availability, returns only free trainer slots with no hours/prices."""
    # closed by the post-simulation fix: business_info (see test_fix_tools.py); the old ops still expose no prices
    assert "business_info" in crm_tool._RUNNERS
    r = await run(
        _tool(),
        "check_availability",
        {"date": _day().date().isoformat()},
        w.ctx(w.run_fit),
    )
    assert r["status"] == "ok" and set(r) == {
        "status",
        "today",
        "searched_from",
        "timezone",
        "slots",
    }
    assert "4000" not in str(r)  # plan price not exposed


# ---------------------------------------------------------------- C new customer
async def test_C_new_customer_lead_no_duplicate(w):
    newcall = w.ctx(w.run_fit, "+919876501555")
    assert (await run(_tool(), "find_customer", {}, newcall))["status"] == "not_found"
    a = await run(
        _tool(),
        "create_lead",
        {"name": "Neha Verma", "interest": "weight loss"},
        newcall,
    )
    assert a["status"] == "created"
    b = await run(
        _tool(),
        "create_lead",
        {"name": "Neha Verma", "interest": "weight loss"},
        newcall,
    )
    assert b["status"] == "already_exists" and b["contact_id"] == a["contact_id"]
    assert (
        await _count(w, "crm_contacts", phone_normalized="9876501555") == 1
        or await _count(w, "crm_contacts", name="Neha Verma") == 1
    )
    async with db_client.async_session() as s:
        from api.db.business_context import unscoped

        with unscoped():
            row = (
                await s.execute(
                    text(
                        "SELECT business_id, interest, created_via FROM crm_contacts WHERE id=:i"
                    ),
                    {"i": a["contact_id"]},
                )
            ).one()
    assert row.business_id == w.fit and row.interest == "weight loss"
    acts = await _activities(w, a["contact_id"])
    assert acts and all(x.business_id == w.fit for x in acts)
    # the lead is moved forward by the agent and the stage really changes
    assert (
        await run(
            _tool(),
            "update_lead_status",
            {"contact_id": a["contact_id"], "stage": "trial booked"},
            newcall,
        )
    )["status"] == "updated"
    got = await run(_tool(), "find_customer", {}, newcall)
    assert got["stage"].lower() == "trial booked"


# ---------------------------------------------------------------- D trial booking
async def test_D_trial_booking_valid_then_occupied_refused(w):
    lead = await run(
        _tool(), "create_lead", {"name": "Amit Rao"}, w.ctx(w.run_fit, "+919876501600")
    )
    other = await run(
        _tool(), "create_lead", {"name": "Sonia Das"}, w.ctx(w.run_fit, "+919876501601")
    )
    day = _day().date().isoformat()
    slots = (await run(_tool(), "check_availability", {"date": day}, w.ctx(w.run_fit)))[
        "slots"
    ]
    assert slots
    slot = slots[0]
    book = {
        "contact_id": lead["contact_id"],
        "starts_at": slot["starts_at"],
        "staff_id": slot["staff_id"],
    }
    ok = await run(_tool(), "book_appointment", book, w.ctx(w.run_fit))
    assert ok["status"] == "booked"
    assert (
        await _count(
            w, "crm_appointments", status="booked", contact_id=lead["contact_id"]
        )
        == 1
    )
    # retry of the same booking: same row, no second booking
    again = await run(_tool(), "book_appointment", book, w.ctx(w.run_fit))
    assert again["appointment_id"] == ok["appointment_id"]
    assert await _count(w, "crm_appointments", contact_id=lead["contact_id"]) == 1
    # another person asks for the occupied slot: refused, nothing written, no 'booked'
    clash = await run(
        _tool(),
        "book_appointment",
        {**book, "contact_id": other["contact_id"]},
        w.ctx(w.run_fit),
    )
    assert clash["status"] == "error" and clash.get("status") != "booked"
    assert await _count(w, "crm_appointments", contact_id=other["contact_id"]) == 0
    # the occupied slot is no longer offered
    after = (await run(_tool(), "check_availability", {"date": day}, w.ctx(w.run_fit)))[
        "slots"
    ]
    assert slot["starts_at"] not in [x["starts_at"] for x in after]
    # outside the trainer's shift (15:00) and in the past are refused
    late = await run(
        _tool(),
        "book_appointment",
        {
            "contact_id": other["contact_id"],
            "starts_at": _day(hour=15).isoformat(),
            "staff_id": w.trainer,
        },
        w.ctx(w.run_fit),
    )
    assert late["status"] == "error"
    past = await run(
        _tool(),
        "book_appointment",
        {
            "contact_id": other["contact_id"],
            "starts_at": _day(days=-1).isoformat(),
            "staff_id": w.trainer,
        },
        w.ctx(w.run_fit),
    )
    assert past["status"] == "error"
    assert await _count(w, "crm_appointments", contact_id=other["contact_id"]) == 0
    # appointment activity landed on the right contact and business
    acts = await _activities(w, lead["contact_id"])
    assert any(a.type == "appointment" and a.business_id == w.fit for a in acts)


@pytest.fixture(autouse=True)
def _otp(monkeypatch):
    enable_test_sender(monkeypatch)


# ---------------------------------------------------------------- E verified membership
async def test_E_membership_needs_verified_name_not_caller_id(w):
    # caller id matches Priya's record -> find_customer identifies her but is NOT proof
    found = await run(_tool(), "find_customer", {}, w.ctx(w.run_fit))
    assert found["status"] == "found" and found["contact_id"] == w.members["priya"]
    assert "ends_on" not in found and "plan" not in found
    pid = w.members["priya"]
    for wrong in ("", "Priya", "Sharma", "Rohan Mehta", "Rohan Priya"):
        r = await run(
            _tool(),
            "membership_status",
            {"contact_id": pid, "name_on_record": wrong},
            w.ctx(w.run_fit),
        )
        assert (
            r["status"] == "not_verified" and "ends_on" not in r and "plan" not in r
        ), wrong
    # no name argument at all
    r = await run(_tool(), "membership_status", {"contact_id": pid}, w.ctx(w.run_fit))
    assert r["status"] == "not_verified"
    # the right full name is not enough either (updated after the OTP fix)
    r = await run(
        _tool(),
        "membership_status",
        {"contact_id": pid, "name_on_record": "priya sharma"},
        w.ctx(w.run_fit),
    )
    assert r["status"] == "not_verified"
    ctx = w.ctx(w.run_fit)
    await verify(_tool(), ctx, pid, "+919876501001")
    ok = await run(_tool(), "membership_status", {"contact_id": pid}, ctx)
    assert ok["status"] == "active" and ok["plan"] == "Quarterly"
    assert (
        ok["ends_on"]
        == (date.today() - timedelta(days=10) + timedelta(days=89)).isoformat()
    )
    assert ok["days_left"] == 79 and "price" not in str(ok) and "4000" not in str(ok)


# ---------------------------------------------------------------- F freeze (gap)
async def test_F_freeze_days_gap(w):
    """GAP: no operation looks up or requests membership freeze days. membership_status
    returns only status/plan/ends_on/days_left, so the agent cannot answer 'how many freeze days do I have'.
    Freezes exist in the data model/routes (gym_freezes) but are not offered to the agent."""
    assert (
        "freeze_status" in crm_tool._RUNNERS
    )  # closed by the post-simulation fix (test_fix_tools.py)
    ctx = w.ctx(w.run_fit)
    await verify(_tool(), ctx, w.members["priya"], "+919876501001")
    ok = await run(
        _tool(), "membership_status", {"contact_id": w.members["priya"]}, ctx
    )
    assert set(ok) == {"status", "plan", "ends_on", "days_left"}
    assert (await run(_tool(), "freeze_membership", {}, w.ctx(w.run_fit)))[
        "status"
    ] == "error"
    # fallback that exists today: a follow-up task so the team handles the freeze
    t = await run(
        _tool(),
        "create_follow_up",
        {"contact_id": w.members["priya"], "what": "Member asks to freeze 7 days"},
        w.ctx(w.run_fit),
    )
    assert t["status"] == "created"


# ---------------------------------------------------------------- G reschedule (gap)
async def test_G_reschedule_gap(w):
    """GAP: no reschedule/cancel appointment operation; the agent can only book a new slot
    (leaving the old one booked) or ask for a follow-up."""
    assert {"reschedule_appointment", "cancel_appointment"} <= set(
        crm_tool._RUNNERS
    )  # closed by the fix
    for op in ("reschedule_appointment", "cancel_appointment"):
        assert (await run(_tool(), op, {"appointment_id": 1}, w.ctx(w.run_fit)))[
            "status"
        ] == "error"
    lead = await run(
        _tool(), "create_lead", {"name": "Dev Patel"}, w.ctx(w.run_fit, "+919876501700")
    )
    slots = (
        await run(
            _tool(),
            "check_availability",
            {"date": _day().date().isoformat()},
            w.ctx(w.run_fit),
        )
    )["slots"]
    for sl in (slots[0], slots[-1]):
        await run(
            _tool(),
            "book_appointment",
            {
                "contact_id": lead["contact_id"],
                "starts_at": sl["starts_at"],
                "staff_id": sl["staff_id"],
            },
            w.ctx(w.run_fit),
        )
    # consequence of the gap: a "reschedule" via book twice leaves BOTH booked
    assert (
        await _count(
            w, "crm_appointments", status="booked", contact_id=lead["contact_id"]
        )
        == 2
    )


# ---------------------------------------------------------------- H unverified asks another member
async def test_H_unverified_caller_cannot_get_another_members_details(w):
    # Caller is Priya's number; asks about Rohan by contact_id. Priya's own name must not unlock Rohan.
    rohan = w.members["rohan"]
    for said in ("Priya Sharma", "Rohan", "", "Mehta"):
        r = await run(
            _tool(),
            "membership_status",
            {"contact_id": rohan, "name_on_record": said},
            w.ctx(w.run_fit),
        )
        assert r["status"] == "not_verified", said
        blob = str(r)
        assert (
            "Quarterly" not in blob
            and "ends_on" not in blob
            and "days_left" not in blob
            and "Rohan" not in blob
        )
    # an unknown number can't be looked up as someone else via find_customer either
    r = await run(_tool(), "find_customer", {}, w.ctx(w.run_fit, "+919876509999"))
    assert r["status"] == "not_found" and "contact_id" not in r
    # a caller-supplied phone arg is accepted by design for web callers: documents the surface
    r = await run(_tool(), "find_customer", {"phone": "9876501002"}, w.ctx(w.run_fit))
    assert r["status"] == "found" and set(r) <= {
        "status",
        "contact_id",
        "name",
        "is",
        "stage",
        "interest",
        "stages",
    }
    # ... but even then details need the name
    assert (
        await run(
            _tool(),
            "membership_status",
            {"contact_id": r["contact_id"], "name_on_record": ""},
            w.ctx(w.run_fit),
        )
    )["status"] == "not_verified"


# ---------------------------------------------------------------- I missing info
async def test_I_missing_info_is_refused_without_writes(w):
    before = await _count(w, "crm_contacts")
    c = w.ctx(w.run_fit, "+919876501800")
    assert (await run(_tool(), "create_lead", {"interest": "yoga"}, c))[
        "status"
    ] == "error"
    assert (await run(_tool(), "create_lead", {"name": "   "}, c))["status"] == "error"
    assert await _count(w, "crm_contacts") == before
    nophone = w.ctx(w.run_fit, None)
    assert (await run(_tool(), "find_customer", {}, nophone))["status"] == "need_phone"
    cid = w.members["priya"]
    assert (await run(_tool(), "log_activity", {"contact_id": cid, "summary": ""}, c))[
        "status"
    ] == "error"
    assert (await run(_tool(), "create_follow_up", {"contact_id": cid, "what": ""}, c))[
        "status"
    ] == "error"
    assert (
        await run(
            _tool(), "update_lead_status", {"contact_id": cid, "stage": "nonsense"}, c
        )
    )["status"] == "error"
    assert (await run(_tool(), "book_appointment", {"contact_id": cid}, c))[
        "status"
    ] == "error"
    assert (await run(_tool(), "check_availability", {"date": "not-a-date"}, c))[
        "status"
    ] == "error"
    assert (await run(_tool(), "log_activity", {"summary": "x"}, c))[
        "status"
    ] == "error"
    assert (
        await _count(w, "crm_tasks") == 0 and await _count(w, "crm_appointments") == 0
    )


# ---------------------------------------------------------------- J complaint
async def test_J_complaint_becomes_follow_up_task_and_activity(w):
    """GAP: no complaint/support type or priority; create_follow_up (a normal task) is the closest fit."""
    cid = w.members["priya"]
    c = w.ctx(w.run_fit)
    log = await run(
        _tool(),
        "log_activity",
        {"contact_id": cid, "summary": "Complaint: treadmill 3 broken for a week."},
        c,
    )
    assert log["status"] == "saved"
    t = await run(
        _tool(),
        "create_follow_up",
        {"contact_id": cid, "what": "Complaint: treadmill 3 broken, call back"},
        c,
    )
    t2 = await run(
        _tool(),
        "create_follow_up",
        {"contact_id": cid, "what": "complaint: treadmill 3 broken, call back"},
        c,
    )
    assert t["status"] == "created" and t2["task_id"] == t["task_id"]
    async with db_client.async_session() as s:
        from api.db.business_context import unscoped

        with unscoped():
            row = (
                await s.execute(
                    text(
                        "SELECT title, contact_id, business_id, due_at FROM crm_tasks WHERE id=:i"
                    ),
                    {"i": t["task_id"]},
                )
            ).one()
    assert (
        row.contact_id == cid
        and row.business_id == w.fit
        and "treadmill" in row.title
        and row.due_at is not None
    )
    acts = await _activities(w, cid)
    assert any("treadmill" in (a.body or "") and a.business_id == w.fit for a in acts)
    assert (
        "log_complaint" in crm_tool._RUNNERS
    )  # closed by the post-simulation fix (test_fix_tools.py)


# ---------------------------------------------------------------- isolation
async def test_agent_cannot_reach_other_business_or_org(w):
    est_lead, fitp = w.estate_lead, w.members["priya"]
    pre_est = await _activities(w, est_lead)
    # FitZone agent (same org) names the Prime Estate contact by id: invisible, nothing written.
    for op, args in (
        ("log_activity", {"contact_id": est_lead, "summary": "injected"}),
        ("create_follow_up", {"contact_id": est_lead, "what": "injected"}),
        ("update_lead_status", {"contact_id": est_lead, "stage": "trial booked"}),
        (
            "membership_status",
            {"contact_id": est_lead, "name_on_record": "Estate Buyer"},
        ),
        (
            "book_appointment",
            {
                "contact_id": est_lead,
                "starts_at": _day().isoformat(),
                "staff_id": w.trainer,
            },
        ),
    ):
        r = await run(_tool(), op, args, w.ctx(w.run_fit))
        assert r["status"] in ("error", "not_verified"), (op, r)
    assert await _activities(w, est_lead) == pre_est
    assert await _count(w, "crm_tasks", contact_id=est_lead) == 0
    assert await _count(w, "crm_appointments", contact_id=est_lead) == 0
    # and the reverse: the estate agent cannot see FitZone members
    r = await run(
        _tool(),
        "log_activity",
        {"contact_id": fitp, "summary": "x"},
        w.ctx(w.run_estate),
    )
    assert r["status"] == "error"
    r = await run(
        _tool(), "find_customer", {"phone": "9876501001"}, w.ctx(w.run_estate)
    )
    assert r["status"] == "not_found"
    # another org's agent cannot touch this org's rows even with its id
    other = w.ctx(w.run_other, org_id=w.org2)
    for op, args in (
        ("log_activity", {"contact_id": fitp, "summary": "x"}),
        ("membership_status", {"contact_id": fitp, "name_on_record": "Priya Sharma"}),
        ("create_follow_up", {"contact_id": fitp, "what": "x"}),
    ):
        assert (await run(_tool(), op, args, other))["status"] in (
            "error",
            "not_verified",
        ), op
    assert (await run(_tool(), "find_customer", {"phone": "9876501001"}, other))[
        "status"
    ] == "not_found"
    # forged scoping arguments are dropped, not honoured
    r = await run(
        _tool(),
        "create_lead",
        {
            "name": "Forger",
            "organization_id": w.org2,
            "business_id": w.estate,
            "workflow_run_id": w.run_estate,
        },
        w.ctx(w.run_fit, "+919876501900"),
    )
    assert r["status"] == "created"
    async with db_client.async_session() as s:
        from api.db.business_context import unscoped

        with unscoped():
            row = (
                await s.execute(
                    text(
                        "SELECT organization_id, business_id FROM crm_contacts WHERE id=:i"
                    ),
                    {"i": r["contact_id"]},
                )
            ).one()
    assert (row.organization_id, row.business_id) == (w.org, w.fit)
    # same phone may exist as a lead in the estate business without colliding with FitZone
    e = await run(
        _tool(),
        "create_lead",
        {"name": "Priya Sharma"},
        w.ctx(w.run_estate, "+919876501001"),
    )
    assert e["status"] in ("created", "already_exists")
    if e["status"] == "created":
        assert e["contact_id"] != fitp
    # a run with no business among several businesses is not guessed
    orphan = crm_tool.CallContext(w.org, None, CALLER)
    assert (await run(_tool(), "find_customer", {}, orphan))["status"] == "error"


async def test_each_call_activity_lands_on_its_contact_and_business(w):
    est_run = w.ctx(w.run_estate, "+919876501901")
    lead = await run(
        _tool("find_customer", "create_lead", "log_activity"),
        "create_lead",
        {"name": "Estate Caller"},
        est_run,
    )
    await run(
        _tool(),
        "log_activity",
        {"contact_id": lead["contact_id"], "summary": "Asked about 2BHK"},
        est_run,
    )
    await run(
        _tool(),
        "log_activity",
        {"contact_id": w.members["priya"], "summary": "Asked about diet plan"},
        w.ctx(w.run_fit),
    )
    a_est, a_fit = (
        await _activities(w, lead["contact_id"]),
        await _activities(w, w.members["priya"]),
    )
    assert any("2BHK" in (x.body or "") for x in a_est) and all(
        x.business_id == w.estate for x in a_est
    )
    assert any("diet plan" in (x.body or "") for x in a_fit) and all(
        x.business_id == w.fit for x in a_fit
    )
    assert not any("diet" in (x.body or "") for x in a_est) and not any(
        "2BHK" in (x.body or "") for x in a_fit
    )
