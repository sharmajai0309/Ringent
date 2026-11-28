"""Business workspaces on a real database: two businesses in one organization stay apart
(routes, data layer hooks and database keys), access follows assignment, and templates
install per business."""

import re
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text
from sqlalchemy.exc import IntegrityError

from api.app import app
from api.db import db_client
from api.db.business_context import BusinessContextError, unscoped, use_business
from api.db.crm_models import CrmContactModel, GymMembershipModel
from api.db.models import AuditEventModel
from api.services.auth.depends import get_user

pytestmark = pytest.mark.real_permissions

TABLES = (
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
    "business_workspace_members",
    "business_workspaces",
)


async def _user(tag: str, org_id: int, role: str):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"bw_u_{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"bw_u_{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


@pytest.fixture
async def world(setup_test_database):
    """Organization A: an owner, a manager, and a front-desk member who is assigned to the
    gym only. Gym and real estate are two businesses of A. Organization B has one."""
    tag = uuid.uuid4().hex[:8]
    ua, _ = await db_client.get_or_create_user_by_provider_id(f"bw_u_oa{tag}")
    org_a, _ = await db_client.get_or_create_organization_by_provider_id(
        f"bw_o_a{tag}", ua.id
    )
    ub, _ = await db_client.get_or_create_user_by_provider_id(f"bw_u_ob{tag}")
    org_b, _ = await db_client.get_or_create_organization_by_provider_id(
        f"bw_o_b{tag}", ub.id
    )
    w = SimpleNamespace(org_a=org_a.id, org_b=org_b.id)
    w.owner = await _user(f"oa{tag}", org_a.id, "owner")
    w.owner_b = await _user(f"ob{tag}", org_b.id, "owner")
    w.desk = await _user(f"desk{tag}", org_a.id, "front_desk")
    w.gym = (
        await db_client.create_business_workspace(
            org_a.id, "FitZone Gym", user_id=w.owner.id
        )
    ).id
    w.estate = (
        await db_client.create_business_workspace(
            org_a.id, "Prime Estate Realty", user_id=w.owner.id
        )
    ).id
    w.other = (
        await db_client.create_business_workspace(
            org_b.id, "Other Co", user_id=w.owner_b.id
        )
    ).id
    await db_client.add_business_member(org_a.id, w.gym, w.desk.id)  # gym only
    yield w
    ids = [org_a.id, org_b.id]
    async with db_client.async_session() as session:
        for table in TABLES:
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
    clients = []

    def as_user(user, business=None):
        # A new client per call, so two clients for two businesses can be used together.
        app.dependency_overrides[get_user] = lambda: user
        headers = {"X-Business-Id": str(business)} if business is not None else {}
        client = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://t/api/v1",
            headers=headers,
        )
        clients.append(client)
        return client

    yield as_user
    app.dependency_overrides.pop(get_user, None)
    for client in clients:
        await client.aclose()


async def _contact(api, user, business, **body):
    r = await api(user, business).post("/crm/contacts", json={"name": "Asha", **body})
    assert r.status_code == 200, r.text
    return r.json()


# -------------------------------------------------------------------- separation


async def test_the_same_person_can_be_in_two_businesses_and_each_sees_only_its_own(
    world, api
):
    gym = await _contact(api, world.owner, world.gym, phone="9876511111", name="Rahul")
    home = await _contact(
        api, world.owner, world.estate, phone="9876511111", name="Rahul Verma"
    )
    assert gym["id"] != home["id"]

    gym_list = (await api(world.owner, world.gym).get("/crm/contacts")).json()["items"]
    estate_list = (await api(world.owner, world.estate).get("/crm/contacts")).json()[
        "items"
    ]
    assert [c["id"] for c in gym_list] == [gym["id"]]
    assert [c["id"] for c in estate_list] == [home["id"]]

    # An id from the other business reads as missing, for read, change and delete.
    in_estate = api(world.owner, world.estate)
    assert (await in_estate.get(f"/crm/contacts/{gym['id']}")).status_code == 404
    assert (
        await in_estate.patch(f"/crm/contacts/{gym['id']}", json={"interest": "x"})
    ).status_code == 404
    assert (await in_estate.delete(f"/crm/contacts/{gym['id']}")).status_code == 404


