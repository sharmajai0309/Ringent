"""Business CRM on a real database, through the real routes and roles: tenant isolation,
record scope, duplicates, shifts and double booking, templates, the gym module, knowledge
collections, and the agent's CRM tool."""

import asyncio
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
from api.db.business_context import use_business
from api.db.models import AuditEventModel, KnowledgeBaseDocumentModel
from api.services.auth.depends import get_user
from api.services.crm import availability
from api.services.workflow.document_access import with_collection_documents
from api.services.workflow.tools import crm as crm_tool

pytestmark = pytest.mark.real_permissions

IST = ZoneInfo("Asia/Kolkata")
TABLES = (
    "crm_sync_jobs",
    "crm_field_mappings",
    "crm_external_links",
    "crm_connections",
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
    "knowledge_collections",
)


async def _user(tag: str, org_id: int, role: str):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"crm_u_{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"crm_u_{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


@pytest.fixture
async def world(setup_test_database):
    """Two organizations; A has an owner, a manager, a sales executive, a front desk, a
    trainer with a login and a viewer. B has an owner."""
    tag = uuid.uuid4().hex[:8]
    owner_a, _ = await db_client.get_or_create_user_by_provider_id(f"crm_u_oa{tag}")
    org_a, _ = await db_client.get_or_create_organization_by_provider_id(
        f"crm_o_a{tag}", owner_a.id
    )
    owner_b, _ = await db_client.get_or_create_user_by_provider_id(f"crm_u_ob{tag}")
    org_b, _ = await db_client.get_or_create_organization_by_provider_id(
        f"crm_o_b{tag}", owner_b.id
    )
    w = SimpleNamespace(org_a=org_a.id, org_b=org_b.id)
    w.owner = await _user(f"oa{tag}", org_a.id, "owner")
    w.owner_b = await _user(f"ob{tag}", org_b.id, "owner")
    for role in ("manager", "sales", "front_desk", "staff", "viewer"):
        setattr(w, role, await _user(f"{role}{tag}", org_a.id, role))
    # Each organization has one business; its members were assigned to it.
    w.biz_a = (
        await db_client.create_business_workspace(
            org_a.id, "Business A", user_id=w.owner.id
        )
    ).id
    w.biz_b = (
        await db_client.create_business_workspace(
            org_b.id, "Business B", user_id=w.owner_b.id
        )
    ).id
    for role in ("manager", "sales", "front_desk", "staff", "viewer"):
        await db_client.add_business_member(org_a.id, w.biz_a, getattr(w, role).id)
    yield w
    ids = [org_a.id, org_b.id]
    async with db_client.async_session() as session:
        for table in TABLES:
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id = ANY(:ids)"),
                {"ids": ids},
            )
        await session.execute(
            delete(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.organization_id.in_(ids)
            )
        )
        for table in ("business_workspace_members", "business_workspaces"):
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id = ANY(:ids)"),
                {"ids": ids},
            )
        await session.execute(
            delete(AuditEventModel).where(AuditEventModel.organization_id.in_(ids))
        )
        await session.commit()


@pytest.fixture
async def api():
    clients = {}

    def as_user(user, business=None):
        app.dependency_overrides[get_user] = lambda: user
        if "c" not in clients:
            clients["c"] = AsyncClient(
                transport=ASGITransport(app=app), base_url="http://t/api/v1"
            )
        clients["c"].headers.pop("X-Business-Id", None)
        if business is not None:
            clients["c"].headers["X-Business-Id"] = str(business)
        return clients["c"]

    yield as_user
    app.dependency_overrides.pop(get_user, None)
    if "c" in clients:
        await clients["c"].aclose()


def _future(days=1, hour=10, minute=0) -> datetime:
    d = datetime.now(IST).date() + timedelta(days=days)
    return datetime.combine(d, time(hour, minute), tzinfo=IST)


async def _contact(api, user, **body):
    r = await api(user).post("/crm/contacts", json={"name": "Asha", **body})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ isolation, roles


