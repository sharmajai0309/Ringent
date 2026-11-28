"""Worker 4: roles, record scope, money visibility and identifier manipulation for the FitZone
gym, through the REAL routes and real permissions (only the authenticated user is overridden,
via a header). Local test_db only.

Layout
  * ``w``          org A (FitZone gym + Prime Estate, 9 users) and org B (foreign gym), with data.
  * matrix         a role x capability table printed from ACTUAL responses.
  * scope tests    sales 'only my records', money hidden, trainer-like staff.
  * attack tests   foreign ids in X-Business-Id, paths, bodies and /resources; support tickets.

Suspected defects are written the CORRECT way and marked ``xfail(strict=True)``, so they are
documented, and the day they are fixed the strict xfail turns red and asks to be removed.
"""

import uuid
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from api.app import app
from api.db import db_client
from api.db.crm_models import KnowledgeCollectionModel
from api.services.auth.depends import get_user
from api.tests.gym_sim.common import RUN_ID, guard

pytestmark = pytest.mark.real_permissions

IST = ZoneInfo("Asia/Kolkata")
PREFIX = f"{RUN_ID}-w4"
ROLES = [
    "owner",
    "admin",
    "manager",
    "front_desk",
    "sales1",
    "sales2",
    "staff",
    "trainer",
    "viewer",
]
ROLE_OF = {r: r.rstrip("12") for r in ROLES}
ROLE_OF["trainer"] = (
    "trainer"  # the trainer role + a crm_staff record linked to the user
)
MONEY_STRINGS = (
    "1537",
    "12043",
    "777.00",
    "333.00",
)  # plan prices / payment amounts used below

ORG_TABLES = (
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
    "knowledge_collections",
    "telephony_phone_numbers",
    "telephony_configurations",
)


def _today() -> date:
    return datetime.now(IST).date()


async def _user(org_id, key, role):
    pid = f"{PREFIX}-u-{key}"
    user, _ = await db_client.get_or_create_user_by_provider_id(pid)
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=pid,
        email=f"{key}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


def _definition():
    return {
        "nodes": [
            {
                "id": "start",
                "type": "startCall",
                "position": {"x": 0, "y": 0},
                "data": {
                    "name": "Start",
                    "prompt": "Hello",
                    "tool_uuids": [],
                    "collection_uuids": [],
                },
            }
        ],
        "edges": [],
    }


@pytest.fixture
async def api():
    clients, users = [], {}

    def current_user(request: Request):
        return users[request.headers["x-test-user"]]

    app.dependency_overrides[get_user] = current_user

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


async def _ok(r, code=(200, 201)):
    assert r.status_code in code, (
        f"{r.request.method} {r.request.url} -> {r.status_code} {r.text}"
    )
    return r.json() if r.content else None


async def _collection(org, name):
    return (await db_client.crm_create(KnowledgeCollectionModel, org, name=name)).id


async def _number(org, address):
    cfg = await db_client.create_telephony_configuration(
        org,
        f"Plivo {address}",
        "plivo",
        {"auth_id": f"MA{address[-4:]}", "auth_token": "t"},
    )
    return (await db_client.create_phone_number(org, cfg.id, address, "IN")).id