async def test_a_duplicate_phone_is_still_refused_inside_one_business(world, api):
    await _contact(api, world.owner, world.gym, phone="9876522222")
    r = await api(world.owner, world.gym).post(
        "/crm/contacts", json={"name": "Again", "phone": "9876522222"}
    )
    assert r.status_code == 409


async def test_templates_install_into_one_business_and_stay_independent(world, api):
    owner_gym, owner_estate = (
        api(world.owner, world.gym),
        api(world.owner, world.estate),
    )
    assert (
        await owner_gym.post(
            f"/businesses/{world.gym}/template", json={"template_key": "gym"}
        )
    ).status_code == 200
    assert (
        await owner_estate.post(
            f"/businesses/{world.estate}/template", json={"template_key": "real_estate"}
        )
    ).status_code == 200

    meta_gym = (await owner_gym.get("/crm/meta")).json()
    meta_estate = (await owner_estate.get("/crm/meta")).json()
    gym_stages = {s["key"] for s in meta_gym["stages"]}
    estate_stages = {s["key"] for s in meta_estate["stages"]}
    assert "trial_booked" in gym_stages and "trial_booked" not in estate_stages
    assert "site_visit" in estate_stages and "site_visit" not in gym_stages

    # Gym modules are not available in the real-estate business.
    assert (await owner_estate.get("/crm/gym/plans")).status_code == 404
    assert (await owner_gym.get("/crm/gym/plans")).status_code == 200

    # One template per business: real estate cannot be added to the gym business.
    r = await owner_gym.post(
        f"/businesses/{world.gym}/template", json={"template_key": "real_estate"}
    )
    assert r.status_code == 409
    # Installing twice is harmless.
    again = await owner_gym.post(
        f"/businesses/{world.gym}/template", json={"template_key": "gym"}
    )
    assert again.status_code == 200 and sum(again.json()["added"].values()) == 0


# -------------------------------------------------------------------- access


async def test_a_member_assigned_to_the_gym_cannot_open_real_estate(world, api):
    desk_gym = api(world.desk, world.gym)
    assert (await desk_gym.get("/crm/contacts")).status_code == 200
    desk_estate = api(world.desk, world.estate)
    assert (await desk_estate.get("/crm/contacts")).status_code == 404
    assert (
        await desk_estate.post("/crm/contacts", json={"name": "x"})
    ).status_code == 404
    listed = (await api(world.desk).get("/businesses")).json()
    assert [b["id"] for b in listed] == [world.gym]
    # Owners see both.
    assert {b["id"] for b in (await api(world.owner).get("/businesses")).json()} == {
        world.gym,
        world.estate,
    }


async def test_another_organizations_business_is_not_reachable(world, api):
    assert (await api(world.owner, world.other).get("/crm/contacts")).status_code == 404
    assert (await api(world.owner).get(f"/businesses/{world.other}")).status_code == 404
    assert (await api(world.owner_b, world.gym).get("/crm/contacts")).status_code == 404


async def test_with_several_businesses_the_request_must_name_one(world, api):
    r = await api(world.owner).get("/crm/contacts")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "business_required"
    # A single-business member needs no header.
    assert (await api(world.desk).get("/crm/contacts")).status_code == 200
    r = await api(world.owner, "abc").get("/crm/contacts")
    assert r.status_code == 400


async def test_an_organization_without_a_business_is_told_to_create_one(world, api):
    tag = uuid.uuid4().hex[:6]
    u, _ = await db_client.get_or_create_user_by_provider_id(f"bw_u_new{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"bw_o_new{tag}", u.id
    )
    owner = await _user(f"new{tag}", org.id, "owner")
    r = await api(owner).get("/crm/contacts")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_business"