async def test_another_organization_sees_nothing(world, api):
    contact = await _contact(api, world.owner, phone="9876500001")
    other = api(world.owner_b)
    assert (await other.get(f"/crm/contacts/{contact['id']}")).status_code == 404
    assert (
        await other.patch(f"/crm/contacts/{contact['id']}", json={"name": "x"})
    ).status_code == 404
    assert (await other.delete(f"/crm/contacts/{contact['id']}")).status_code == 404
    assert (
        await other.post(f"/crm/contacts/{contact['id']}/notes", json={"text": "x"})
    ).status_code == 404
    listed = (await other.get("/crm/contacts")).json()
    assert contact["id"] not in [c["id"] for c in listed["items"]]
    booking = await other.post(
        "/crm/appointments",
        json={
            "contact_id": contact["id"],
            "starts_at": _future().isoformat(),
            "ends_at": (_future() + timedelta(hours=1)).isoformat(),
        },
    )
    assert booking.status_code == 404
    # The same number is a different person in another business.
    assert (
        await other.post("/crm/contacts", json={"name": "B", "phone": "9876500001"})
    ).status_code == 200


@pytest.mark.parametrize(
    ("role", "method", "path", "allowed"),
    [
        ("viewer", "get", "/crm/contacts", False),
        ("staff", "post", "/crm/contacts", False),
        ("front_desk", "post", "/crm/contacts", True),
        ("sales", "post", "/crm/stages", False),
        ("manager", "post", "/crm/stages", True),
        ("front_desk", "post", "/crm/staff", False),
        ("manager", "post", "/crm/staff", True),
        ("sales", "get", "/crm/connections", False),
        ("manager", "post", "/crm/connections/zoho/authorize", False),
        ("front_desk", "post", "/crm/templates/gym/install", False),
        ("staff", "get", "/crm/appointments", True),
    ],
)
async def test_roles_on_real_routes(world, api, role, method, path, allowed):
    body = {"name": "Nikhil" if "staff" in path else "N"} if method == "post" else None
    if path.endswith("/stages"):
        body = {"name": f"Stage {uuid.uuid4().hex[:4]}"}
    response = await getattr(api(getattr(world, role)), method)(
        path, **({"json": body} if body else {})
    )
    assert (response.status_code != 403) == allowed, response.text


async def test_sales_sees_only_what_is_assigned(world, api):
    mine = await _contact(
        api, world.manager, phone="9876500010", assigned_user_id=world.sales.id
    )
    theirs = await _contact(api, world.manager, phone="9876500011")
    sales = api(world.sales)
    ids = [c["id"] for c in (await sales.get("/crm/contacts")).json()["items"]]
    assert mine["id"] in ids and theirs["id"] not in ids
    assert (await sales.get(f"/crm/contacts/{theirs['id']}")).status_code == 404
    assert (
        await sales.patch(f"/crm/contacts/{theirs['id']}", json={"interest": "x"})
    ).status_code == 404
    # A lead sales creates is theirs, so they can still see it.
    created = await _contact(api, world.sales, phone="9876500012")
    assert created["assigned_user_id"] == world.sales.id
    # Assigning is for managers.
    r = await sales.patch(
        f"/crm/contacts/{mine['id']}", json={"assigned_user_id": world.front_desk.id}
    )
    assert r.status_code == 403
    # The owner can widen a member's scope.
    r = await api(world.owner).put(
        f"/organizations/team/members/{world.sales.id}/record-scope",
        json={"record_scope": "all"},
    )
    if (
        r.status_code != 404
    ):  # team routes need local auth; the test env may use another
        assert r.status_code == 204, r.text
        world.sales.__dict__.pop("_team_role", None)
        ids = [
            c["id"]
            for c in (await api(world.sales).get("/crm/contacts")).json()["items"]
        ]
        assert theirs["id"] in ids


async def test_duplicate_phone_is_refused_in_any_format(world, api):
    await _contact(api, world.owner, phone="+91 98765 00020")
    r = await api(world.owner).post(
        "/crm/contacts", json={"name": "Again", "phone": "09876500020"}
    )
    assert r.status_code == 409 and "contact #" in r.json()["detail"]
    assert (
        await api(world.owner).post("/crm/contacts", json={"name": "x", "phone": "12"})
    ).status_code == 400


