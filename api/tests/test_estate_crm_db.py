"""The real-estate CRM on a real database, through the real routes and roles: buyers and
sellers, properties, listings, enquiries, site visits (double booking), offers, brokers and
the dashboard, and that none of it leaks into another business."""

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
    "estate_offers",
    "estate_site_visits",
    "estate_enquiries",
    "estate_listings",
    "estate_properties",
    "estate_parties",
    "crm_appointments",
    "crm_tasks",
    "crm_staff_time_off",
    "crm_staff_shifts",
    "crm_staff",
    "crm_activities",
    "crm_contacts",
    "organization_template_installations",
    "crm_custom_field_definitions",
    "crm_lead_sources",
    "crm_pipeline_stages",
    "business_workspace_members",
    "business_workspaces",
)


async def _user(tag, org_id, role):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"es_u_{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"es_u_{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


@pytest.fixture
async def world(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    owner, _ = await db_client.get_or_create_user_by_provider_id(f"es_u_o{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"es_o{tag}", owner.id
    )
    w = SimpleNamespace(org=org.id)
    w.owner = await _user(f"o{tag}", org.id, "owner")
    w.viewer = await _user(f"v{tag}", org.id, "viewer")
    w.estate = (
        await db_client.create_business_workspace(
            org.id, "Prime Estate Realty", user_id=w.owner.id
        )
    ).id
    w.gym = (
        await db_client.create_business_workspace(
            org.id, "FitZone Gym", user_id=w.owner.id
        )
    ).id
    await db_client.add_business_member(org.id, w.estate, w.viewer.id)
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


def _at(day_offset, hour, minute=0):
    d = date.today() + timedelta(days=day_offset)
    return datetime.combine(d, time(hour, minute), tzinfo=IST)


@pytest.fixture
async def re(world, api):
    owner = api(world.owner, world.estate)
    assert (
        await owner.post(
            f"/businesses/{world.estate}/template", json={"template_key": "real_estate"}
        )
    ).status_code == 200
    broker = (
        await owner.post("/crm/staff", json={"name": "Meera", "job_title": "Broker"})
    ).json()
    day = _at(1, 10).weekday()
    shifts = await owner.put(
        f"/crm/staff/{broker['id']}/shifts",
        json=[{"weekday": day, "start_time": "09:00:00", "end_time": "18:00:00"}],
    )
    assert shifts.status_code == 200
    seller = (
        await owner.post(
            "/crm/estate/parties",
            json={"name": "Sunil Seller", "phone": "9876511001", "roles": ["seller"]},
        )
    ).json()
    buyer = (
        await owner.post(
            "/crm/estate/parties",
            json={
                "name": "Bharti Buyer",
                "phone": "9876511002",
                "roles": ["buyer"],
                "looking_to": "buy",
                "budget_min": "5000000",
                "budget_max": "9000000",
                "property_types": ["apartment"],
            },
        )
    ).json()
    prop = (
        await owner.post(
            "/crm/estate/properties",
            json={
                "title": "3 BHK in Koramangala",
                "property_type": "apartment",
                "locality": "Koramangala",
                "city": "Bengaluru",
                "price": "8500000",
                "area_sqft": "1450",
                "bedrooms": 3,
                "status": "available",
                "seller_contact_id": seller["contact_id"],
                "assigned_broker_id": broker["id"],
                "attributes": {"floor": 4, "facing": "East"},
            },
        )
    ).json()
    return SimpleNamespace(
        world=world,
        owner=owner,
        viewer=api(world.viewer, world.estate),
        broker=broker,
        seller=seller,
        buyer=buyer,
        prop=prop,
        api=api,
    )


# ------------------------------------------------------------------------ parties, properties


async def test_buyers_and_sellers_are_contacts_with_roles(re):
    buyers = (await re.owner.get("/crm/estate/parties?role=buyer")).json()
    sellers = (await re.owner.get("/crm/estate/parties?role=seller")).json()
    assert [b["name"] for b in buyers["items"]] == ["Bharti Buyer"]
    assert buyers["items"][0]["budget_max"] == "9000000.00"
    assert [s["name"] for s in sellers["items"]] == ["Sunil Seller"]
    # One person can be both: add the seller role to the buyer.
    both = await re.owner.put(
        f"/crm/estate/parties/{re.buyer['contact_id']}",
        json={"roles": ["buyer", "seller"]},
    )
    assert both.json()["roles"] == ["buyer", "seller"]
    assert (
        len((await re.owner.get("/crm/estate/parties?role=seller")).json()["items"])
        == 2
    )
    # The same phone is the same person.
    dup = await re.owner.post(
        "/crm/estate/parties",
        json={"name": "Again", "phone": "09876511002", "roles": ["buyer"]},
    )
    assert dup.status_code == 409
    bad = await re.owner.post(
        "/crm/estate/parties",
        json={
            "name": "Odd",
            "phone": "9876511003",
            "roles": ["buyer"],
            "budget_min": "10",
            "budget_max": "5",
        },
    )
    assert bad.status_code == 409
    assert (await re.owner.get("/crm/estate/parties?role=buyer&q=bharti")).json()[
        "total"
    ] == 1


async def test_property_rules_attributes_status_and_documents(re):
    owner, pid = re.owner, re.prop["id"]
    # A villa has no floor.
    r = await owner.post(
        "/crm/estate/properties",
        json={"title": "Villa", "property_type": "villa", "attributes": {"floor": 2}},
    )
    assert r.status_code == 400 and "floor" in r.json()["detail"]
    ok = await owner.post(
        "/crm/estate/properties",
        json={
            "title": "Plot 40x60",
            "property_type": "plot",
            "attributes": {"plot_sqft": 2400, "corner_plot": True},
        },
    )
    assert ok.status_code == 201 and ok.json()["status"] == "draft"
    plot_id = ok.json()["id"]
    # Available needs a price.
    assert (
        await owner.patch(
            f"/crm/estate/properties/{plot_id}", json={"status": "available"}
        )
    ).status_code == 400
    assert (
        await owner.patch(
            f"/crm/estate/properties/{plot_id}",
            json={"price": "4000000", "status": "available"},
        )
    ).status_code == 200
    # Sold is final.
    assert (
        await owner.patch(f"/crm/estate/properties/{pid}", json={"status": "sold"})
    ).status_code == 200
    assert (
        await owner.patch(f"/crm/estate/properties/{pid}", json={"status": "available"})
    ).status_code == 409
    # Document records.
    doc = await owner.post(
        f"/crm/estate/properties/{pid}/documents",
        json={"name": "Sale deed", "kind": "title_deed", "reference": "Locker 3"},
    )
    assert doc.status_code == 201
    assert (await owner.get(f"/crm/estate/properties/{pid}")).json()["documents"][0][
        "name"
    ] == "Sale deed"
    assert (
        await owner.delete(f"/crm/estate/properties/{pid}/documents/{doc.json()['id']}")
    ).status_code == 204
    assert (
        await owner.delete(f"/crm/estate/properties/{pid}/documents/nope")
    ).status_code == 404
    # The viewer role has no access to the CRM at all.
    assert (await re.viewer.get("/crm/estate/properties")).status_code == 403
    assert (
        await re.viewer.post("/crm/estate/properties", json={"title": "Nope"})
    ).status_code == 403


async def test_property_search_filters_sort_and_pages(re):
    owner = re.owner
    for title, price, beds, city, status in (
        ("Cheap 1BHK", "2500000", 1, "Pune", "available"),
        ("Mid 2BHK", "5500000", 2, "Pune", "available"),
        ("Rental 2BHK", "30000", 2, "Pune", "draft"),
    ):
        body = {
            "title": title,
            "price": price,
            "bedrooms": beds,
            "city": city,
            "status": status,
        }
        if title.startswith("Rental"):
            body["purpose"] = "rent"
        assert (
            await owner.post("/crm/estate/properties", json=body)
        ).status_code == 201
    listing = (await owner.get("/crm/estate/properties?page_size=2")).json()
    assert listing["total"] == 4 and len(listing["items"]) == 2
    mid = (await owner.get("/crm/estate/properties?city=pune&min_price=3000000")).json()
    assert [p["title"] for p in mid["items"]] == ["Mid 2BHK"]
    rent = (await owner.get("/crm/estate/properties?purpose=rent")).json()
    assert [p["title"] for p in rent["items"]] == ["Rental 2BHK"]
    cheap = (
        await owner.get("/crm/estate/properties?sort=price_asc&status=available")
    ).json()
    assert cheap["items"][0]["title"] == "Cheap 1BHK"
    assert (await owner.get("/crm/estate/properties?bedrooms=2&q=mid")).json()[
        "total"
    ] == 1
    assert (
        await owner.get(f"/crm/estate/properties?broker_id={re.broker['id']}")
    ).json()["total"] == 1


async def test_listings_only_for_available_properties(re):
    pid = re.prop["id"]
    made = await re.owner.post(
        f"/crm/estate/properties/{pid}/listings",
        json={"channel": "99acres", "reference": "A-1", "price": "8400000"},
    )
    assert made.status_code == 201
    paused = await re.owner.patch(
        f"/crm/estate/listings/{made.json()['id']}", json={"status": "paused"}
    )
    assert paused.json()["status"] == "paused"
    assert len((await re.owner.get("/crm/estate/listings?status=paused")).json()) == 1
    draft = (
        await re.owner.post("/crm/estate/properties", json={"title": "Draft"})
    ).json()
    assert (
        await re.owner.post(f"/crm/estate/properties/{draft['id']}/listings", json={})
    ).status_code == 409


# ------------------------------------------------------------------------ enquiries, visits, offers


async def test_enquiry_visit_feedback_and_double_booking(re):
    owner = re.owner
    enquiry = (
        await owner.post(
            "/crm/estate/enquiries",
            json={
                "contact_id": re.buyer["contact_id"],
                "property_id": re.prop["id"],
                "budget": "9000000",
            },
        )
    ).json()
    assert enquiry["status"] == "new"
    visit = await owner.post(
        "/crm/estate/site-visits",
        json={
            "property_id": re.prop["id"],
            "contact_id": re.buyer["contact_id"],
            "enquiry_id": enquiry["id"],
            "starts_at": _at(1, 11).isoformat(),
            "ends_at": _at(1, 12).isoformat(),
        },
    )
    assert visit.status_code == 201, visit.text
    # The enquiry moved on by itself, and the property's own broker is booked.
    assert (await owner.get("/crm/estate/enquiries?status=visit_scheduled")).json()[
        "total"
    ] == 1
    other = (
        await owner.post(
            "/crm/estate/parties",
            json={"name": "Chetan", "phone": "9876511004", "roles": ["buyer"]},
        )
    ).json()
    clash = await owner.post(
        "/crm/estate/site-visits",
        json={
            "property_id": re.prop["id"],
            "contact_id": other["contact_id"],
            "starts_at": _at(1, 11, 30).isoformat(),
            "ends_at": _at(1, 12, 30).isoformat(),
        },
    )
    assert clash.status_code == 409
    outside = await owner.post(
        "/crm/estate/site-visits",
        json={
            "property_id": re.prop["id"],
            "contact_id": other["contact_id"],
            "starts_at": _at(1, 20).isoformat(),
            "ends_at": _at(1, 21).isoformat(),
        },
    )
    assert outside.status_code == 409  # outside the broker's shift
    done = await owner.patch(
        f"/crm/estate/site-visits/{visit.json()['id']}",
        json={
            "status": "completed",
            "outcome": "interested",
            "feedback": "Liked the kitchen",
        },
    )
    assert done.json()["outcome"] == "interested"
    listed = (await owner.get("/crm/estate/site-visits")).json()
    assert listed[0]["status"] == "completed"
    assert (
        listed[0]["feedback"] == "Liked the kitchen" and listed[0]["broker"] == "Meera"
    )
    assert (
        await owner.patch(
            f"/crm/estate/site-visits/{visit.json()['id']}",
            json={"status": "cancelled"},
        )
    ).status_code == 409
    assert (
        await owner.patch(
            f"/crm/estate/enquiries/{enquiry['id']}", json={"status": "negotiating"}
        )
    ).status_code == 200
    # A property that is not available cannot be visited.
    draft = (await owner.post("/crm/estate/properties", json={"title": "Draft"})).json()
    r = await owner.post(
        "/crm/estate/site-visits",
        json={
            "property_id": draft["id"],
            "contact_id": other["contact_id"],
            "starts_at": _at(1, 15).isoformat(),
            "ends_at": _at(1, 16).isoformat(),
        },
    )
    assert r.status_code == 409


async def test_offers_move_the_property_only_when_accepted(re):
    owner, pid, cid = re.owner, re.prop["id"], re.buyer["contact_id"]
    offer = (
        await owner.post(
            "/crm/estate/offers",
            json={"property_id": pid, "contact_id": cid, "amount": "8000000"},
        )
    ).json()
    counter = await owner.patch(
        f"/crm/estate/offers/{offer['id']}", json={"amount": "8300000"}
    )
    assert counter.json()["status"] == "countered"
    assert counter.json()["amount"] == "8300000.00"
    assert (await owner.get(f"/crm/estate/properties/{pid}")).json()[
        "status"
    ] == "available"
    accepted = await owner.patch(
        f"/crm/estate/offers/{offer['id']}", json={"status": "accepted"}
    )
    assert accepted.json()["status"] == "accepted"
    assert (await owner.get(f"/crm/estate/properties/{pid}")).json()[
        "status"
    ] == "under_offer"
    assert (
        await owner.patch(
            f"/crm/estate/offers/{offer['id']}", json={"status": "rejected"}
        )
    ).status_code == 409  # final
    zero = await owner.post(
        "/crm/estate/offers",
        json={"property_id": pid, "contact_id": cid, "amount": "0"},
    )
    assert zero.status_code == 422
    gone = (
        await owner.post(
            "/crm/estate/properties",
            json={"title": "Gone", "price": "100", "status": "available"},
        )
    ).json()
    await owner.patch(f"/crm/estate/properties/{gone['id']}", json={"status": "sold"})
    late = await owner.post(
        "/crm/estate/offers",
        json={"property_id": gone["id"], "contact_id": cid, "amount": "90"},
    )
    assert late.status_code == 409
    assert [
        o["status"]
        for o in (await owner.get(f"/crm/estate/offers?property_id={pid}")).json()
    ] == ["accepted"]


async def test_brokers_and_the_dashboard_count_real_rows(re):
    owner = re.owner
    await owner.post(
        "/crm/estate/enquiries",
        json={
            "contact_id": re.buyer["contact_id"],
            "property_id": re.prop["id"],
            "assigned_broker_id": re.broker["id"],
        },
    )
    await owner.post(
        "/crm/estate/offers",
        json={
            "property_id": re.prop["id"],
            "contact_id": re.buyer["contact_id"],
            "amount": "8000000",
        },
    )
    await owner.post(
        "/crm/estate/site-visits",
        json={
            "property_id": re.prop["id"],
            "contact_id": re.buyer["contact_id"],
            "starts_at": _at(1, 14).isoformat(),
            "ends_at": _at(1, 15).isoformat(),
        },
    )
    broker = next(
        b
        for b in (await owner.get("/crm/estate/brokers")).json()
        if b["id"] == re.broker["id"]
    )
    assert broker["properties"] == 1 and broker["open_enquiries"] == 1
    o = (await owner.get("/crm/estate/overview")).json()
    assert o["properties_by_status"] == {"available": 1} and o["properties_total"] == 1
    assert o["open_enquiries"] == 1 and o["upcoming_site_visits"] == 1
    assert o["open_offers"] == 1 and o["open_offers_value"] == "8000000.00"
    assert o["buyers"] == 1 and o["sellers"] == 1
    bad = await owner.get(
        "/crm/estate/overview", params={"from": "2026-02-01", "to": "2026-01-01"}
    )
    assert bad.status_code == 400


# ------------------------------------------------------------------------ isolation


async def test_estate_data_stays_inside_its_business(re, world, api):
    gym_api = api(world.owner, world.gym)
    # The gym business has no real-estate module and none of the properties.
    assert (await gym_api.get("/crm/estate/properties")).status_code == 404
    install = await gym_api.post(
        f"/businesses/{world.gym}/template", json={"template_key": "real_estate"}
    )
    assert install.status_code == 200
    assert (await gym_api.get("/crm/estate/properties")).json()["total"] == 0
    assert (
        await gym_api.get(f"/crm/estate/properties/{re.prop['id']}")
    ).status_code == 404
    assert (await gym_api.get("/crm/estate/parties?role=buyer")).json()["total"] == 0
    # And a property cannot point at a seller of another business.
    other = (
        await gym_api.post(
            "/crm/estate/parties",
            json={"name": "Gym Seller", "phone": "9876511077", "roles": ["seller"]},
        )
    ).json()
    r = await re.owner.post(
        "/crm/estate/properties",
        json={"title": "Xy", "seller_contact_id": other["contact_id"]},
    )
    assert r.status_code == 404
