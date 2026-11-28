"""Lead to member conversion (post-simulation fix): same contact, one membership, idempotent, no payment implied."""

import pytest

from api.db import db_client
from api.tests.gym_sim.fixfix import api, fx, gym  # noqa: F401

pytestmark = pytest.mark.real_permissions


async def _lead(g, name="Anita Rao", phone="9876540001"):
    r = await g.owner.post(
        "/crm/contacts",
        json={"name": name, "phone": phone, "lifecycle": "lead", "interest": "monthly"},
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


async def test_a_lead_becomes_a_member_on_the_same_contact_without_a_payment(gym):
    cid = await _lead(gym)
    await gym.owner.post(
        f"/crm/contacts/{cid}/notes", json={"text": "called twice, wants morning slots"}
    )
    r = await gym.desk.post(
        f"/crm/gym/members/{cid}/convert", json={"plan_id": gym.monthly["id"]}
    )
    assert (
        r.status_code == 200
        and r.json()["already_member"] is False
        and r.json()["contact_id"] == cid
    )

    detail = (await gym.owner.get(f"/crm/gym/members/{cid}")).json()
    card = detail["memberships"][0]
    # nothing is marked paid
    assert (float(card["price"]), float(card["paid"]), float(card["due"])) == (
        2000.0,
        0.0,
        2000.0,
    )
    contact = (await gym.owner.get(f"/crm/contacts/{cid}")).json()
    assert contact["lifecycle"] == "customer"
    # the earlier history is still there, and the move is recorded
    # the earlier history is still there, and the move is recorded
    page = (await gym.owner.get(f"/crm/activities?contact_id={cid}")).json()
    kinds = [a["kind"] for a in page["items"]]
    assert "note" in kinds and len(kinds) >= 2
    # no duplicate contact
    assert (await gym.owner.get("/crm/contacts?q=Anita Rao")).json()["total"] == 1


async def test_converting_twice_creates_one_membership(gym):
    cid = await _lead(gym)
    first = (
        await gym.owner.post(
            f"/crm/gym/members/{cid}/convert", json={"plan_id": gym.monthly["id"]}
        )
    ).json()
    again = await gym.owner.post(
        f"/crm/gym/members/{cid}/convert", json={"plan_id": gym.monthly["id"]}
    )
    assert again.status_code == 200 and again.json()["already_member"] is True
    assert again.json()["membership_id"] == first["membership_id"]
    assert (
        len((await gym.owner.get(f"/crm/gym/members/{cid}")).json()["memberships"]) == 1
    )


async def test_conversion_validates_plan_trainer_and_permission(gym):
    cid = await _lead(gym)
    assert (
        await gym.owner.post(
            f"/crm/gym/members/{cid}/convert", json={"plan_id": 999999}
        )
    ).status_code == 404
    assert (
        await gym.owner.post(
            f"/crm/gym/members/999999/convert", json={"plan_id": gym.monthly["id"]}
        )
    ).status_code == 404
    off = await gym.owner.patch(
        f"/crm/gym/plans/{gym.monthly['id']}", json={"active": False}
    )
    assert off.status_code == 200
    assert (
        await gym.owner.post(
            f"/crm/gym/members/{cid}/convert", json={"plan_id": gym.monthly["id"]}
        )
    ).status_code == 409
    # a trainer id that is not a trainer of this business is refused
    await gym.owner.patch(f"/crm/gym/plans/{gym.monthly['id']}", json={"active": True})
    bad = await gym.owner.post(
        f"/crm/gym/members/{cid}/convert",
        json={"plan_id": gym.monthly["id"], "assigned_trainer_id": 999999},
    )
    assert bad.status_code in (400, 404)
    # sales cannot reassign the customer to someone else
    other = (
        await gym.owner.post(
            "/crm/contacts",
            json={
                "name": "Lead S",
                "phone": "9876540002",
                "lifecycle": "lead",
                "assigned_user_id": gym.fx.sales.id,
            },
        )
    ).json()["id"]
    r = await gym.sales.post(
        f"/crm/gym/members/{other}/convert",
        json={"plan_id": gym.monthly["id"], "assigned_user_id": gym.fx.desk.id},
    )
    assert r.status_code == 403


async def test_conversion_stays_inside_the_business_and_the_sales_scope(gym):
    mine = (
        await gym.owner.post(
            "/crm/contacts",
            json={"name": "Not Mine", "phone": "9876540003", "lifecycle": "lead"},
        )
    ).json()["id"]
    # a sales user cannot convert a lead assigned to nobody/someone else
    assert (
        await gym.sales.post(
            f"/crm/gym/members/{mine}/convert", json={"plan_id": gym.monthly["id"]}
        )
    ).status_code == 404
    # nor through the other business
    estate = gym.api(gym.fx.owner, gym.fx.estate)
    assert (
        await estate.post(
            f"/crm/gym/members/{mine}/convert", json={"plan_id": gym.monthly["id"]}
        )
    ).status_code in (403, 404, 409)
    assert (await gym.owner.get(f"/crm/contacts/{mine}")).json()["lifecycle"] == "lead"


async def test_conversion_is_audited(gym):
    cid = await _lead(gym)
    await gym.owner.post(
        f"/crm/gym/members/{cid}/convert", json={"plan_id": gym.monthly["id"]}
    )
    events, _ = await db_client.list_audit_events(
        gym.fx.org, action_prefix="crm.lead_converted"
    )
    assert len(events) == 1