async def test_lifecycle_and_stage_changes_leave_history(world, api):
    owner = api(world.owner)
    await owner.post("/crm/templates/gym/install")
    stages = (await owner.get("/crm/meta")).json()["stages"]
    joined = next(s for s in stages if s["outcome"] == "won")
    contact = await _contact(api, world.owner, phone="9876500030")
    r = await owner.patch(
        f"/crm/contacts/{contact['id']}", json={"stage_id": joined["id"]}
    )
    assert r.json()["lifecycle"] == "customer"
    await owner.post(
        f"/crm/contacts/{contact['id']}/notes", json={"text": "Wants mornings"}
    )
    kinds = [
        a["kind"]
        for a in (
            await owner.get(f"/crm/activities?contact_id={contact['id']}")
        ).json()["items"]
    ]
    assert {"created", "status_change", "note"} <= set(kinds)
    export = await owner.get("/crm/contacts/export")
    assert export.status_code == 200 and "Asha" in export.text


# --------------------------------------------------------------- shifts and bookings


async def _trainer(api, manager, name="Ravi", start=time(5), end=time(13)):
    staff = (
        await api(manager).post(
            "/crm/staff", json={"name": name, "job_title": "Trainer"}
        )
    ).json()
    shifts = [
        {"weekday": d, "start_time": start.isoformat(), "end_time": end.isoformat()}
        for d in range(7)
    ]
    r = await api(manager).put(f"/crm/staff/{staff['id']}/shifts", json=shifts)
    assert r.status_code == 200, r.text
    return staff


async def test_bookings_respect_shifts_leave_and_each_other(world, api):
    with patch.object(availability, "organization_tz", AsyncMock(return_value=IST)):
        trainer = await _trainer(api, world.manager)
        contact = await _contact(api, world.front_desk, phone="9876500040")
        desk = api(world.front_desk)

        def booking(start, minutes=60):
            return {
                "contact_id": contact["id"],
                "staff_id": trainer["id"],
                "kind": "trial",
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(minutes=minutes)).isoformat(),
            }

        late = await desk.post("/crm/appointments", json=booking(_future(hour=15)))
        assert late.status_code == 409 and "shift" in late.json()["detail"]
        ok = await desk.post("/crm/appointments", json=booking(_future(hour=7)))
        assert ok.status_code == 200, ok.text
        clash = await desk.post(
            "/crm/appointments", json=booking(_future(hour=7, minute=30))
        )
        assert clash.status_code == 409

        # Two bookings racing for one slot: the database lets exactly one through.
        racing = await asyncio.gather(
            desk.post("/crm/appointments", json=booking(_future(hour=9))),
            desk.post("/crm/appointments", json=booking(_future(hour=9))),
        )
        assert sorted(r.status_code for r in racing) == [200, 409]

        await api(world.manager).post(
            f"/crm/staff/{trainer['id']}/time-off",
            json={
                "starts_at": _future(hour=11).isoformat(),
                "ends_at": _future(hour=13).isoformat(),
                "reason": "Leave",
            },
        )
        on_leave = await desk.post("/crm/appointments", json=booking(_future(hour=11)))
        assert on_leave.status_code == 409 and "leave" in on_leave.json()["detail"]

        slots = (
            await desk.get(
                f"/crm/availability?day={_future().date()}&staff_id={trainer['id']}"
            )
        ).json()
        starts = {
            datetime.fromisoformat(s["starts_at"]).astimezone(IST).time() for s in slots
        }
        assert (
            time(7) not in starts and time(9) not in starts and time(11) not in starts
        )
        assert time(5) in starts and time(10) in starts

        # A trainer with a login sees the sessions given to them, and only records outcomes.
        staff_profile = await api(world.manager).patch(
            f"/crm/staff/{trainer['id']}", json={"user_id": world.staff.id}
        )
        assert staff_profile.status_code == 200
        mine = (await api(world.staff).get("/crm/appointments")).json()["items"]
        assert {a["id"] for a in mine} >= {ok.json()["id"]}
        move = await api(world.staff).patch(
            f"/crm/appointments/{ok.json()['id']}",
            json={"starts_at": _future(hour=8).isoformat()},
        )
        assert move.status_code == 403
        done = await api(world.staff).patch(
            f"/crm/appointments/{ok.json()['id']}", json={"status": "completed"}
        )
        assert done.status_code == 200 and done.json()["status"] == "completed"