@pytest.fixture
async def w(setup_test_database, api):
    guard()
    tag = uuid.uuid4().hex[:6]
    owner_a, _ = await db_client.get_or_create_user_by_provider_id(
        f"{PREFIX}-{tag}-owner-a"
    )
    org_a, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{PREFIX}-{tag}-org-a", owner_a.id
    )
    owner_b, _ = await db_client.get_or_create_user_by_provider_id(
        f"{PREFIX}-{tag}-owner-b"
    )
    org_b, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{PREFIX}-{tag}-org-b", owner_b.id
    )
    w = SimpleNamespace(org=org_a.id, org_b=org_b.id, tag=tag, today=_today())
    w.u = {}
    for role in ROLES:
        w.u[role] = await _user(org_a.id, f"{tag}-{role}", ROLE_OF[role])
    w.owner_b = await _user(org_b.id, f"{tag}-ownerb", "owner")
    owner = w.u["owner"]

    w.gym = (
        await db_client.create_business_workspace(
            org_a.id, "FitZone Gym", user_id=owner.id
        )
    ).id
    w.estate = (
        await db_client.create_business_workspace(
            org_a.id, "Prime Estate", user_id=owner.id
        )
    ).id
    w.gym_b = (
        await db_client.create_business_workspace(
            org_b.id, "Foreign Gym", user_id=w.owner_b.id
        )
    ).id
    for role in (
        "manager",
        "front_desk",
        "sales1",
        "sales2",
        "staff",
        "trainer",
        "viewer",
    ):
        await db_client.add_business_member(org_a.id, w.gym, w.u[role].id)

    w.c = {r: api(w.u[r], w.gym) for r in ROLES}  # every role, inside the gym
    w.ob = api(w.owner_b, w.gym_b)

    o, ob = w.c["owner"], w.ob
    await _ok(
        await o.post(f"/businesses/{w.gym}/template", json={"template_key": "gym"})
    )
    await _ok(
        await o.post(
            f"/businesses/{w.estate}/template", json={"template_key": "real_estate"}
        )
    )
    await _ok(
        await ob.post(f"/businesses/{w.gym_b}/template", json={"template_key": "gym"})
    )

    # staff profile for the trainer-like user (existing 'staff' role + crm_staff record)
    w.trainer_staff = (
        await _ok(
            await o.post(
                "/crm/staff",
                json={
                    "name": "Ravi Trainer",
                    "job_title": "Trainer",
                    "user_id": w.u["trainer"].id,
                },
            )
        )
    )["id"]
    w.plan_m = await _ok(
        await o.post(
            "/crm/gym/plans",
            json={
                "name": "Monthly",
                "duration_days": 30,
                "price": "1537.00",
                "plan_type": "monthly",
            },
        )
    )
    w.plan_a = await _ok(
        await o.post(
            "/crm/gym/plans",
            json={
                "name": "Annual",
                "duration_days": 365,
                "price": "12043.00",
                "plan_type": "annual",
            },
        )
    )

    async def member(name, phone, plan=None, trainer=None, sales=None):
        body = {"name": name, "phone": phone}
        if plan:
            body.update(plan_id=plan["id"], starts_on=str(w.today))
        if trainer:
            body["assigned_trainer_id"] = trainer
        m = await _ok(await o.post("/crm/gym/members", json=body))
        if sales:
            await _ok(
                await o.patch(
                    f"/crm/contacts/{m['contact_id']}",
                    json={"assigned_user_id": w.u[sales].id},
                )
            )
        return m

    w.m1 = await member("Member One", "9811100001", w.plan_m, w.trainer_staff, "sales1")
    w.m2 = await member("Member Two", "9811100002", w.plan_a, None, "sales2")
    w.m3 = await member("Member Three", "9811100003", w.plan_m)  # assigned to nobody
    for m, amt in ((w.m1, "777.00"), (w.m2, "333.00")):
        await _ok(
            await o.post(
                "/crm/gym/payments",
                json={
                    "contact_id": m["contact_id"],
                    "membership_id": m["membership_id"],
                    "amount": amt,
                    "method": "upi",
                },
            )
        )

    async def lead(name, phone, sales=None):
        body = {"name": name, "phone": phone, "lifecycle": "lead"}
        if sales:
            body["assigned_user_id"] = w.u[sales].id
        return (await _ok(await o.post("/crm/contacts", json=body)))["id"]

    w.l1 = await lead("Lead One", "9822200001", "sales1")
    w.l2 = await lead("Lead Two", "9822200002", "sales1")
    w.l3 = await lead("Lead Three", "9822200003", "sales2")
    w.l4 = await lead("Lead Four", "9822200004")

    tomorrow = datetime.now(IST).replace(
        hour=10, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    for key, who, staff in (("a1", w.m1, w.trainer_staff), ("a2", w.m2, None)):
        body = {
            "contact_id": who["contact_id"],
            "starts_at": tomorrow.isoformat(),
            "ends_at": (tomorrow + timedelta(hours=1)).isoformat(),
            "outside_shift": True,
        }
        if staff:
            body["staff_id"] = staff
        setattr(w, key, (await _ok(await o.post("/crm/appointments", json=body)))["id"])
    await _ok(
        await o.post("/crm/gym/attendance", json={"contact_id": w.m1["contact_id"]})
    )
    await _ok(
        await o.post("/crm/gym/attendance", json={"contact_id": w.m2["contact_id"]})
    )

    # an estate contact (other business, same org)
    w.estate_contact = (
        await _ok(
            await api(owner, w.estate).post(
                "/crm/contacts",
                json={
                    "name": "Estate Buyer",
                    "phone": "9833300001",
                    "lifecycle": "lead",
                },
            )
        )
    )["id"]

    # org B data
    w.b_member = await _ok(
        await ob.post(
            "/crm/gym/members", json={"name": "Foreign Member", "phone": "9844400001"}
        )
    )
    w.b_lead = (
        await _ok(
            await ob.post(
                "/crm/contacts",
                json={
                    "name": "Foreign Lead",
                    "phone": "9844400002",
                    "lifecycle": "lead",
                },
            )
        )
    )["id"]
    w.b_plan = await _ok(
        await ob.post(
            "/crm/gym/plans",
            json={
                "name": "Foreign Plan",
                "duration_days": 30,
                "price": "999.00",
                "plan_type": "monthly",
            },
        )
    )
    bm = await _ok(
        await ob.post(
            "/crm/gym/members",
            json={
                "name": "Foreign Paid",
                "phone": "9844400003",
                "plan_id": w.b_plan["id"],
                "starts_on": str(w.today),
            },
        )
    )
    w.b_membership = bm["membership_id"]
    w.b_paid_contact = bm["contact_id"]

    # resources: agents / numbers / knowledge in both orgs
    w.agent_a = (
        await db_client.create_workflow(
            "A Receptionist", _definition(), owner.id, org_a.id
        )
    ).id
    w.agent_b = (
        await db_client.create_workflow(
            "B Secret Agent", _definition(), w.owner_b.id, org_b.id
        )
    ).id
    w.coll_a = await _collection(org_a.id, "A knowledge")
    w.coll_b = await _collection(org_b.id, "B Secret Pricing")
    w.num_a = await _number(org_a.id, "+918011112222")
    w.num_b = await _number(org_b.id, "+918099999999")

    # tickets
    w.ticket_a = (
        await _ok(
            await o.post(
                "/support/tickets",
                json={
                    "subject": "A billing question",
                    "body": "ours",
                    "category": "billing",
                },
            )
        )
    )["id"]
    w.ticket_b = (
        await _ok(
            await ob.post(
                "/support/tickets",
                json={
                    "subject": "B private ticket",
                    "body": "THEIRS-SECRET",
                    "category": "billing",
                },
            )
        )
    )["id"]
    yield w

    ids = [org_a.id, org_b.id]
    async with db_client.async_session() as s:

        async def run(sql):
            await s.execute(text(sql), {"i": ids})

        await run(
            "DELETE FROM support_ticket_notes WHERE ticket_id IN (SELECT id FROM support_tickets WHERE organization_id = ANY(:i))"
        )
        await run("DELETE FROM support_tickets WHERE organization_id = ANY(:i)")
        await run("DELETE FROM campaigns WHERE organization_id = ANY(:i)")
        await run(
            "DELETE FROM workflow_runs WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
        )
        await run(
            "UPDATE workflows SET released_definition_id = NULL WHERE organization_id = ANY(:i)"
        )
        await run(
            "DELETE FROM workflow_definitions WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
        )
        await run(
            "UPDATE telephony_phone_numbers SET inbound_workflow_id = NULL WHERE organization_id = ANY(:i)"
        )
        await run("DELETE FROM workflows WHERE organization_id = ANY(:i)")
        await run("DELETE FROM tools WHERE organization_id = ANY(:i)")
        for table in ORG_TABLES:
            await run(f"DELETE FROM {table} WHERE organization_id = ANY(:i)")
        await run(
            "DELETE FROM business_workspace_members WHERE organization_id = ANY(:i)"
        )
        await run("DELETE FROM business_workspaces WHERE organization_id = ANY(:i)")
        await run("DELETE FROM audit_events WHERE organization_id = ANY(:i)")
        await s.commit()


def _ids(page, key="items"):
    return sorted(i["id"] for i in page[key])


def _leaks(body: str) -> list[str]:
    return [m for m in MONEY_STRINGS if m in body]


# ------------------------------------------------------------------------------------- matrix

READ_PROBES = {
    "members list": "/crm/gym/members",
    "member detail (own m1)": "/crm/gym/members/{m1}",
    "payments list": "/crm/gym/payments",
    "outstanding dues": "/crm/gym/outstanding",
    "plans list": "/crm/gym/plans",
    "leads list": "/crm/contacts?lifecycle=lead",
    "contacts list": "/crm/contacts?lifecycle=customer",
    "appointments list": "/crm/appointments",
    "attendance list": "/crm/gym/attendance",
    "gym dashboard": "/crm/gym/dashboard",
    "gym overview": "/crm/gym/overview",
    "freezes list": "/crm/gym/freezes",
    "staff list": "/crm/staff",
    "contacts export": "/crm/contacts/export",
    "members export": "/crm/gym/members/export",
    "businesses list": "/businesses",
    "business reconciliation": "/businesses/reconciliation",
    "business members": "/businesses/{gym}/members",
    "unassigned resources": "/businesses/{gym}/unassigned",
    "business connections": "/businesses/{gym}/connections",
    "platform subscription": "/organizations/subscription",
    "platform credits": "/organizations/billing/credits",
    "platform usage events": "/organizations/usage/events",
    "support tickets": "/support/tickets",
    "agents list": "/workflow/fetch",
    "knowledge docs": "/knowledge-base/documents",
    "telephony configs": "/organizations/telephony-configs",
    "team": "/organizations/team",
    "audit log": "/organizations/audit-log",
}
OWNER_ADMIN = {"owner", "admin"}
CRM_VIEW = {
    "owner",
    "admin",
    "manager",
    "front_desk",
    "sales1",
    "sales2",
    "staff",
    "trainer",
}
INTENDED = {  # who SHOULD read each one; anything else is a FINDING
    "members list": CRM_VIEW,
    "member detail (own m1)": {
        "owner",
        "admin",
        "manager",
        "front_desk",
        "sales1",
        "trainer",
    },  # m1 is the trainer's member
    "payments list": {"owner", "admin", "manager"},
    "outstanding dues": {"owner", "admin", "manager"},
    "plans list": CRM_VIEW,
    "leads list": CRM_VIEW - {"staff", "trainer"},
    "contacts list": CRM_VIEW,
    "appointments list": CRM_VIEW,
    "attendance list": CRM_VIEW,
    "gym dashboard": CRM_VIEW,
    "gym overview": CRM_VIEW,
    "freezes list": CRM_VIEW,
    "staff list": CRM_VIEW,
    "contacts export": CRM_VIEW,
    "members export": CRM_VIEW - {"staff", "trainer"},
    "businesses list": set(ROLES),
    "business reconciliation": OWNER_ADMIN,
    "business members": set(ROLES),
    "unassigned resources": set(ROLES),
    "business connections": set(ROLES),
    "platform subscription": OWNER_ADMIN,
    "platform credits": OWNER_ADMIN,
    "platform usage events": OWNER_ADMIN,
    "support tickets": set(ROLES),  # every member may raise and read their own tickets
    "agents list": set(ROLES) - {"staff", "trainer"},
    "knowledge docs": set(ROLES),
    "telephony configs": OWNER_ADMIN,
    "team": set(ROLES),
    "audit log": OWNER_ADMIN,
}


def _fmt(path, w):
    return path.format(m1=w.m1["contact_id"], gym=w.gym)


async def test_role_by_capability_matrix(w, capsys):
    """Reads every capability as every role and prints the table of ACTUAL status codes. Then
    compares with the intended design; the differences are the findings."""
    rows, diffs = {}, []
    for label, path in READ_PROBES.items():
        rows[label] = {}
        for role in ROLES:
            r = await w.c[role].get(_fmt(path, w))
            rows[label][role] = str(r.status_code)
            allowed = r.status_code < 300
            if r.status_code >= 500:
                diffs.append(f"{label}: {role} SERVER ERROR {r.status_code}")
            elif allowed != (role in INTENDED[label]):
                diffs.append(
                    f"{label}: {role} got {r.status_code}, intended {'allow' if role in INTENDED[label] else 'deny'}"
                )
    short = {
        "owner": "own",
        "admin": "adm",
        "manager": "mgr",
        "front_desk": "desk",
        "sales1": "sal1",
        "sales2": "sal2",
        "staff": "staf",
        "trainer": "trnr",
        "viewer": "view",
    }
    with capsys.disabled():
        print("\n\nROLE x CAPABILITY MATRIX (actual HTTP status, GET, inside FitZone)")
        print(f"{'capability':26}" + "".join(f"{short[r]:>6}" for r in ROLES))
        for label, cells in rows.items():
            print(f"{label:26}" + "".join(f"{cells[r]:>6}" for r in ROLES))
        print(
            "\nDIFFERENCES FROM THE INTENDED DESIGN:"
            + ("\n  " + "\n  ".join(diffs) if diffs else " none")
        )
    assert not diffs, diffs


# ------------------------------------------------------------------ platform billing is forbidden

BILLING_WRITES = [
    ("POST", "/organizations/subscription/change", {"plan_code": "growth"}),
    ("POST", "/organizations/subscription/trial", {"plan_code": "growth"}),
    ("POST", "/organizations/subscription/cancel", {"immediately": True}),
    ("POST", "/organizations/subscription/resume", None),
    ("POST", "/organizations/billing/topup/orders", {"amount": 500}),
]


@pytest.mark.parametrize(
    "role", ["manager", "front_desk", "sales1", "sales2", "staff", "trainer", "viewer"]
)
async def test_platform_billing_writes_are_forbidden_and_change_nothing(w, role):
    owner = w.c["owner"]
    before = (await owner.get("/organizations/subscription")).json()
    tickets_before = (await owner.get("/support/tickets")).json()["total"]
    for method, path, body in BILLING_WRITES:
        r = await w.c[role].request(method, path, json=body)
        assert r.status_code == 403, f"{role} {path} -> {r.status_code} {r.text}"
        assert "growth" not in r.text and "razorpay" not in r.text.lower()
    after = (await owner.get("/organizations/subscription")).json()
    assert (
        after["current"] == before["current"] and after["history"] == before["history"]
    )
    assert (await owner.get("/support/tickets")).json()[
        "total"
    ] == tickets_before  # no billing ticket slipped in


async def test_platform_billing_reads_are_not_leaked_to_crm_roles(w):
    for role in ("manager", "front_desk", "sales1", "staff", "trainer", "viewer"):
        for path in (
            "/organizations/subscription",
            "/organizations/billing/credits",
            "/organizations/usage/events",
        ):
            r = await w.c[role].get(path)
            assert r.status_code == 403, f"{role} {path} -> {r.status_code}"


async def test_platform_spend_reports_are_billing_view_only(w):
    """Money (period totals, daily cost, report) needs billing.view; the run list keeps durations but no charges."""
    bad = []
    for role in ("manager", "front_desk", "sales1", "viewer"):
        for path in (
            "/organizations/usage/runs/report",
            "/organizations/usage/current-period",
            "/organizations/usage/daily-breakdown?start_date=2026-11-01&end_date=2026-11-30",
        ):
            r = await w.c[role].get(path)
            if r.status_code < 300:
                bad.append((role, path.split("?")[0], r.status_code))
        runs = await w.c[role].get("/organizations/usage/runs")
        assert runs.status_code == 200, (role, runs.status_code)
        assert all(
            not r.get("charged") and not r.get("charge_usd")
            for r in runs.json()["runs"]
        ), role
    assert not bad, bad
    for path in ("/organizations/usage/current-period", "/organizations/usage/runs"):
        assert (await w.c["owner"].get(path)).status_code == 200


# --------------------------------------------------------------------------- money visibility


async def test_money_never_appears_for_roles_without_payment_permission(w):
    """Plan prices, membership price/due and payment amounts must not appear anywhere in any
    gym read, for every role that lacks crm.payments.view."""
    gym_reads = [
        "/crm/gym/members",
        "/crm/gym/members/{m1}",
        "/crm/gym/plans",
        "/crm/gym/dashboard",
        "/crm/gym/overview",
        "/crm/gym/trainers",
        "/crm/gym/members/export",
        "/crm/gym/attendance",
        "/crm/gym/attendance/day",
        "/crm/gym/freezes",
        "/crm/gym/sessions",
        "/crm/contacts",
        "/crm/contacts/export",
        "/crm/activities",
        "/crm/appointments",
        "/crm/gym/members/{m2}",
    ]
    for role in ("front_desk", "sales1", "sales2", "staff", "trainer", "viewer"):
        for p in gym_reads:
            path = p.format(
                m1=w.m1["contact_id"], m2=w.m2["contact_id"], ms1=w.m1["membership_id"]
            )
            r = await w.c[role].get(path)
            assert r.status_code < 500, (role, path, r.status_code)
            assert not _leaks(r.text), (
                f"{role} GET {path} leaked money {_leaks(r.text)}: {r.text[:300]}"
            )
        for path in ("/crm/gym/payments", "/crm/gym/outstanding"):
            assert (await w.c[role].get(path)).status_code == 403


async def test_money_writes_are_denied_to_non_payment_roles(w):
    o = w.c["owner"]
    base = (await o.get("/crm/gym/payments")).json()
    for role in ("front_desk", "sales1", "staff", "trainer", "viewer"):
        r = await w.c[role].post(
            "/crm/gym/payments",
            json={
                "contact_id": w.m1["contact_id"],
                "membership_id": w.m1["membership_id"],
                "amount": "1.00",
            },
        )
        assert r.status_code == 403, (role, r.status_code)
        r = await w.c[role].post(
            "/crm/gym/plans",
            json={"name": f"Cheap {role}", "duration_days": 30, "price": "1.00"},
        )
        assert r.status_code == 403, (role, r.status_code)
        r = await w.c[role].patch(
            f"/crm/gym/plans/{w.plan_m['id']}", json={"price": "1.00"}
        )
        assert r.status_code == 403, (role, r.status_code)
    assert (await o.get("/crm/gym/payments")).json() == base
    assert [
        p for p in (await o.get("/crm/gym/plans")).json() if p["name"] == "Monthly"
    ][0]["price"] == "1537.00"


async def test_membership_history_hides_payment_amounts_from_front_desk(w):
    r = await w.c["front_desk"].get(f"/crm/gym/memberships/{w.m1['membership_id']}")
    assert r.status_code == 200 and not _leaks(r.text), _leaks(r.text)


async def test_front_desk_sees_plan_names_but_no_prices_and_manager_sees_money(w):
    plans = (await w.c["front_desk"].get("/crm/gym/plans")).json()
    assert {p["name"] for p in plans} == {"Monthly", "Annual"} and all(
        p["price"] is None for p in plans
    )
    detail = (await w.c["manager"].get(f"/crm/gym/members/{w.m1['contact_id']}")).json()
    assert detail["memberships"][0]["price"] == "1537.00" and detail["payments"]


# ------------------------------------------------------------------- sales: only my records


async def test_sales_sees_only_assigned_leads_and_members(w):
    s1, s2 = w.c["sales1"], w.c["sales2"]
    assert _ids((await s1.get("/crm/contacts?lifecycle=lead")).json()) == sorted(
        [w.l1, w.l2]
    )
    assert _ids((await s2.get("/crm/contacts?lifecycle=lead")).json()) == [w.l3]
    assert [i["name"] for i in (await s1.get("/crm/gym/members")).json()["items"]] == [
        "Member One"
    ]
    assert [i["name"] for i in (await s2.get("/crm/gym/members")).json()["items"]] == [
        "Member Two"
    ]
    assert (await s1.get("/crm/contacts?q=9822200003")).json()["total"] == 0
    assert (await s1.get("/crm/contacts?q=Lead Three")).json()["total"] == 0
    # an explicit filter on someone else's user id does not widen the scope
    assert (
        _ids(
            (await s1.get(f"/crm/contacts?assigned_user_id={w.u['sales2'].id}")).json()
        )
        == []
    )
    assert (await s1.get("/crm/gym/dashboard")).json() != (
        await w.c["owner"].get("/crm/gym/dashboard")
    ).json()


async def test_sales_cannot_read_touch_or_book_other_peoples_records(w):
    s1, o = w.c["sales1"], w.c["owner"]
    others = [w.l3, w.l4, w.m2["contact_id"], w.m3["contact_id"]]
    before = {i: (await o.get(f"/crm/contacts/{i}")).json() for i in others}
    for cid in others:
        assert (await s1.get(f"/crm/contacts/{cid}")).status_code == 404
        r = await s1.patch(
            f"/crm/contacts/{cid}",
            json={"name": "HACKED", "assigned_user_id": w.u["sales1"].id},
        )
        assert r.status_code == 404, (cid, r.status_code)
        assert (
            await s1.post(f"/crm/contacts/{cid}/notes", json={"text": "x"})
        ).status_code == 404
        assert (await s1.delete(f"/crm/contacts/{cid}")).status_code in (403, 404)
        assert (
            await s1.post("/crm/gym/attendance", json={"contact_id": cid})
        ).status_code == 404
        r = await s1.post(
            "/crm/appointments",
            json={
                "contact_id": cid,
                "starts_at": datetime.now(IST).isoformat(),
                "ends_at": (datetime.now(IST) + timedelta(hours=1)).isoformat(),
                "outside_shift": False,
            },
        )
        assert r.status_code in (400, 403, 404, 409), (cid, r.status_code)
    for cid in (w.m2["contact_id"], w.m3["contact_id"]):
        r = await s1.get(f"/crm/gym/members/{cid}")
        assert (
            r.status_code == 404
            and "Member Two" not in r.text
            and "Member Three" not in r.text
        )
        assert (await s1.get(f"/crm/gym/members/{cid}/attendance")).status_code in (
            403,
            404,
        )
        assert (
            await s1.patch(f"/crm/gym/members/{cid}", json={"address": "HACK"})
        ).status_code in (403, 404)
    after = {i: (await o.get(f"/crm/contacts/{i}")).json() for i in others}
    assert after == before  # nothing changed, nothing assigned to sales1


async def test_sales_cannot_read_other_members_membership_or_freezes(w):
    s1 = w.c["sales1"]
    ms2 = w.m2["membership_id"]
    for path in (f"/crm/gym/memberships/{ms2}", f"/crm/gym/memberships/{ms2}/freezes"):
        r = await s1.get(path)
        assert r.status_code in (403, 404), (
            f"sales1 GET {path} -> {r.status_code} {r.text[:200]}"
        )
        assert "Member Two" not in r.text and not _leaks(r.text)


async def test_sales_cannot_renew_extend_cancel_or_freeze_other_members(w):
    s1, o = w.c["sales1"], w.c["owner"]
    ms2 = w.m2["membership_id"]
    before = (await o.get(f"/crm/gym/memberships/{ms2}")).json()
    for method, path, body in (
        ("POST", f"/crm/gym/memberships/{ms2}/renew", {"plan_id": w.plan_m["id"]}),
        ("POST", f"/crm/gym/memberships/{ms2}/extend", {"days": 30}),
        ("POST", f"/crm/gym/memberships/{ms2}/cancel", {"reason": "x"}),
        (
            "POST",
            f"/crm/gym/memberships/{ms2}/freezes",
            {"starts_on": str(w.today), "ends_on": str(w.today + timedelta(days=3))},
        ),
    ):
        r = await s1.request(method, path, json=body)
        assert r.status_code in (403, 404, 422), (
            f"{path} -> {r.status_code} {r.text[:200]}"
        )
    assert (await o.get(f"/crm/gym/memberships/{ms2}")).json() == before


async def test_sales_cannot_reassign_a_lead_they_own(w):
    r = await w.c["sales1"].patch(
        f"/crm/contacts/{w.l1}", json={"assigned_user_id": w.u["sales2"].id}
    )
    assert r.status_code == 403


async def test_sales_cannot_create_a_lead_for_someone_else(w):
    r = await w.c["sales1"].post(
        "/crm/contacts",
        json={
            "name": "Pushed Lead",
            "phone": "9822200099",
            "lifecycle": "lead",
            "assigned_user_id": w.u["sales2"].id,
        },
    )
    assert r.status_code in (403, 422)


async def test_sales_new_lead_is_assigned_to_self_and_invisible_to_peer(w):
    r = await w.c["sales1"].post(
        "/crm/contacts",
        json={"name": "Self Lead", "phone": "9822200098", "lifecycle": "lead"},
    )
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert (await w.c["sales1"].get(f"/crm/contacts/{cid}")).status_code == 200
    assert (await w.c["sales2"].get(f"/crm/contacts/{cid}")).status_code == 404


async def test_sales_cannot_export_other_peoples_contacts(w):
    for path in ("/crm/contacts/export", "/crm/gym/members/export"):
        r = await w.c["sales1"].get(path)
        assert r.status_code in (200, 403), r.status_code
        if r.status_code == 200:
            for hidden in (
                "Lead Three",
                "Lead Four",
                "Member Two",
                "Member Three",
                "9822200003",
                "9811100003",
            ):
                assert hidden not in r.text, f"{path} exported {hidden} to sales1"


# ------------------------------------------------------------------------ front desk


async def test_front_desk_works_for_everyone_without_money_or_management(w):
    d, o = w.c["front_desk"], w.c["owner"]
    assert (
        len((await d.get("/crm/gym/members")).json()["items"]) == 3
    )  # every member, scope all
    assert (
        await d.post("/crm/gym/attendance", json={"contact_id": w.m3["contact_id"]})
    ).status_code == 200
    base_plans = (await o.get("/crm/gym/plans")).json()
    assert (
        await d.post("/crm/gym/plans", json={"name": "Desk plan", "duration_days": 5})
    ).status_code == 403
    assert (await o.get("/crm/gym/plans")).json() == base_plans
    for path, body in (
        ("/crm/stages", {"name": "Hack", "kind": "open"}),
        ("/crm/sources", {"name": "Hack"}),
        (
            "/crm/custom-fields",
            {"entity": "contact", "key": "hack", "label": "Hack", "field_type": "text"},
        ),
    ):
        assert (await d.post(path, json=body)).status_code in (403, 422), path
    assert (
        await d.post("/crm/staff", json={"name": "Fake Trainer"})
    ).status_code == 403
    assert (await d.put("/crm/gym/freeze-policy", json={})).status_code in (403, 422)
    assert (
        await d.post(
            f"/crm/gym/memberships/{w.m1['membership_id']}/cancel", json={"reason": "x"}
        )
    ).status_code == 403


async def test_front_desk_cannot_delete_a_member(w):
    r = await w.c["front_desk"].delete(f"/crm/contacts/{w.m3['contact_id']}")
    assert r.status_code == 403


# ---------------------------------------------------------- trainer-like staff (documents the gap)


async def test_staff_role_is_read_mostly_and_cannot_manage_anything(w):
    o = w.c["owner"]
    for role in ("staff", "trainer"):
        c = w.c[role]
        assert (
            await c.post(
                "/crm/contacts",
                json={"name": "S", "phone": "9855500001", "lifecycle": "customer"},
            )
        ).status_code == 403
        assert (
            await c.post("/crm/gym/members", json={"name": "S", "phone": "9855500002"})
        ).status_code == 403
        assert (await c.post("/crm/staff", json={"name": "S2"})).status_code == 403
        assert (
            await c.put(f"/crm/staff/{w.trainer_staff}/shifts", json=[])
        ).status_code in (403, 422)
        assert (
            await c.post("/crm/gym/plans", json={"name": "Z", "duration_days": 5})
        ).status_code == 403
        if role == "staff":  # the trainer role runs its own sessions (tested below)
            assert (
                await c.post(
                    "/crm/appointments",
                    json={
                        "contact_id": w.m1["contact_id"],
                        "starts_at": datetime.now(IST).isoformat(),
                        "ends_at": (datetime.now(IST) + timedelta(hours=1)).isoformat(),
                    },
                )
            ).status_code == 403
    assert (await o.get("/crm/gym/members")).json()[
        "total"
    ] == 3  # no stray member created


async def test_trainer_like_staff_can_only_record_outcome_on_own_appointment(w):
    t = w.c["trainer"]
    seen = (await t.get("/crm/appointments")).json()
    assert w.a1 in _ids(seen) and w.a2 not in _ids(seen), (
        "trainer must see exactly their own sessions"
    )
    # the trainer role may manage its own sessions: the permission is there, the rules still apply
    # (moving only the start before its end is refused as invalid, not as forbidden)
    moved = await t.patch(
        f"/crm/appointments/{w.a1}",
        json={"starts_at": (datetime.now(IST) + timedelta(days=9)).isoformat()},
    )
    assert moved.status_code == 400
    assert (
        await t.patch(
            f"/crm/appointments/{w.a2}",
            json={"starts_at": (datetime.now(IST) + timedelta(days=9)).isoformat()},
        )
    ).status_code == 404  # another trainer's session stays invisible
    assert (
        await t.patch(f"/crm/appointments/{w.a2}", json={"status": "completed"})
    ).status_code == 404  # not theirs
    done = await t.patch(
        f"/crm/appointments/{w.a1}",
        json={"status": "completed", "notes": "good session"},
    )
    assert done.status_code == 200 and done.json()["status"] == "completed"


async def test_trainer_sees_members_assigned_to_them(w):
    names = [
        i["name"]
        for i in (await w.c["trainer"].get("/crm/gym/members")).json()["items"]
    ]
    assert names == ["Member One"]


async def test_trainer_can_open_the_member_of_their_own_session(w):
    assert (
        await w.c["trainer"].get(f"/crm/gym/members/{w.m1['contact_id']}")
    ).status_code == 200


async def test_team_changes_are_refused_for_non_admins_and_nothing_changes(w):
    o = w.c["owner"]
    team = (await o.get("/organizations/team")).json()
    for role in ("manager", "front_desk", "sales1", "staff", "trainer", "viewer"):
        c, me = w.c[role], w.u[role].id
        for method, path, body in (
            ("PATCH", f"/organizations/team/members/{me}", {"role": "admin"}),
            (
                "PATCH",
                f"/organizations/team/members/{w.u['viewer'].id}",
                {"role": "manager"},
            ),
            (
                "PUT",
                f"/organizations/team/members/{me}/record-scope",
                {"record_scope": "all"},
            ),
            ("DELETE", f"/organizations/team/members/{w.u['owner'].id}", None),
            (
                "POST",
                "/organizations/team/invites",
                {"email": f"{role}@evil.example", "role": "admin"},
            ),
        ):
            r = await c.request(method, path, json=body)
            assert r.status_code in (400, 403, 404), (
                f"{role} {method} {path} -> {r.status_code} {r.text[:120]}"
            )
    assert (await o.get("/organizations/team")).json() == team


async def test_trainer_like_staff_cannot_see_other_members(w):
    t = w.c["trainer"]
    assert (await t.get(f"/crm/gym/members/{w.m3['contact_id']}")).status_code == 404
    assert (await t.get(f"/crm/gym/members/{w.m2['contact_id']}")).status_code == 404
    assert (await w.c["staff"].get("/crm/gym/members")).json()[
        "total"
    ] == 0  # plain staff: nothing assigned


async def test_every_member_can_raise_a_support_ticket(w):
    r = await w.c["trainer"].post(
        "/support/tickets", json={"subject": "Screen broken", "body": "cannot check in"}
    )
    assert r.status_code == 200


# ---------------------------------------------------------------------- viewer


async def test_viewer_is_read_only_and_cannot_see_crm(w):
    v, o = w.c["viewer"], w.c["owner"]
    for path in (
        "/crm/contacts",
        "/crm/gym/members",
        "/crm/appointments",
        "/crm/gym/plans",
        "/crm/gym/attendance",
        "/crm/gym/dashboard",
        "/crm/staff",
    ):
        assert (await v.get(path)).status_code == 403, path
    for method, path, body in (
        ("POST", "/crm/contacts", {"name": "V", "phone": "9866600001"}),
        (
            "POST",
            "/crm/gym/payments",
            {"contact_id": w.m1["contact_id"], "amount": "1"},
        ),
        (
            "POST",
            f"/businesses/{w.gym}/resources",
            {"resource_type": "agent", "resource_id": w.agent_a},
        ),
        ("POST", "/businesses", {"name": "Viewer Biz"}),
        ("PATCH", f"/businesses/{w.gym}", {"name": "Hacked"}),
        ("PUT", f"/businesses/{w.gym}/members", {"user_ids": [w.u["viewer"].id]}),
        ("POST", f"/businesses/{w.gym}/template", {"template_key": "gym"}),
    ):
        assert (await v.request(method, path, json=body)).status_code == 403, path
    assert [b["name"] for b in (await o.get("/businesses")).json()] == [
        "FitZone Gym",
        "Prime Estate",
    ]


# ----------------------------------------------------- business management / assignments


@pytest.mark.parametrize(
    "role", ["manager", "front_desk", "sales1", "staff", "trainer", "viewer"]
)
async def test_business_management_is_owner_admin_only(w, role):
    c, o = w.c[role], w.c["owner"]
    members_before = (await o.get(f"/businesses/{w.gym}/members")).json()
    assert (
        await c.post("/businesses", json={"name": f"Rogue {role}"})
    ).status_code == 403
    assert (
        await c.patch(
            f"/businesses/{w.gym}", json={"name": f"Rogue {role}", "status": "archived"}
        )
    ).status_code == 403
    assert (
        await c.put(f"/businesses/{w.gym}/members", json={"user_ids": [w.u[role].id]})
    ).status_code == 403
    assert (
        await c.post(f"/businesses/{w.estate}/template", json={"template_key": "gym"})
    ).status_code in (403, 404)
    assert (await c.get("/businesses/reconciliation")).status_code == 403
    assert (await o.get(f"/businesses/{w.gym}/members")).json() == members_before
    assert [b["name"] for b in (await o.get("/businesses")).json()] == [
        "FitZone Gym",
        "Prime Estate",
    ]
    assert (await o.get(f"/businesses/{w.gym}")).json()["status"] == "active"


async def test_non_admins_see_only_their_own_businesses(w):
    for role in ("manager", "front_desk", "sales1", "staff", "trainer", "viewer"):
        r = await w.c[role].get("/businesses")
        assert [b["name"] for b in r.json()] == ["FitZone Gym"], role
        assert (await w.c[role].get(f"/businesses/{w.estate}")).status_code == 404
        assert (
            await w.c[role].get(f"/businesses/{w.estate}/connections")
        ).status_code == 404
        assert (
            await w.c[role].get(f"/businesses/{w.estate}/unassigned")
        ).status_code == 404


AGENT_KNOWLEDGE_PHONE = [
    ("agent", "agent_a"),
    ("phone_number", "num_a"),
    ("knowledge_collection", "coll_a"),
]


@pytest.mark.parametrize(
    "role", ["front_desk", "sales1", "sales2", "staff", "trainer", "viewer"]
)
async def test_resource_assignment_denied_without_permission_and_unchanged(w, role):
    o = w.c["owner"]
    before = (await o.get(f"/businesses/{w.gym}/connections")).json()
    for kind, attr in AGENT_KNOWLEDGE_PHONE:
        r = await w.c[role].post(
            f"/businesses/{w.gym}/resources",
            json={"resource_type": kind, "resource_id": getattr(w, attr)},
        )
        assert r.status_code == 403, f"{role} assign {kind} -> {r.status_code} {r.text}"
    assert (await o.get(f"/businesses/{w.gym}/connections")).json() == before


async def test_manager_may_manage_knowledge_but_not_agents_or_numbers(w):
    m = w.c["manager"]
    assert (
        await m.post(
            f"/businesses/{w.gym}/resources",
            json={"resource_type": "agent", "resource_id": w.agent_a},
        )
    ).status_code == 403
    assert (
        await m.post(
            f"/businesses/{w.gym}/resources",
            json={"resource_type": "phone_number", "resource_id": w.num_a},
        )
    ).status_code == 403
    r = await m.post(
        f"/businesses/{w.gym}/resources",
        json={"resource_type": "knowledge_collection", "resource_id": w.coll_a},
    )
    assert r.status_code == 200


async def test_telephony_credentials_and_agents_are_not_visible_to_crm_roles(w):
    for role in ("manager", "front_desk", "sales1", "staff", "trainer", "viewer"):
        r = await w.c[role].get("/organizations/telephony-configs")
        assert r.status_code == 403 and "auth_token" not in r.text
    assert (await w.c["staff"].get("/workflow/fetch")).status_code == 403
    for role in ("front_desk", "sales1", "viewer", "manager"):
        r = await w.c[role].post(
            "/workflow/create/definition",
            json={"name": "Hack", "workflow_definition": _definition()},
        )
        assert r.status_code in (403, 404, 405, 422), (role, r.status_code)


# -------------------------------------------------------------------- identifier manipulation


async def test_foreign_business_id_in_header_is_a_plain_404(w, api):
    for role in ("owner", "admin", "manager", "front_desk", "sales1"):
        c = api(w.u[role], w.gym_b)  # org B's business id in X-Business-Id
        for path in (
            "/crm/gym/members",
            "/crm/contacts",
            "/crm/gym/payments",
            "/crm/gym/dashboard",
            "/crm/appointments",
        ):
            r = await c.get(path)
            assert r.status_code in (403, 404), f"{role} {path} -> {r.status_code}"
            assert "Foreign" not in r.text and "999" not in r.text
        r = await c.post(
            "/crm/contacts",
            json={"name": "Planted", "phone": "9877700001", "lifecycle": "lead"},
        )
        assert r.status_code in (403, 404)
    names = [
        i["name"]
        for i in (await w.ob.get("/crm/contacts?lifecycle=lead")).json()["items"]
    ]
    assert (
        "Planted" not in names
        and (await w.ob.get("/crm/gym/members")).json()["total"] == 2
    )
    assert (await api(w.u["owner"], "abc").get("/crm/contacts")).status_code == 400


async def test_other_business_header_does_not_open_a_gym_member(w, api):
    est = api(w.u["owner"], w.estate)
    for path in (
        f"/crm/gym/members/{w.m1['contact_id']}",
        f"/crm/contacts/{w.m1['contact_id']}",
        f"/crm/gym/memberships/{w.m1['membership_id']}",
        f"/crm/gym/members/{w.m1['contact_id']}/attendance",
    ):
        r = await est.get(path)
        assert r.status_code in (404, 409), f"{path} -> {r.status_code}"
        assert "Member One" not in r.text and not _leaks(r.text)
    assert (
        await est.patch(f"/crm/contacts/{w.m1['contact_id']}", json={"name": "MOVED"})
    ).status_code == 404
    assert (await est.delete(f"/crm/contacts/{w.m1['contact_id']}")).status_code == 404
    assert (await w.c["owner"].get(f"/crm/contacts/{w.m1['contact_id']}")).json()[
        "name"
    ] == "Member One"
    assert (
        await w.c["owner"].get(f"/crm/contacts/{w.estate_contact}")
    ).status_code == 404  # and the reverse
    for role in ("manager", "front_desk", "sales1", "staff", "trainer", "viewer"):
        assert (await api(w.u[role], w.estate).get("/crm/contacts")).status_code in (
            403,
            404,
        )


async def test_foreign_org_contact_and_membership_ids_are_rejected_and_unchanged(w):
    o = w.c["owner"]
    foreign_member, foreign_lead = w.b_member["contact_id"], w.b_lead
    before = (await w.ob.get(f"/crm/gym/members/{foreign_member}")).json()
    before_lead = (await w.ob.get(f"/crm/contacts/{foreign_lead}")).json()
    before_pay = (await w.ob.get("/crm/gym/payments")).json()
    for cid in (foreign_member, foreign_lead, w.b_paid_contact):
        for path in (
            f"/crm/contacts/{cid}",
            f"/crm/gym/members/{cid}",
            f"/crm/gym/members/{cid}/attendance",
        ):
            r = await o.get(path)
            assert r.status_code == 404 and "Foreign" not in r.text, (
                f"{path} -> {r.status_code}"
            )
        assert (
            await o.patch(f"/crm/contacts/{cid}", json={"name": "HACKED"})
        ).status_code == 404
        assert (await o.delete(f"/crm/contacts/{cid}")).status_code == 404
        assert (
            await o.post(f"/crm/contacts/{cid}/notes", json={"text": "x"})
        ).status_code == 404
        assert (
            await o.post("/crm/gym/attendance", json={"contact_id": cid})
        ).status_code == 404
        assert (
            await o.post(
                "/crm/gym/payments", json={"contact_id": cid, "amount": "5.00"}
            )
        ).status_code in (404, 409)
        r = await o.post(
            "/crm/appointments",
            json={
                "contact_id": cid,
                "starts_at": datetime.now(IST).isoformat(),
                "ends_at": (datetime.now(IST) + timedelta(hours=1)).isoformat(),
                "outside_shift": True,
            },
        )
        assert r.status_code in (404, 409), f"book foreign contact -> {r.status_code}"
        r = await o.post(
            "/crm/gym/memberships",
            json={
                "contact_id": cid,
                "plan_id": w.plan_m["id"],
                "starts_on": str(w.today),
            },
        )
        assert r.status_code in (404, 409, 422), (
            f"membership foreign contact -> {r.status_code}"
        )
    ms = w.b_membership
    assert (await o.get(f"/crm/gym/memberships/{ms}")).status_code == 404
    for action, body in (
        ("renew", {"plan_id": w.plan_m["id"]}),
        ("extend", {"days": 99}),
        ("cancel", {"reason": "x"}),
    ):
        assert (
            await o.post(f"/crm/gym/memberships/{ms}/{action}", json=body)
        ).status_code == 404, action
    r = await o.post(
        f"/crm/gym/memberships/{w.m1['membership_id']}/renew",
        json={"plan_id": w.b_plan["id"]},
    )
    assert r.status_code in (400, 404, 409, 422)
    assert (
        await o.patch(f"/crm/gym/plans/{w.b_plan['id']}", json={"price": "1.00"})
    ).status_code == 404
    r = await o.post(
        "/crm/gym/members",
        json={
            "name": "Mine",
            "phone": "9877700002",
            "plan_id": w.b_plan["id"],
            "starts_on": str(w.today),
        },
    )
    assert r.status_code in (400, 404, 409, 422)
    assert (await w.ob.get(f"/crm/gym/members/{foreign_member}")).json() == before
    assert (await w.ob.get(f"/crm/contacts/{foreign_lead}")).json() == before_lead
    assert (await w.ob.get("/crm/gym/payments")).json() == before_pay
    assert (await w.ob.get("/crm/gym/plans")).json()[0]["price"] == "999.00"


async def test_assigning_a_record_to_a_user_outside_the_organization_is_rejected(w):
    o = w.c["owner"]
    r = await o.patch(f"/crm/contacts/{w.l4}", json={"assigned_user_id": w.owner_b.id})
    assert r.status_code in (400, 404, 409, 422), (
        f"foreign user accepted as assignee: {r.status_code}"
    )
    assert (await o.get(f"/crm/contacts/{w.l4}")).json()["assigned_user_id"] is None
    r = await o.post(
        "/crm/contacts",
        json={
            "name": "X",
            "phone": "9877700003",
            "lifecycle": "lead",
            "assigned_user_id": w.owner_b.id,
        },
    )
    assert r.status_code in (400, 404, 409, 422), (
        f"foreign user accepted on create: {r.status_code}"
    )
    assert (await w.ob.get("/crm/contacts?lifecycle=lead")).json()["total"] == 1


async def test_foreign_business_ids_in_the_business_routes(w):
    o, ob = w.c["owner"], w.ob
    b_before = (await ob.get(f"/businesses/{w.gym_b}")).json()
    b_members = (await ob.get(f"/businesses/{w.gym_b}/members")).json()
    for method, path, body in (
        ("GET", f"/businesses/{w.gym_b}", None),
        ("GET", f"/businesses/{w.gym_b}/members", None),
        ("GET", f"/businesses/{w.gym_b}/connections", None),
        ("GET", f"/businesses/{w.gym_b}/unassigned", None),
        ("PATCH", f"/businesses/{w.gym_b}", {"name": "OwnedByA", "status": "archived"}),
        ("PUT", f"/businesses/{w.gym_b}/members", {"user_ids": [w.u["owner"].id]}),
        ("POST", f"/businesses/{w.gym_b}/template", {"template_key": "real_estate"}),
        (
            "POST",
            f"/businesses/{w.gym_b}/resources",
            {"resource_type": "agent", "resource_id": w.agent_a},
        ),
    ):
        r = await o.request(method, path, json=body)
        assert r.status_code == 404, f"{method} {path} -> {r.status_code}"
        assert "Foreign" not in r.text
    assert (await ob.get(f"/businesses/{w.gym_b}")).json() == b_before
    assert (await ob.get(f"/businesses/{w.gym_b}/members")).json() == b_members
    assert [
        b["name"] for b in (await o.get("/businesses?include_archived=true")).json()
    ] == ["FitZone Gym", "Prime Estate"]


async def test_business_members_cannot_include_a_user_of_another_organization(w):
    o = w.c["owner"]
    before = (await o.get(f"/businesses/{w.gym}/members")).json()
    r = await o.put(f"/businesses/{w.gym}/members", json={"user_ids": [w.owner_b.id]})
    saved = (await o.get(f"/businesses/{w.gym}/members")).json()
    assert w.owner_b.id not in saved, (
        f"foreign-org user was added to our business (PUT -> {r.status_code})"
    )
    assert saved == before or r.status_code < 300


async def test_foreign_resource_ids_cannot_be_assigned_or_read(w):
    o, ob = w.c["owner"], w.ob
    foreign = [
        ("agent", w.agent_b, "B Secret Agent"),
        ("phone_number", w.num_b, "8099999999"),
        ("knowledge_collection", w.coll_b, "B Secret Pricing"),
    ]
    before = (await ob.get(f"/businesses/{w.gym_b}/connections")).json()
    for kind, rid, secret in foreign:
        for assign in (True, False):
            r = await o.post(
                f"/businesses/{w.gym}/resources",
                json={"resource_type": kind, "resource_id": rid, "assign": assign},
            )
            assert r.status_code in (404, 409), (
                f"{kind} assign={assign} -> {r.status_code} {r.text}"
            )
            assert secret not in r.text and "Foreign Gym" not in r.text
        r = await o.post(
            f"/businesses/{w.gym_b}/resources",
            json={"resource_type": kind, "resource_id": rid},
        )
        assert r.status_code == 404
    r = await o.post(
        f"/businesses/{w.gym}/resources",
        json={"resource_type": "knowledge_document", "resource_id": 987654321},
    )
    assert r.status_code in (404, 409)
    assert (await ob.get(f"/businesses/{w.gym_b}/connections")).json() == before
    mine = (await o.get(f"/businesses/{w.gym}/unassigned")).json()
    assert "B Secret" not in str(mine) and "8099999999" not in str(mine)
    assert (await o.get(f"/workflow/fetch/{w.agent_b}")).status_code in (403, 404)
    assert (await o.get("/workflow/fetch")).text.count("B Secret Agent") == 0


async def test_support_tickets_do_not_cross_organizations(w):
    o, ob = w.c["owner"], w.ob
    b_before = (await ob.get(f"/support/tickets/{w.ticket_b}")).json()
    r = await o.get(f"/support/tickets/{w.ticket_b}")
    assert r.status_code == 404 and "THEIRS-SECRET" not in r.text
    assert (
        await o.post(
            f"/support/tickets/{w.ticket_b}/replies", json={"body": "intruder"}
        )
    ).status_code == 404
    listing = (await o.get("/support/tickets")).text
    assert "B private ticket" not in listing and "THEIRS-SECRET" not in listing
    assert (await o.get("/support/tickets?status=open&page_size=100")).json()[
        "total"
    ] == 1
    assert (
        await ob.get(f"/support/tickets/{w.ticket_b}")
    ).json() == b_before  # no intruder reply
    assert (await ob.get(f"/support/tickets/{w.ticket_a}")).status_code == 404
    assert (
        await ob.post(
            f"/support/tickets/{w.ticket_a}/replies", json={"body": "intruder"}
        )
    ).status_code == 404


async def test_member_cannot_read_owners_billing_ticket(w):
    r = await w.c["sales1"].get(f"/support/tickets/{w.ticket_a}")
    assert r.status_code in (403, 404)


async def test_member_cannot_reply_to_owners_ticket(w):
    r = await w.c["viewer"].post(
        f"/support/tickets/{w.ticket_a}/replies", json={"body": "viewer says hi"}
    )
    assert r.status_code in (403, 404)


async def test_cross_org_user_cannot_use_our_ids_from_their_own_session(w):
    ob = w.ob
    for path in (
        f"/crm/contacts/{w.l1}",
        f"/crm/gym/members/{w.m1['contact_id']}",
        f"/crm/gym/memberships/{w.m1['membership_id']}",
        f"/businesses/{w.gym}",
        f"/support/tickets/{w.ticket_a}",
        f"/crm/appointments?contact_id={w.m1['contact_id']}",
    ):
        r = await ob.get(path)
        if r.status_code == 200 and "items" in r.json():
            assert r.json()["items"] == [], path
        else:
            assert r.status_code == 404, f"{path} -> {r.status_code}"
        assert (
            "Member One" not in r.text
            and "Lead One" not in r.text
            and "ours" not in r.text
        )
    assert (await w.c["owner"].get(f"/crm/gym/members/{w.m1['contact_id']}")).json()[
        "name"
    ] == "Member One"


async def test_trainer_sees_only_session_fields_of_their_member_and_no_money(w):
    t = w.c["trainer"]
    detail = (await t.get(f"/crm/gym/members/{w.m1['contact_id']}")).json()
    assert detail["name"] == "Member One" and detail["payments"] is None
    assert detail["email"] is None and detail["address"] is None
    assert (
        detail["emergency_contact_name"] is None
        and detail["emergency_contact_phone"] is None
    )
    assert all(m.get("price") is None for m in detail["memberships"])
    contact = (await t.get(f"/crm/contacts/{w.m1['contact_id']}")).json()
    assert contact["email"] is None and contact["custom_fields"] == {}
    # other trainers' members, payments and platform pages stay closed
    assert (await t.get(f"/crm/gym/members/{w.m2['contact_id']}")).status_code == 404
    for path in (
        "/crm/gym/payments",
        "/crm/gym/outstanding",
        "/organizations/billing/credits",
        "/organizations/subscription",
    ):
        assert (await t.get(path)).status_code == 403, path
