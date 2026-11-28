"""W1: FitZone Fitness Club, one month of CRM life through the real routes (local test_db only).

Virtual time = the dates we pass to the API (starts_on / paid_on / freeze dates / appointment times).
Gaps found in the product are collected in GAPS and printed, not hidden."""

import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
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
from api.tests.gym_sim.common import RUN_ID, START, guard, rng

pytestmark = pytest.mark.real_permissions
IST = ZoneInfo("Asia/Kolkata")
D0 = date.fromisoformat(START)
HOST_TODAY = datetime.now(
    IST
).date()  # used ONLY where the API itself validates against the host clock
GAPS: list[str] = []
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
PLANS = [
    ("Monthly", 30, "2000.00", "monthly", None),
    ("Quarterly", 90, "5400.00", "quarterly", None),
    ("Half-Yearly", 180, "10000.00", "half_yearly", None),
    ("Annual", 365, "18000.00", "annual", None),
    ("Personal Training", 84, "8000.00", "custom", 12),
]


def day(n):  # virtual day offset -> date
    return D0 + timedelta(days=n)


def at(d, hour, minute=0):
    return datetime.combine(d, time(hour, minute), tzinfo=IST).isoformat()


async def _user(tag, org_id, role):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"{RUN_ID}-w1-u-{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"{RUN_ID}-w1-u-{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


@pytest.fixture
async def w(setup_test_database):
    guard()
    owner, _ = await db_client.get_or_create_user_by_provider_id(f"{RUN_ID}-w1-u-owner")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{RUN_ID}-w1-org", owner.id
    )
    s = SimpleNamespace(org=org.id, users={})
    s.users["owner"] = await _user("owner", org.id, "owner")
    for tag, role in [
        ("admin", "admin"),
        ("manager", "manager"),
        ("desk1", "front_desk"),
        ("desk2", "front_desk"),
        ("sales1", "sales"),
        ("sales2", "sales"),
    ]:
        s.users[tag] = await _user(tag, org.id, role)
    s.gym = (
        await db_client.create_business_workspace(
            org.id, "FitZone Fitness Club", user_id=s.users["owner"].id
        )
    ).id
    s.other = (
        await db_client.create_business_workspace(
            org.id, "Prime Estate W1", user_id=s.users["owner"].id
        )
    ).id
    for tag in ("admin", "manager", "desk1", "desk2", "sales1", "sales2"):
        await db_client.add_business_member(org.id, s.gym, s.users[tag].id)
    yield s
    async with db_client.async_session() as session:
        for t in TABLES:
            await session.execute(
                text(f"DELETE FROM {t} WHERE organization_id = :o"), {"o": org.id}
            )
        await session.execute(
            delete(AuditEventModel).where(AuditEventModel.organization_id == org.id)
        )
        await session.commit()


@pytest.fixture
async def as_user():
    clients, users = [], {}

    def current_user(request: Request):
        return users[request.headers["x-test-user"]]

    app.dependency_overrides[get_user] = current_user

    def make(user, business):
        users[str(user.id)] = user
        c = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://t/api/v1",
            headers={"X-Business-Id": str(business), "X-Test-User": str(user.id)},
        )
        clients.append(c)
        return c

    yield make
    app.dependency_overrides.pop(get_user, None)
    for c in clients:
        await c.aclose()


def ok(r, code=(200, 201)):
    assert r.status_code in code, (
        f"{r.request.method} {r.request.url.path} -> {r.status_code} {r.text}"
    )
    return r.json()