async def test_overlapping_shifts_are_refused(world, api):
    staff = (await api(world.manager).post("/crm/staff", json={"name": "Meena"})).json()
    r = await api(world.manager).put(
        f"/crm/staff/{staff['id']}/shifts",
        json=[
            {"weekday": 0, "start_time": "05:00", "end_time": "13:00"},
            {"weekday": 0, "start_time": "12:00", "end_time": "17:00"},
        ],
    )
    assert r.status_code == 400


# ------------------------------------------------------------------------ templates


async def test_template_install_is_additive_and_shares_the_core(world, api):
    owner = api(world.owner)
    first = (await owner.post("/crm/templates/gym/install")).json()
    assert first["added"]["stages"] == 6 and first["template"]["installed_version"] == 2
    stages = (await owner.get("/crm/meta")).json()["stages"]
    await owner.patch(f"/crm/stages/{stages[0]['id']}", json={"name": "Fresh enquiry"})
    again = (await owner.post("/crm/templates/gym/install")).json()
    assert again["added"] == {"stages": 0, "lead_sources": 0, "custom_fields": 0}
    meta = (await owner.get("/crm/meta")).json()
    assert meta["stages"][0]["name"] == "Fresh enquiry"
    assert (
        meta["labels"]["contact"] == "Member" and "gym_memberships" in meta["modules"]
    )
    # A second vertical goes into its own business: it shares the CRM design (contacts,
    # stages, appointments) but none of the data, and the gym business keeps its stages.
    assert (await owner.post("/crm/templates/real_estate/install")).status_code == 409
    estate_biz = await db_client.create_business_workspace(
        world.org_a, "Estate", user_id=world.owner.id
    )
    estate_api = api(world.owner, estate_biz.id)
    estate = (await estate_api.post("/crm/templates/real_estate/install")).json()
    assert estate["added"]["stages"] >= 3
    estate_meta = (await estate_api.get("/crm/meta")).json()
    assert "site_visit" in estate_meta["appointment_kinds"]
    assert "trial_booked" not in {s["key"] for s in estate_meta["stages"]}
    assert (
        "site_visit"
        not in (await api(world.owner, world.biz_a).get("/crm/meta")).json()[
            "appointment_kinds"
        ]
    )


async def test_gym_module_needs_installing(world, api):
    assert (await api(world.owner_b).get("/crm/gym/dashboard")).status_code == 404


async def test_gym_memberships_dashboard_and_payment_privacy(world, api):
    owner = api(world.owner)
    await owner.post("/crm/templates/gym/install")
    plan = (
        await owner.post(
            "/crm/gym/plans",
            json={"name": "Monthly", "duration_days": 30, "price": "1500.00"},
        )
    ).json()
    member = await _contact(api, world.owner, phone="9876500050")
    start = date.today() - timedelta(days=10)
    m = await owner.post(
        "/crm/gym/memberships",
        json={
            "contact_id": member["id"],
            "plan_id": plan["id"],
            "starts_on": start.isoformat(),
            "payment_status": "paid",
        },
    )
    assert m.status_code == 200, m.text
    assert m.json()["ends_on"] == (start + timedelta(days=29)).isoformat()
    assert m.json()["price"] == "1500.00"
    assert (await owner.get(f"/crm/contacts/{member['id']}")).json()[
        "lifecycle"
    ] == "customer"
    dash = (await owner.get("/crm/gym/dashboard")).json()
    assert (
        dash["active_memberships"] == 1
        and dash["expiring_30d"] == 1
        and dash["total_members"] == 1
    )
    # The front desk sees memberships but not what was paid.
    desk = api(world.front_desk)
    row = (await desk.get("/crm/gym/memberships")).json()["items"][0]
    assert row["price"] is None and row["payment_status"] is None
    assert (await desk.get("/crm/gym/plans")).json()[0]["price"] is None
    assert (
        await desk.patch(
            f"/crm/gym/memberships/{row['id']}", json={"payment_status": "unpaid"}
        )
    ).status_code == 403
    expiring = (await owner.get("/crm/gym/memberships?expiring_within_days=30")).json()
    assert expiring["total"] == 1
    checkin = await desk.post("/crm/gym/attendance", json={"contact_id": member["id"]})
    assert checkin.status_code == 200
    assert (await owner.get("/crm/gym/dashboard")).json()["check_ins_today"] == 1