async def test_business_management_needs_permission_and_audits(world, api):
    desk = api(world.desk)
    assert (
        await desk.post("/businesses", json={"name": "Sneaky Shop"})
    ).status_code == 403
    assert (
        await desk.patch(f"/businesses/{world.gym}", json={"name": "Renamed"})
    ).status_code == 403
    owner = api(world.owner)
    created = await owner.post("/businesses", json={"name": "Green Salon"})
    assert created.status_code == 201
    new_id = created.json()["id"]
    assert (
        await owner.post("/businesses", json={"name": "green salon"})
    ).status_code == 409
    assert (
        await owner.patch(f"/businesses/{new_id}", json={"status": "archived"})
    ).json()["status"] == "archived"
    assert new_id not in [b["id"] for b in (await owner.get("/businesses")).json()]
    members = await owner.put(
        f"/businesses/{world.estate}/members",
        json={"user_ids": [world.desk.id, 999999]},
    )
    assert members.json() == [
        world.desk.id
    ]  # a user outside the organization is ignored
    assert (await api(world.desk, world.estate).get("/crm/contacts")).status_code == 200
    async with db_client.async_session() as session:
        actions = {
            r[0]
            for r in (
                await session.execute(
                    text("SELECT action FROM audit_events WHERE organization_id = :o"),
                    {"o": world.org_a},
                )
            )
        }
    assert {
        "business.created",
        "business.changed",
        "business.members_changed",
    } <= actions


# -------------------------------------------------------------------- the data layer itself


async def test_the_data_layer_refuses_work_without_a_business(world):
    with pytest.raises(BusinessContextError):
        await db_client.crm_list(CrmContactModel, world.org_a)
    with pytest.raises(BusinessContextError):
        await db_client.crm_create(CrmContactModel, world.org_a, name="Nobody")


async def test_a_query_inside_one_business_never_returns_another_businesss_rows(world):
    with use_business(world.gym):
        mine = await db_client.crm_create(
            CrmContactModel, world.org_a, name="Gym person", lifecycle="lead"
        )
    with use_business(world.estate):
        theirs = await db_client.crm_create(
            CrmContactModel, world.org_a, name="Estate person", lifecycle="lead"
        )
        assert [
            c.id for c in await db_client.crm_list(CrmContactModel, world.org_a)
        ] == [theirs.id]
        assert await db_client.crm_get(CrmContactModel, world.org_a, mine.id) is None
        assert (
            await db_client.crm_update(
                CrmContactModel, world.org_a, mine.id, name="hijacked"
            )
            is None
        )
        assert (
            await db_client.crm_delete(CrmContactModel, world.org_a, mine.id) is False
        )
    with use_business(world.gym):
        assert (
            await db_client.crm_get(CrmContactModel, world.org_a, mine.id)
        ).name == "Gym person"
    with unscoped():
        assert len(await db_client.crm_list(CrmContactModel, world.org_a)) == 2


async def test_a_row_cannot_be_written_into_or_moved_to_another_business(world):
    with use_business(world.gym):
        with pytest.raises(BusinessContextError):
            await db_client.crm_create(
                CrmContactModel, world.org_a, name="x", business_id=world.estate
            )
        row = await db_client.crm_create(CrmContactModel, world.org_a, name="stay")
        with pytest.raises(BusinessContextError):
            await db_client.crm_update(
                CrmContactModel, world.org_a, row.id, business_id=world.estate
            )


# -------------------------------------------------------------------- the database keys


async def test_the_database_refuses_a_business_of_another_organization(world):
    async with db_client.async_session() as session:
        with unscoped():
            session.add(
                CrmContactModel(
                    organization_id=world.org_a, business_id=world.other, name="cross"
                )
            )
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()


async def test_the_database_refuses_a_child_that_points_into_another_business(world):
    with use_business(world.estate):
        buyer = await db_client.crm_create(CrmContactModel, world.org_a, name="Buyer")
    async with db_client.async_session() as session:
        with unscoped():
            session.add(
                GymMembershipModel(
                    organization_id=world.org_a,
                    business_id=world.gym,
                    contact_id=buyer.id,
                    starts_on=date(2026, 1, 1),
                    ends_on=date(2026, 2, 1),
                )
            )
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()


def test_the_crm_data_layer_uses_no_raw_sql():
    # The scope hooks cannot see text() SQL, so the CRM clients must not use it.
    root = Path(__file__).parents[1] / "db"
    for name in ("crm_client.py", "crm_sync_client.py"):
        assert not re.search(r"\btext\(", (root / name).read_text()), name