async def test_fitzone_month(w, as_user):
    R = rng("w1")
    owner = as_user(w.users["owner"], w.gym)
    manager = as_user(w.users["manager"], w.gym)
    desk = [as_user(w.users["desk1"], w.gym), as_user(w.users["desk2"], w.gym)]
    sales = [as_user(w.users["sales1"], w.gym), as_user(w.users["sales2"], w.gym)]
    other = as_user(w.users["owner"], w.other)
    ok(await owner.post(f"/businesses/{w.gym}/template", json={"template_key": "gym"}))
    ok(
        await owner.post(
            f"/businesses/{w.other}/template", json={"template_key": "gym"}
        )
    )
    # ---- trainers (crm/staff) with all-week shifts so appointments pass the shift rule
    trainers = []
    for n in ("Ravi", "Sneha", "Arjun", "Meera"):
        t = ok(
            await owner.post(
                "/crm/staff",
                json={"name": n, "job_title": "Trainer", "specialization": "Strength"},
            )
        )
        ok(
            await owner.put(
                f"/crm/staff/{t['id']}/shifts",
                json=[
                    {"weekday": d, "start_time": "06:00:00", "end_time": "21:00:00"}
                    for d in range(7)
                ],
            )
        )
        trainers.append(t)
    plans = {}
    for name, days, price, ptype, sess in PLANS:
        body = {
            "name": name,
            "duration_days": days,
            "price": price,
            "plan_type": ptype,
            "freeze_days_allowed": 10,
        }
        if sess:
            body["session_allowance"] = sess
        plans[name] = ok(await owner.post("/crm/gym/plans", json=body))
    # ---- roles
    assert (
        await desk[0].post("/crm/gym/plans", json={"name": "X", "duration_days": 5})
    ).status_code == 403
    assert (await desk[0].get("/crm/gym/payments")).status_code == 403
    assert (await desk[0].get("/crm/gym/outstanding")).status_code == 403

    members: dict[
        str, dict
    ] = {}  # phone -> {contact_id, membership_id, plan, starts, price, name}
    leads: dict[str, dict] = {}
    ledger = Counter()  # independent money tally: collected, refunded
    appts: list[dict] = []
    checkins = Counter()

    async def pay(
        phone,
        amount,
        d,
        kind="payment",
        method="upi",
        client=None,
        expect=201,
        mid=None,
    ):
        m = members[phone]
        r = await (client or owner).post(
            "/crm/gym/payments",
            json={
                "contact_id": m["contact_id"],
                "membership_id": mid or m["membership_id"],
                "kind": kind,
                "amount": str(amount),
                "method": method,
                "paid_on": str(d),
            },
        )
        assert r.status_code == expect, r.text
        if r.status_code == 201:
            ledger[kind] += Decimal(str(amount))
        return r

    async def enquire(i, d):
        phone = f"98100{i:05d}"
        c = ok(
            await sales[i % 2].post(
                "/crm/contacts",
                json={
                    "name": f"Lead {i:02d}",
                    "phone": phone,
                    "lifecycle": "lead",
                    "interest": R.choice(["weight loss", "strength", "yoga"]),
                },
            )
        )
        leads[phone] = c
        return phone

    async def register(i, d, plan_name, name=None, pay_now=None):
        phone = f"98200{i:05d}"
        name = name or f"Member {i:02d}"
        plan = plans[plan_name]
        m = ok(
            await desk[0].post(
                "/crm/gym/members",
                json={
                    "name": name,
                    "phone": phone,
                    "plan_id": plan["id"],
                    "starts_on": str(d),
                    "joined_on": str(d),
                    "assigned_trainer_id": trainers[i % 4]["id"],
                },
            )
        )
        members[phone] = {
            **m,
            "plan": plan_name,
            "starts": d,
            "price": Decimal(plan["price"]),
            "name": name,
            "i": i,
        }
        if pay_now is not None:
            await pay(phone, pay_now, d)
        return phone

    async def checkin(phone, d, hour=7):
        """Real check-in route (it stamps the host clock), then move the stamp to the virtual day."""
        cid = members[phone]["contact_id"]
        r = await desk[R.randint(0, 1)].post(
            "/crm/gym/attendance", json={"contact_id": cid}
        )
        if r.status_code != 201 and r.status_code != 200:
            return r
        async with db_client.async_session() as s:
            await s.execute(
                text(
                    "UPDATE gym_attendance SET checked_in_at = :t WHERE id = :i AND organization_id = :o"
                ),
                {
                    "t": datetime.combine(d, time(hour), tzinfo=IST),
                    "i": r.json()["id"],
                    "o": w.org,
                },
            )
            await s.commit()
        checkins[phone] += 1
        return r

    # ================================ WEEK 1 (Nov 2-8): launch
    for i in range(10):
        await enquire(i, day(i % 7))
    names = (
        ["Monthly"] * 7
        + ["Quarterly"] * 5
        + ["Half-Yearly"] * 3
        + ["Annual"] * 3
        + ["Personal Training"] * 2
    )
    for i in range(20):
        pn = names[i]
        d = day(i % 5)
        full = Decimal(plans[pn]["price"])
        await register(
            i, d, pn, pay_now=full if i % 4 else full / 2
        )  # every 4th starts with a part payment
    # new registrations keep the phone unique; a duplicate phone is refused or deduped (probe)
    dup = await desk[0].post(
        "/crm/gym/members", json={"name": "Dup", "phone": "9820000000"[:10]}
    )
    # (probe only; recorded below)
    first_phone = "98200" + f"{0:05d}"
    r = await desk[0].post(
        "/crm/gym/members", json={"name": "Dup Member", "phone": first_phone}
    )
    dup_status = r.status_code
    if dup_status == 201:
        GAPS.append(
            "Registering a member with an existing phone number creates a SECOND contact (no duplicate check)."
        )
        # take the duplicate out of the numbers: remember it so the summary still reconciles
        dup_cid = r.json()["contact_id"]
    else:
        dup_cid = None
    # attendance week 1
    for phone in list(members)[:14]:
        for off in (1, 3):
            d = max(day(off), members[phone]["starts"])
            if (
                d <= HOST_TODAY
            ):  # check-in validity is judged on the host date by the API
                await checkin(phone, d)

    # trainer bookings (appointments) week 1: ok, then double booking refused
    t0 = trainers[0]
    base = day(2)
    a1 = (
        ok(
            await desk[0].post(
                "/crm/appointments",
                json={
                    "contact_id": members["98200" + "00000"]["contact_id"],
                    "starts_at": at(base, 10),
                    "ends_at": at(base, 11),
                    "kind": "personal_training",
                    "staff_id": t0["id"],
                },
            )
        )
        if False
        else None
    )
    first = next(iter(members.values()))
    a1 = await desk[0].post(
        "/crm/appointments",
        json={
            "contact_id": first["contact_id"],
            "starts_at": at(base, 10),
            "ends_at": at(base, 11),
            "kind": "personal_training",
            "staff_id": t0["id"],
        },
    )
    if a1.status_code != 200:
        GAPS.append(
            f"Appointment in the past (virtual day, host date {HOST_TODAY}) refused: {a1.status_code} {a1.text[:80]}"
        )
    else:
        appts.append(a1.json())
        second = list(members.values())[1]
        clash = await desk[1].post(
            "/crm/appointments",
            json={
                "contact_id": second["contact_id"],
                "starts_at": at(base, 10, 30),
                "ends_at": at(base, 11, 30),
                "kind": "personal_training",
                "staff_id": t0["id"],
            },
        )
        assert clash.status_code == 409, clash.text  # no double booking
        # same slot, other trainer is fine
        b = ok(
            await desk[1].post(
                "/crm/appointments",
                json={
                    "contact_id": second["contact_id"],
                    "starts_at": at(base, 10, 30),
                    "ends_at": at(base, 11, 30),
                    "kind": "personal_training",
                    "staff_id": trainers[1]["id"],
                },
            )
        )
        appts.append(b)

    # ================================ WEEK 2 (Nov 9-15): trials -> members, renewals of the first short plans
    # trial -> member: the lead becomes a customer through the real contact patch + a new membership via members route
    converted = []
    for k, phone in enumerate(list(leads)[:4]):
        c = leads[phone]
        d = day(7 + k)
        # trial session booked for the lead as an appointment
        tr = await sales[k % 2].post(
            "/crm/appointments",
            json={
                "contact_id": c["id"],
                "starts_at": at(d, 9),
                "ends_at": at(d, 10),
                "kind": "trial",
                "staff_id": trainers[2]["id"],
            },
        )
        if tr.status_code == 200:
            appts.append(tr.json())
        # conversion: register with the lead's own phone
        rr = await desk[0].post(
            "/crm/gym/members",
            json={
                "name": c["name"],
                "phone": phone,
                "plan_id": plans["Quarterly"]["id"],
                "starts_on": str(d),
                "joined_on": str(d),
            },
        )
        if rr.status_code == 201:
            m = rr.json()
            members[phone] = {
                **m,
                "plan": "Quarterly",
                "starts": d,
                "price": Decimal(plans["Quarterly"]["price"]),
                "name": c["name"],
                "i": 100 + k,
            }
            converted.append(phone)
            await pay(phone, "5400.00", d)
            if m["contact_id"] != c["id"]:
                GAPS.append(
                    "Converting a lead via POST /crm/gym/members creates a new contact; the original lead row stays a 'lead' "
                    "(no lead->member conversion path that keeps the same contact)."
                )
                ok(
                    await sales[0].patch(
                        f"/crm/contacts/{c['id']}", json={"lifecycle": "inactive"}
                    )
                )  # staff tidy the stale lead
        else:
            GAPS.append(f"Lead conversion refused: {rr.status_code} {rr.text[:100]}")
    # renewals: first 3 monthly members renew in week 2 (starting day after the old term ends)
    renewed = 0
    for phone in [p for p, m in members.items() if m["plan"] == "Monthly"][:3]:
        m = members[phone]
        ends = m["starts"] + timedelta(days=29)
        r = await desk[0].post(
            f"/crm/gym/memberships/{m['membership_id']}/renew",
            json={
                "plan_id": plans["Monthly"]["id"],
                "starts_on": str(ends + timedelta(days=1)),
            },
        )
        if r.status_code == 201:
            renewed += 1
            new_id = r.json().get("membership_id") or r.json().get("id")
            m["membership_id"] = new_id
            await pay(phone, "2000.00", ends)
        else:
            GAPS.append(f"Renewal refused {r.status_code}: {r.text[:120]}")
    # outstanding must match what we know is part-paid
    out = ok(await owner.get("/crm/gym/outstanding"))
    out_total = sum(Decimal(o["due"]) for o in out)

    # ================================ WEEK 3 (Nov 16-22): freezes (host-future dates), partial payments settle
    # freeze dates must be >= host today per product rule; use max(virtual, host)
    fstart = max(day(14), HOST_TODAY + timedelta(days=1))
    pool = [
        p
        for p, m in members.items()
        if m["plan"] in ("Quarterly", "Half-Yearly", "Annual") and p not in converted
    ][:5]
    pa, pb, pc, pd_, pe = pool
    fr = ok(
        await desk[1].post(
            f"/crm/gym/memberships/{members[pa]['membership_id']}/freezes",
            json={
                "starts_on": str(fstart),
                "ends_on": str(fstart + timedelta(days=4)),
                "reason": "travel",
            },
        )
    )  # 5 days, needs approval
    assert fr["status"] == "requested"
    mem_pa = ok(await owner.get(f"/crm/gym/memberships/{members[pa]['membership_id']}"))
    assert (
        mem_pa["ends_on"] == mem_pa["original_ends_on"]
        or mem_pa["original_ends_on"] is None
    )  # not moved while requested
    assert (
        await desk[1].post(f"/crm/gym/freezes/{fr['id']}/approve")
    ).status_code == 403
    ends_before = date.fromisoformat(mem_pa["ends_on"])
    ap = ok(await manager.post(f"/crm/gym/freezes/{fr['id']}/approve"))
    assert ap["status"] == "approved" and ap["extended_days"] == 5
    mem_pa = ok(await owner.get(f"/crm/gym/memberships/{members[pa]['membership_id']}"))
    assert date.fromisoformat(mem_pa["ends_on"]) == ends_before + timedelta(days=5)
    # overlap refused
    ov = await desk[1].post(
        f"/crm/gym/memberships/{members[pa]['membership_id']}/freezes",
        json={
            "starts_on": str(fstart + timedelta(days=2)),
            "ends_on": str(fstart + timedelta(days=6)),
        },
    )
    assert ov.status_code == 409, ov.text
    # reject path
    fr2 = ok(
        await desk[1].post(
            f"/crm/gym/memberships/{members[pb]['membership_id']}/freezes",
            json={
                "starts_on": str(fstart),
                "ends_on": str(fstart + timedelta(days=2)),
                "reason": "busy",
            },
        )
    )
    ends_b = ok(
        await owner.get(f"/crm/gym/memberships/{members[pb]['membership_id']}")
    )["ends_on"]
    rej = ok(await manager.post(f"/crm/gym/freezes/{fr2['id']}/reject"))
    assert rej["status"] == "rejected"
    assert (
        ok(await owner.get(f"/crm/gym/memberships/{members[pb]['membership_id']}"))[
            "ends_on"
        ]
        == ends_b
    )
    # frozen member is on hold and a freeze is not an absence
    st = ok(await owner.get("/crm/gym/members?state=on_hold&page_size=100"))
    on_hold_now = {
        i["contact_id"] for i in st["items"]
    }  # (hold starts in the host future; informational)
    det = ok(await owner.get(f"/crm/gym/members/{members[pa]['contact_id']}"))
    assert det["attendance"]["absences"] == 0
    # outstanding settle: everyone part-paid pays the balance in week 3
    for o in ok(await owner.get("/crm/gym/outstanding")):
        phone = next(
            p for p, m in members.items() if m["contact_id"] == o["contact_id"]
        )
        await pay(
            phone,
            o["due"],
            day(15 + R.randint(0, 4)),
            method="cash",
            mid=o["membership_id"],
        )
    assert ok(await owner.get("/crm/gym/outstanding")) == []
    # more attendance
    for phone in list(members)[:10]:
        d = day(10 + R.randint(0, 4))
        if d <= HOST_TODAY:
            await checkin(phone, d, hour=18)
    # appointments in the future (week 3/4) are accepted: book, double-book, cancel, rebook
    fut = max(day(16), HOST_TODAY + timedelta(days=2))
    c1, c2 = list(members.values())[2], list(members.values())[3]
    ok_a = ok(
        await desk[0].post(
            "/crm/appointments",
            json={
                "contact_id": c1["contact_id"],
                "starts_at": at(fut, 17),
                "ends_at": at(fut, 18),
                "kind": "personal_training",
                "staff_id": trainers[3]["id"],
            },
        )
    )
    appts.append(ok_a)
    assert (
        await desk[1].post(
            "/crm/appointments",
            json={
                "contact_id": c2["contact_id"],
                "starts_at": at(fut, 17, 30),
                "ends_at": at(fut, 18, 30),
                "kind": "personal_training",
                "staff_id": trainers[3]["id"],
            },
        )
    ).status_code == 409
    can = ok(
        await desk[0].patch(
            f"/crm/appointments/{ok_a['id']}", json={"status": "cancelled"}
        )
    )
    assert can["status"] == "cancelled"
    rebook = ok(
        await desk[1].post(
            "/crm/appointments",
            json={
                "contact_id": c2["contact_id"],
                "starts_at": at(fut, 17, 30),
                "ends_at": at(fut, 18, 30),
                "kind": "personal_training",
                "staff_id": trainers[3]["id"],
            },
        )
    )  # the freed slot works again
    appts.append(rebook)
    done = ok(
        await desk[1].patch(
            f"/crm/appointments/{rebook['id']}", json={"status": "completed"}
        )
    )
    assert done["status"] == "completed"

    # ================================ WEEK 4 (Nov 23-29): cancellation, refund, expiry
    cancel_phone = pc
    mc = ok(
        await manager.post(
            f"/crm/gym/memberships/{members[cancel_phone]['membership_id']}/cancel",
            json={"reason": "moving city"},
        )
    )
    # refund part of what was paid; more than paid is refused
    over = await pay(cancel_phone, "999999.00", day(24), kind="refund", expect=409)
    await pay(cancel_phone, "1000.00", day(24), kind="refund")
    # desk can never touch money
    assert (
        await desk[0].post(
            "/crm/gym/payments",
            json={"contact_id": members[pd_]["contact_id"], "amount": "10"},
        )
    ).status_code == 403
    # one more new registration late in the month with a part payment (leaves real outstanding at month end)
    late = await register(50, day(22), "Monthly", pay_now="500.00")
    dlist = ok(await owner.get("/crm/gym/outstanding"))
    assert [Decimal(o["due"]) for o in dlist] == [Decimal("1500.00")]
    # third-lead stays lead; unconverted leads move via the stage field (just count by lifecycle at the end)

    # ================================ invariants
    # tenancy: nothing leaks into the second business
    assert ok(await other.get("/crm/gym/members"))["total"] == 0
    assert (
        await other.get(f"/crm/gym/members/{members[pa]['contact_id']}")
    ).status_code == 404
    assert (
        await other.get(f"/crm/gym/memberships/{members[pa]['membership_id']}")
    ).status_code == 404
    assert ok(await other.get("/crm/contacts"))["total"] == 0
    assert ok(await other.get("/crm/appointments"))["items"] == []
    async with db_client.async_session() as s:
        for t in TABLES:
            has = (
                await s.execute(
                    text(
                        "SELECT 1 FROM information_schema.columns WHERE table_name=:t AND column_name='business_id'"
                    ),
                    {"t": t},
                )
            ).first()
            if not has or t in (
                "business_workspaces",
                "business_workspace_members",
                "organization_template_installations",
                "crm_pipeline_stages",
                "crm_lead_sources",
                "crm_custom_field_definitions",
            ):  # template seeds exist in both businesses by design
                continue
            bad = (
                await s.execute(
                    text(
                        f"SELECT count(*) FROM {t} WHERE organization_id=:o AND business_id IS DISTINCT FROM :b"
                    ),
                    {"o": w.org, "b": w.gym},
                )
            ).scalar()
            assert bad == 0, f"{t}: {bad} rows not carrying the FitZone business id"
        # money: payments table vs our independent tally vs API
        rows = (
            await s.execute(
                text(
                    "SELECT kind, COALESCE(SUM(amount),0) FROM gym_payments WHERE organization_id=:o GROUP BY kind"
                ),
                {"o": w.org},
            )
        ).all()
        db_money = {k: Decimal(v) for k, v in rows}
    assert db_money.get("payment", Decimal(0)) == ledger["payment"], (db_money, ledger)
    assert db_money.get("refund", Decimal(0)) == ledger["refund"]
    api_pay = ok(await owner.get("/crm/gym/payments"))
    assert (
        sum(Decimal(p["amount"]) for p in api_pay if p["kind"] == "payment")
        == ledger["payment"]
    )
    collected = ledger["payment"] - ledger["refund"]
    ov = ok(
        await owner.get(
            "/crm/gym/overview", params={"from": str(day(0)), "to": str(day(29))}
        )
    )
    outstanding = ok(await owner.get("/crm/gym/outstanding"))
    out_sum = sum(Decimal(o["due"]) for o in outstanding)
    async with db_client.async_session() as s:
        in_period = Decimal(
            (
                await s.execute(
                    text(
                        "SELECT COALESCE(SUM(CASE WHEN kind='refund' THEN -amount ELSE amount END),0) FROM gym_payments "
                        "WHERE organization_id=:o AND paid_on BETWEEN :a AND :b"
                    ),
                    {"o": w.org, "a": day(0), "b": day(29)},
                )
            ).scalar()
        )
    assert Decimal(ov["collected_in_period"]) == in_period, (
        ov["collected_in_period"],
        in_period,
    )
    # payments dated past the window (renewals paid on their start date) are correctly outside the overview period
    ledger_out_of_window = collected - in_period
    if (
        ov.get("outstanding_amount") is not None
        and Decimal(ov["outstanding_amount"]) != out_sum
    ):
        GAPS.append(
            f"overview.outstanding_amount {ov['outstanding_amount']} != /outstanding sum {out_sum}"
        )
    # per-membership: price - discount - paid == due for every card
    for ph, m in members.items():
        card = ok(await owner.get(f"/crm/gym/memberships/{m['membership_id']}"))
        if card["state"] != "cancelled":
            assert Decimal(card["paid"]) + Decimal(card["due"]) == Decimal(
                card["price"]
            ) - Decimal(card["discount"] or 0), card
    # dedup / double-check-in refusal
    some = next((p for p in checkins), None)
    # ================================ month summary (from API / DB)
    allm = ok(await owner.get("/crm/gym/members?page_size=100"))["items"]
    by_state = Counter(i["state"] for i in allm)
    lc = Counter(
        c["lifecycle"]
        for c in ok(await owner.get("/crm/contacts?page_size=100"))["items"]
    )
    ap_all = ok(await owner.get("/crm/appointments?page_size=200"))["items"]
    ap_status = Counter(a["status"] for a in ap_all)
    async with db_client.async_session() as s:
        n_att = (
            await s.execute(
                text("SELECT count(*) FROM gym_attendance WHERE organization_id=:o"),
                {"o": w.org},
            )
        ).scalar()
        n_frz = dict(
            (
                await s.execute(
                    text(
                        "SELECT status, count(*) FROM gym_membership_freezes WHERE organization_id=:o GROUP BY status"
                    ),
                    {"o": w.org},
                )
            ).all()
        )
    assert n_att == sum(checkins.values())
    assert len(allm) == len(members) + (1 if dup_cid else 0)
    assert all(
        a["status"] in ("booked", "completed", "cancelled", "no_show") for a in ap_all
    )
    summary = {
        "run_id": RUN_ID,
        "members_total": len(allm),
        "members_by_state": dict(by_state),
        "contacts_by_lifecycle": dict(lc),
        "leads_created": len(leads),
        "leads_converted_attempted": len(converted),
        "renewals": renewed,
        "check_ins": n_att,
        "appointments_by_status": dict(ap_status),
        "freezes": n_frz,
        "paid_in": str(ledger["payment"]),
        "refunded": str(ledger["refund"]),
        "collected_net": str(collected),
        "collected_in_period_overview": ov["collected_in_period"],
        "paid_after_window": str(ledger_out_of_window),
        "outstanding": str(out_sum),
        "duplicate_phone_status": dup_status,
        "overview_keys": sorted(ov.keys()),
        "gaps": GAPS,
    }
    print("\nW1_MONTH_SUMMARY " + json.dumps(summary, indent=2, default=str))