# ------------------------------------------------------------------ knowledge base


async def _doc(org_id: int, user_id: int) -> str:
    doc_uuid = str(uuid.uuid4())
    await db_client.create_document(
        organization_id=org_id,
        created_by=user_id,
        filename="plans.txt",
        file_size_bytes=10,
        file_hash=uuid.uuid4().hex,
        mime_type="text/plain",
        custom_metadata={"s3_key": f"knowledge_base/{org_id}/{doc_uuid}/plans.txt"},
        document_uuid=doc_uuid,
        retrieval_mode="full_document",
    )
    return doc_uuid


async def test_collections_resolve_to_documents_of_the_same_organization(world, api):
    owner = api(world.owner)
    mine = await _doc(world.org_a, world.owner.id)
    foreign = await _doc(world.org_b, world.owner_b.id)
    collection = (
        await owner.post("/knowledge-base/collections", json={"name": "Pricing"})
    ).json()
    r = await owner.put(
        f"/knowledge-base/collections/{collection['collection_uuid']}/documents",
        json={"document_uuids": [mine, foreign]},
    )
    assert r.json()["document_uuids"] == [mine]
    flow = {
        "nodes": [
            {
                "id": "1",
                "data": {
                    "document_uuids": [],
                    "collection_uuids": [collection["collection_uuid"]],
                },
            }
        ]
    }
    expanded = await with_collection_documents(flow, world.org_a)
    assert expanded["nodes"][0]["data"]["document_uuids"] == [mine]
    assert flow["nodes"][0]["data"]["document_uuids"] == []  # input untouched
    # Another organization naming this collection gets nothing from it.
    assert (await with_collection_documents(flow, world.org_b))["nodes"][0]["data"][
        "document_uuids"
    ] == []
    assert (await api(world.owner_b).get("/knowledge-base/collections")).json() == []
    # The front desk may read knowledge but not change it.
    assert (
        await api(world.front_desk).post(
            "/knowledge-base/collections", json={"name": "x"}
        )
    ).status_code == 403


# ------------------------------------------------------------------- agent CRM tool


def _tool(*operations, **config):
    return SimpleNamespace(
        name="Gym CRM",
        tool_uuid="t-1",
        definition={
            "type": "crm",
            "config": {
                "operations": list(operations),
                "appointment_kind": "trial",
                "appointment_minutes": 60,
                **config,
            },
        },
    )


