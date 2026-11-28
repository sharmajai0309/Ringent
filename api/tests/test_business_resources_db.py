"""Agents, phone numbers and knowledge belong to a business: assignment and its conflicts,
the connections view with real states, number routing across businesses, and the business an
agent is created in."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text

from api.app import app
from api.db import db_client
from api.db.crm_models import KnowledgeCollectionModel
from api.db.models import AuditEventModel
from api.services.auth.depends import get_user

pytestmark = pytest.mark.real_permissions

TABLES = (
    "knowledge_collection_documents",
    "knowledge_collections",
    "telephony_phone_numbers",
    "telephony_configurations",
    "organization_template_installations",
    "crm_custom_field_definitions",
    "crm_lead_sources",
    "crm_pipeline_stages",
    "business_workspace_members",
)


async def _user(tag, org_id, role):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"br_u_{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"br_u_{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


def _definition(*, tools=(), collections=()):
    return {
        "nodes": [
            {
                "id": "start",
                "type": "startCall",
                "position": {"x": 0, "y": 0},
                "data": {
                    "name": "Start",
                    "prompt": "Hello",
                    "tool_uuids": list(tools),
                    "collection_uuids": list(collections),
                },
            }
        ],
        "edges": [],
    }


@pytest.fixture
async def world(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    owner, _ = await db_client.get_or_create_user_by_provider_id(f"br_u_o{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"br_o{tag}", owner.id
    )
    other_owner, _ = await db_client.get_or_create_user_by_provider_id(f"br_u_x{tag}")
    other_org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"br_ox{tag}", other_owner.id
    )
    w = SimpleNamespace(org=org.id, other_org=other_org.id, tag=tag)
    w.owner = await _user(f"o{tag}", org.id, "owner")
    w.viewer = await _user(f"v{tag}", org.id, "viewer")
    w.other = await _user(f"x{tag}", other_org.id, "owner")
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
    await db_client.add_business_member(org.id, w.gym, w.viewer.id)
    yield w
    async with db_client.async_session() as session:
        await session.execute(
            text("DELETE FROM campaigns WHERE organization_id = ANY(:i)"),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            text(
                "DELETE FROM workflow_runs WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
            ),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            text(
                "UPDATE workflows SET released_definition_id = NULL WHERE organization_id = ANY(:i)"
            ),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            text(
                "UPDATE workflow_runs SET definition_id = NULL WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
            ),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            text(
                "DELETE FROM workflow_definitions WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = ANY(:i))"
            ),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            text(
                "UPDATE telephony_phone_numbers SET inbound_workflow_id = NULL WHERE organization_id = ANY(:i)"
            ),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            text("DELETE FROM workflows WHERE organization_id = ANY(:i)"),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            text("DELETE FROM tools WHERE organization_id = ANY(:i)"),
            {"i": [org.id, other_org.id]},
        )
        for table in TABLES:
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id = ANY(:i)")
                if table != "knowledge_collection_documents"
                else text(
                    "DELETE FROM knowledge_collection_documents WHERE collection_id IN (SELECT id FROM knowledge_collections WHERE organization_id = ANY(:i))"
                ),
                {"i": [org.id, other_org.id]},
            )
        await session.execute(
            text("DELETE FROM business_workspaces WHERE organization_id = ANY(:i)"),
            {"i": [org.id, other_org.id]},
        )
        await session.execute(
            delete(AuditEventModel).where(
                AuditEventModel.organization_id.in_([org.id, other_org.id])
            )
        )
        await session.commit()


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


async def _agent(w, name, **definition):
    wf = await db_client.create_workflow(
        name, _definition(**definition), w.owner.id, w.org
    )
    return wf.id


async def _number(w, address, agent_id=None):
    config = await db_client.create_telephony_configuration(
        w.org,
        f"Plivo {address}",
        "plivo",
        {"auth_id": f"MA{address[-4:]}", "auth_token": "t"},
    )
    return (
        await db_client.create_phone_number(
            w.org, config.id, address, "IN", inbound_workflow_id=agent_id
        )
    ).id, config.id


async def _collection(w, name, business=None):
    c = await db_client.crm_create(KnowledgeCollectionModel, w.org, name=name)
    if business:
        await db_client.assign_resource_to_business(
            KnowledgeCollectionModel, w.org, c.id, business
        )
    return c


async def _assign(client, business, kind, rid, assign=True):
    return await client.post(
        f"/businesses/{business}/resources",
        json={"resource_type": kind, "resource_id": rid, "assign": assign},
    )


# ------------------------------------------------------------------------ assignment


async def test_an_agent_is_assigned_unassigned_and_shown_in_its_business(world, api):
    owner = api(world.owner)
    agent = await _agent(world, "Gym Receptionist")
    pool = (await owner.get(f"/businesses/{world.gym}/unassigned")).json()
    assert [a["name"] for a in pool["agent"]] == ["Gym Receptionist"]
    assert (await _assign(owner, world.gym, "agent", agent)).json()[
        "business_id"
    ] == world.gym
    view = (await owner.get(f"/businesses/{world.gym}/connections")).json()
    assert [a["name"] for a in view["agents"]] == ["Gym Receptionist"]
    assert (await owner.get(f"/businesses/{world.estate}/connections")).json()[
        "agents"
    ] == []
    assert (await _assign(owner, world.gym, "agent", agent, assign=False)).json()[
        "business_id"
    ] is None
    assert (await owner.get(f"/businesses/{world.gym}/connections")).json()[
        "agents"
    ] == []
    assert (await owner.get(f"/businesses/{world.gym}/connections")).json()[
        "unassigned"
    ]["agents"] == 1


async def test_assignment_needs_the_right_permission_and_stays_in_the_organization(
    world, api
):
    agent = await _agent(world, "Agent A")
    assert (
        await _assign(api(world.viewer), world.gym, "agent", agent)
    ).status_code == 403
    # Someone from another organization cannot reach this business or its agents.
    assert (
        await _assign(api(world.other), world.gym, "agent", agent)
    ).status_code == 404
    other_agent = (
        await db_client.create_workflow(
            "Theirs", _definition(), world.other.id, world.other_org
        )
    ).id
    r = await _assign(api(world.owner), world.gym, "agent", other_agent)
    assert r.status_code == 404  # not this organization's agent
    assert (await _assign(api(world.owner), 999999, "agent", agent)).status_code == 404


async def test_an_agent_cannot_move_away_from_its_number_or_knowledge(world, api):
    owner = api(world.owner)
    agent = await _agent(world, "Receptionist")
    number, _ = await _number(world, "+919876540001", agent)
    await _assign(owner, world.gym, "agent", agent)
    await _assign(owner, world.gym, "phone_number", number)
    # Moving the agent to the estate business would leave the gym number answered by an estate agent.
    r = await _assign(owner, world.estate, "agent", agent)
    assert (
        r.status_code == 409
        and "FitZone Gym" in r.json()["detail"]
        and "+919876540001" in r.json()["detail"]
    )
    # Same for the number.
    assert (
        await _assign(owner, world.estate, "phone_number", number)
    ).status_code == 409
    # And a collection the agent uses.
    collection = await _collection(world, "Gym policies", world.gym)
    other_agent = await _agent(
        world, "Estate agent", collections=[collection.collection_uuid]
    )
    r = await _assign(owner, world.estate, "agent", other_agent)
    assert r.status_code == 409 and "Gym policies" in r.json()["detail"]
    assert (await _assign(owner, world.gym, "agent", other_agent)).status_code == 200


async def test_knowledge_follows_the_agents_that_use_it(world, api):
    owner = api(world.owner)
    collection = await _collection(world, "Pricing")
    agent = await _agent(world, "Gym agent", collections=[collection.collection_uuid])
    await _assign(owner, world.gym, "agent", agent)
    # The collection is used by a gym agent, so it cannot go to the estate business.
    r = await _assign(owner, world.estate, "knowledge_collection", collection.id)
    assert r.status_code == 409 and "Gym agent" in r.json()["detail"]
    assert (
        await _assign(owner, world.gym, "knowledge_collection", collection.id)
    ).status_code == 200
    view = (await owner.get(f"/businesses/{world.gym}/connections")).json()
    assert view["knowledge"][0]["name"] == "Pricing" and view["knowledge"][0][
        "agents"
    ] == ["Gym agent"]
    assert view["agents"][0]["knowledge"][0]["name"] == "Pricing"
    # Another business sees none of it.
    assert (await owner.get(f"/businesses/{world.estate}/connections")).json()[
        "knowledge"
    ] == []
    now_conflict = await _assign(
        owner, world.estate, "knowledge_collection", collection.id
    )
    assert (
        now_conflict.status_code == 409 and "Gym agent" in now_conflict.json()["detail"]
    )


# ------------------------------------------------------------------------ connections


async def test_crm_and_number_states_are_what_is_really_configured(world, api):
    owner = api(world.owner)
    await owner.post(f"/businesses/{world.gym}/template", json={"template_key": "gym"})
    crm_tool = await db_client.create_tool(
        world.org,
        world.owner.id,
        "Front desk CRM",
        {"type": "crm", "config": {"operations": ["find_customer", "create_lead"]}},
        category="crm",
    )
    crm_off = await db_client.create_tool(
        world.org,
        world.owner.id,
        "Empty CRM",
        {"type": "crm", "config": {"operations": []}},
        category="crm",
    )
    crm_odd = await db_client.create_tool(
        world.org,
        world.owner.id,
        "Odd CRM",
        {"type": "crm", "config": {"operations": ["find_customer", "sell_property"]}},
        category="crm",
    )
    with_crm = await _agent(world, "With CRM", tools=[crm_tool.tool_uuid])
    off = await _agent(world, "CRM off", tools=[crm_off.tool_uuid])
    odd = await _agent(world, "Odd", tools=[crm_odd.tool_uuid])
    none = await _agent(world, "No CRM")
    for a in (with_crm, off, odd, none):
        await _assign(owner, world.gym, "agent", a)
    number, _ = await _number(world, "+919876540002", with_crm)
    await _assign(owner, world.gym, "phone_number", number)
    stray, _ = await _number(world, "+919876540003")
    await _assign(owner, world.gym, "phone_number", stray)

    view = (await owner.get(f"/businesses/{world.gym}/connections")).json()
    by_name = {a["name"]: a for a in view["agents"]}
    assert by_name["With CRM"]["crm"]["native"]["status"] == "connected"
    assert (
        by_name["With CRM"]["direction"] == "inbound"
        and by_name["With CRM"]["numbers"][0]["address"] == "+919876540002"
    )
    assert by_name["CRM off"]["crm"]["native"]["status"] == "disabled"
    assert (
        by_name["Odd"]["crm"]["native"]["status"] == "configuration_required"
        and "sell_property" in by_name["Odd"]["crm"]["native"]["detail"]
    )
    assert (
        by_name["No CRM"]["crm"]["native"]["status"] == "not_connected"
        and by_name["No CRM"]["direction"] == "none"
    )
    assert "membership_status" in by_name["With CRM"]["crm"]["disabled_tools"]
    numbers = {n["address"]: n for n in view["numbers"]}
    assert (
        numbers["+919876540002"]["status"] == "connected"
        and numbers["+919876540002"]["inbound_agent"] == "With CRM"
    )
    assert (
        numbers["+919876540003"]["status"] == "configuration_required"
    )  # routes nowhere yet
    assert numbers["+919876540002"]["provider"] == "plivo"
    assert (
        view["crm"]["native"]["status"] == "connected"
        and view["crm"]["external"]["status"] == "not_connected"
    )

    # A business with no template cannot claim the agent's CRM tool works.
    await _assign(owner, world.estate, "agent", none)
    bare = await _agent(world, "Bare", tools=[crm_tool.tool_uuid])
    await _assign(owner, world.estate, "agent", bare)
    est = (await owner.get(f"/businesses/{world.estate}/connections")).json()
    assert {a["name"]: a for a in est["agents"]}["Bare"]["crm"]["native"][
        "status"
    ] == "configuration_required"
    assert est["crm"]["native"]["status"] == "not_connected"


async def test_a_disconnected_external_crm_is_not_shown_as_connected(world, api):
    from api.db.crm_models import CrmConnectionModel

    owner = api(world.owner)
    await db_client.crm_create(
        CrmConnectionModel,
        world.org,
        provider="zoho",
        status="error",
        mode="hybrid",
        authority={},
        tokens={"access_token": "x"},
        last_error="Token expired",
    )
    try:
        view = (await owner.get(f"/businesses/{world.gym}/connections")).json()
        assert (
            view["crm"]["external"]["status"] == "error"
            and view["crm"]["external"]["detail"] == "Token expired"
        )
    finally:
        async with db_client.async_session() as session:
            await session.execute(
                text("DELETE FROM crm_connections WHERE organization_id = :o"),
                {"o": world.org},
            )
            await session.commit()


# ------------------------------------------------------------------------ routing, creation


async def test_a_number_cannot_be_routed_to_an_agent_of_another_business(world, api):
    owner = api(world.owner)
    gym_agent = await _agent(world, "Gym agent")
    estate_agent = await _agent(world, "Estate agent")
    await _assign(owner, world.gym, "agent", gym_agent)
    await _assign(owner, world.estate, "agent", estate_agent)
    number, config = await _number(world, "+919876540004")
    await _assign(owner, world.gym, "phone_number", number)
    url = f"/organizations/telephony-configs/{config}/phone-numbers/{number}"
    refused = await owner.put(url, json={"inbound_workflow_id": estate_agent})
    assert refused.status_code == 409, refused.text
    assert (
        "FitZone Gym" in refused.json()["detail"]
        and "Prime Estate" in refused.json()["detail"]
    )
    allowed = await owner.put(url, json={"inbound_workflow_id": gym_agent})
    assert (
        allowed.status_code == 200
        and allowed.json()["inbound_workflow_id"] == gym_agent
    )
    assert allowed.json()["business_id"] == world.gym


async def test_a_new_agent_is_created_in_the_chosen_business(world, api):
    def body(name, **extra):
        return {"name": name, "workflow_definition": _definition(), **extra}

    # Two businesses and nothing chosen: the server asks instead of guessing.
    r = await api(world.owner).post("/workflow/create/definition", json=body("A1"))
    assert r.status_code == 400 and r.json()["detail"]["code"] == "business_required"
    # The business picked in the app travels in the header.
    r = await api(world.owner, world.gym).post(
        "/workflow/create/definition", json=body("A2")
    )
    assert r.status_code == 200 and r.json()["business_id"] == world.gym
    # Or it is named in the request.
    r = await api(world.owner).post(
        "/workflow/create/definition", json=body("A3", business_id=world.estate)
    )
    assert r.json()["business_id"] == world.estate
    # A business of another organization is not reachable.
    other_biz = (
        await db_client.create_business_workspace(
            world.other_org, "Theirs", user_id=world.other.id
        )
    ).id
    r = await api(world.owner).post(
        "/workflow/create/definition", json=body("A4", business_id=other_biz)
    )
    assert r.status_code == 404
    listing = (await api(world.owner).get("/workflow/fetch")).json()
    assert {
        a["name"]: a["business_name"] for a in listing if a["name"] in ("A2", "A3")
    } == {"A2": "FitZone Gym", "A3": "Prime Estate"}


async def test_an_agent_cannot_use_another_businesss_knowledge(world, api):
    collection = await _collection(world, "Gym only", world.gym)
    sneaky = {
        "name": "Sneaky",
        "workflow_definition": _definition(collections=[collection.collection_uuid]),
    }
    r = await api(world.owner, world.estate).post(
        "/workflow/create/definition", json=sneaky
    )
    assert r.status_code == 409 and "Gym only" in r.json()["detail"]
    fine = await api(world.owner, world.gym).post(
        "/workflow/create/definition", json={**sneaky, "name": "Fine"}
    )
    assert fine.status_code == 200
    # Editing it later to point at nothing else is fine, and pointing it back is not.
    estate_agent = await api(world.owner, world.estate).post(
        "/workflow/create/definition",
        json={"name": "E", "workflow_definition": _definition()},
    )
    update = await api(world.owner, world.estate).put(
        f"/workflow/{estate_agent.json()['id']}",
        json={
            "workflow_definition": _definition(collections=[collection.collection_uuid])
        },
    )
    assert update.status_code == 409


async def test_a_single_business_account_needs_no_choice(world, api):
    tag = uuid.uuid4().hex[:6]
    u, _ = await db_client.get_or_create_user_by_provider_id(f"br_u_s{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"br_os{tag}", u.id
    )
    owner = await _user(f"s{tag}", org.id, "owner")
    biz = (
        await db_client.create_business_workspace(org.id, "Only One", user_id=owner.id)
    ).id
    try:
        r = await api(owner).post(
            "/workflow/create/definition",
            json={"name": "Solo", "workflow_definition": _definition()},
        )
        assert r.status_code == 200 and r.json()["business_id"] == biz
    finally:
        async with db_client.async_session() as session:
            await session.execute(
                text(
                    "UPDATE workflows SET released_definition_id = NULL WHERE organization_id = :o"
                ),
                {"o": org.id},
            )
            await session.execute(
                text(
                    "DELETE FROM workflow_definitions WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = :o)"
                ),
                {"o": org.id},
            )
            await session.execute(
                text("DELETE FROM workflows WHERE organization_id = :o"), {"o": org.id}
            )
            await session.execute(
                text(
                    "DELETE FROM business_workspace_members WHERE organization_id = :o"
                ),
                {"o": org.id},
            )
            await session.execute(
                text("DELETE FROM business_workspaces WHERE organization_id = :o"),
                {"o": org.id},
            )
            await session.commit()


async def test_runs_can_be_filtered_by_the_business_of_their_agent(world, api):
    from sqlalchemy import select

    from api.db.filters import apply_workflow_run_filters
    from api.db.models import WorkflowRunModel

    owner = api(world.owner)
    gym_agent = await _agent(world, "Gym voice")
    estate_agent = await _agent(world, "Estate voice")
    await _assign(owner, world.gym, "agent", gym_agent)
    await _assign(owner, world.estate, "agent", estate_agent)
    gym_run = await db_client.create_workflow_run(
        "g", gym_agent, "twilio", world.owner.id
    )
    estate_run = await db_client.create_workflow_run(
        "e", estate_agent, "twilio", world.owner.id
    )

    async def runs_for(business):
        query = apply_workflow_run_filters(
            select(WorkflowRunModel.id).where(
                WorkflowRunModel.workflow_id.in_([gym_agent, estate_agent])
            ),
            [
                {
                    "attribute": "businessId",
                    "type": "number",
                    "value": {"value": business},
                }
            ],
        )
        async with db_client.async_session() as session:
            return set((await session.execute(query)).scalars())

    assert await runs_for(world.gym) == {gym_run.id}
    assert await runs_for(world.estate) == {estate_run.id}


# ------------------------------------------------------------------------ connect from the agent card


async def _connect(client, business, agent, **body):
    return await client.post(
        f"/businesses/{business}/agents/{agent}/connect", json=body
    )


async def _talking_data(agent_id):
    from api.routes.onboarding import _editable

    wf = await db_client.get_workflow_by_id(agent_id)
    definition, _ = await _editable(agent_id, wf.organization_id)
    return [n["data"] for n in definition["nodes"] if n["type"] == "startCall"][0]


async def test_a_number_is_routed_to_the_agent_from_its_card(world, api, monkeypatch):
    from unittest.mock import AsyncMock

    from api.routes import organization as org_routes
    from api.schemas.telephony_phone_number import ProviderSyncStatus

    sync = AsyncMock(return_value=ProviderSyncStatus(ok=True, message="linked"))
    monkeypatch.setattr(org_routes, "_sync_inbound_for_phone_number", sync)
    c = api(world.owner, world.gym)
    agent = await _agent(world, "Desk")
    await _assign(c, world.gym, "agent", agent)
    number, _ = await _number(world, "+918000000101")  # in no business yet
    r = await _connect(c, world.gym, agent, action="number", phone_number_id=number)
    assert r.status_code == 200, r.text
    assert r.json()["provider_sync"] == {
        "ok": True,
        "message": "linked",
    }  # pushed to the provider
    row = await db_client.get_phone_number(number)
    assert row.inbound_workflow_id == agent and row.business_id == world.gym
    conn = (await c.get(f"/businesses/{world.gym}/connections")).json()
    assert [
        n["address"]
        for n in next(a for a in conn["agents"] if a["id"] == agent)["numbers"]
    ] == ["+918000000101"]
    # and back
    r = await _connect(
        c, world.gym, agent, action="number", phone_number_id=number, connect=False
    )
    assert (
        r.status_code == 200
        and (await db_client.get_phone_number(number)).inbound_workflow_id is None
    )


async def test_the_crm_tool_and_a_collection_are_attached_and_published(world, api):
    c = api(world.owner, world.gym)
    await c.post(f"/businesses/{world.gym}/template", json={"template_key": "gym"})
    agent = await _agent(world, "Desk")
    await _assign(c, world.gym, "agent", agent)
    r = await _connect(c, world.gym, agent, action="crm")
    assert r.status_code == 200, r.text
    tool_uuid = r.json()["tool_uuid"]
    assert tool_uuid in (await _talking_data(agent))["tool_uuids"]
    conn = (await c.get(f"/businesses/{world.gym}/connections")).json()
    card = next(a for a in conn["agents"] if a["id"] == agent)
    assert card["crm"]["native"]["status"] == "connected"
    # connecting twice keeps one tool, and the same tool is reused for the next agent
    await _connect(c, world.gym, agent, action="crm")
    assert (await _talking_data(agent))["tool_uuids"].count(tool_uuid) == 1
    second = await _agent(world, "Second")
    await _assign(c, world.gym, "agent", second)
    assert (await _connect(c, world.gym, second, action="crm")).json()[
        "tool_uuid"
    ] == tool_uuid

    coll = await _collection(world, "Gym FAQ")  # in no business yet
    r = await _connect(c, world.gym, agent, action="knowledge", collection_id=coll.id)
    assert r.status_code == 200, r.text
    assert coll.collection_uuid in (await _talking_data(agent))["collection_uuids"]
    conn = (await c.get(f"/businesses/{world.gym}/connections")).json()
    assert [
        k["name"]
        for k in next(a for a in conn["agents"] if a["id"] == agent)["knowledge"]
    ] == ["Gym FAQ"]
    r = await _connect(
        c, world.gym, agent, action="knowledge", collection_id=coll.id, connect=False
    )
    assert r.status_code == 200 and not (await _talking_data(agent)).get(
        "collection_uuids"
    )


async def test_connecting_stays_inside_the_business_and_needs_permission(world, api):
    owner, viewer = api(world.owner, world.gym), api(world.viewer, world.gym)
    gym_agent, estate_agent = await _agent(world, "Gym"), await _agent(world, "Estate")
    await _assign(owner, world.gym, "agent", gym_agent)
    await _assign(api(world.owner, world.estate), world.estate, "agent", estate_agent)
    estate_coll = await _collection(world, "Estate docs", business=world.estate)
    # another business's collection, an agent of another business, a viewer, another organization
    assert (
        await _connect(
            owner,
            world.gym,
            gym_agent,
            action="knowledge",
            collection_id=estate_coll.id,
        )
    ).status_code == 409
    assert (
        await _connect(owner, world.gym, estate_agent, action="crm")
    ).status_code == 404
    assert (
        await _connect(viewer, world.gym, gym_agent, action="crm")
    ).status_code == 403
    other = api(world.other)
    assert (await _connect(other, world.gym, gym_agent, action="crm")).status_code in (
        403,
        404,
    )
    assert not (await _talking_data(gym_agent)).get("collection_uuids")