async def test_agent_finds_creates_books_and_follows_up(world, api):
    with patch.object(availability, "organization_tz", AsyncMock(return_value=IST)):
        await api(world.owner).post("/crm/templates/gym/install")
        trainer = await _trainer(api, world.manager, name="Kiran")
        tool = _tool(
            "find_customer",
            "create_lead",
            "check_availability",
            "book_appointment",
            "create_follow_up",
            "update_lead_status",
            "membership_status",
            follow_up_user_id=world.sales.id,
        )
        call = crm_tool.call_context(
            world.org_a,
            None,
            {
                "provider": "twilio",
                "direction": "inbound",
                "caller_number": "+919876500060",
            },
        )
        run = crm_tool.run_crm_operation

        assert (await run(tool, "find_customer", {}, call))["status"] == "not_found"
        lead = await run(
            tool,
            "create_lead",
            {
                "name": "Priya Sharma",
                "interest": "weight loss",
                "organization_id": world.org_b,
            },
            call,
        )
        assert lead["status"] == "created"
        found = await run(tool, "find_customer", {}, call)
        assert found["status"] == "found" and found["contact_id"] == lead["contact_id"]
        assert "phone" not in found and "email" not in found
        assert (await run(tool, "create_lead", {"name": "Priya"}, call))[
            "status"
        ] == "already_exists"

        slots = await run(
            tool, "check_availability", {"date": _future().date().isoformat()}, call
        )
        slot = slots["slots"][0]
        booking = {
            "contact_id": lead["contact_id"],
            "starts_at": slot["starts_at"],
            "staff_id": slot["staff_id"],
        }
        first = await run(tool, "book_appointment", booking, call)
        again = await run(tool, "book_appointment", booking, call)
        assert (
            first["status"] == "booked"
            and again["appointment_id"] == first["appointment_id"]
        )
        assert slot["staff_id"] == trainer["id"]

        task = await run(
            tool,
            "create_follow_up",
            {"contact_id": lead["contact_id"], "what": "Call about plans"},
            call,
        )
        task_again = await run(
            tool,
            "create_follow_up",
            {"contact_id": lead["contact_id"], "what": "call about plans"},
            call,
        )
        assert task["task_id"] == task_again["task_id"]
        tasks = (await api(world.sales).get("/crm/tasks?mine=true")).json()["items"]
        assert task["task_id"] in [t["id"] for t in tasks]

        moved = await run(
            tool,
            "update_lead_status",
            {"contact_id": lead["contact_id"], "stage": "trial booked"},
            call,
        )
        assert moved["status"] == "updated"

        # The lead belongs to the call's organization, whatever the model passed.
        assert (
            await api(world.owner_b).get(f"/crm/contacts/{lead['contact_id']}")
        ).status_code == 404
        # Another organization's call cannot touch it.
        other = crm_tool.call_context(world.org_b, None, {})
        assert (
            await run(
                tool,
                "update_lead_status",
                {"contact_id": lead["contact_id"], "stage": "x"},
                other,
            )
        )["status"] == "error"
        # Not enabled means not callable.
        assert (await run(_tool("find_customer"), "create_lead", {"name": "x"}, call))[
            "status"
        ] == "error"

        # Membership details only after the caller gives the whole name on record.
        owner = api(world.owner)
        plan = (
            await owner.post(
                "/crm/gym/plans", json={"name": "Quarterly", "duration_days": 90}
            )
        ).json()
        await owner.post(
            "/crm/gym/memberships",
            json={
                "contact_id": lead["contact_id"],
                "plan_id": plan["id"],
                "starts_on": date.today().isoformat(),
            },
        )
        # A name (or the caller id) proves nothing: private details need a one-time code checked by the
        # backend inside a call (api/tests/gym_sim/test_fix_identity.py). This test call has no run.
        for args in (
            {"contact_id": lead["contact_id"], "name_on_record": "priya sharma"},
            {"contact_id": lead["contact_id"]},
        ):
            refused = await run(tool, "membership_status", args, call)
            assert refused["status"] == "not_verified" and "ends_on" not in refused


async def test_web_callers_are_asked_for_a_number(world):
    tool = _tool("find_customer")
    web = crm_tool.call_context(
        world.org_a, None, {"provider": "webrtc", "caller_number": "+919876500070"}
    )
    assert (await crm_tool.run_crm_operation(tool, "find_customer", {}, web))[
        "status"
    ] == "need_phone"


async def test_a_member_who_leaves_hands_their_records_back(world, api):
    from api.services.auth import account

    contact = await _contact(
        api, world.manager, phone="9876500080", assigned_user_id=world.sales.id
    )
    owner = await db_client.get_user_by_id(world.owner.id)
    await account.remove_member(
        organization_id=world.org_a, actor=owner, user_id=world.sales.id
    )
    with use_business(world.biz_a):
        after = await db_client.get_crm_contact(world.org_a, contact["id"])
    assert after.assigned_user_id is None
