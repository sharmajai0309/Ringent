"""The new-owner checklist: what is done is worked out from what exists, per company."""

from types import SimpleNamespace

import pytest

from api.services.billing.service import CallAuthorization
from api.services.onboarding import checklist
from api.services.onboarding.checklist import Facts, build_checklist

from .test_smb_agent import _make_user, _setup_agent

REQUIRED = ["agent", "number", "wallet", "test", "first_call"]


def _by_key(result):
    return {i["key"]: i for i in result["items"]}


def test_a_brand_new_business_has_five_things_to_do_and_none_done():
    result = build_checklist(Facts())

    assert [i["key"] for i in result["items"]] == REQUIRED
    assert (result["done"], result["total"]) == (0, 5)
    assert not result["ready"] and not result["complete"]
    assert all(
        i["required"] and i["href"].startswith("/") and i["hint"]
        for i in result["items"]
    )


def test_a_hand_built_agent_gets_no_extras_it_could_not_edit():
    result = build_checklist(Facts(agent_exists=True, settings=None))
    assert [i["key"] for i in result["items"]] == REQUIRED


def test_the_extras_follow_the_saved_settings():
    settings = {
        "hours": {"days": [0]},
        "owner_email": "o@example.com",
        "owner_phone": "",
        "faqs": [],
    }
    items = _by_key(build_checklist(Facts(agent_exists=True, settings=settings)))

    assert [k for k in items if not items[k]["required"]] == [
        "hours",
        "email",
        "owner_phone",
        "faq",
    ]
    assert items["hours"]["done"] and items["email"]["done"]
    assert not items["owner_phone"]["done"] and not items["faq"]["done"]
    assert all(
        items[k]["href"] == "/agent-settings"
        for k in ("hours", "email", "owner_phone", "faq")
    )


def test_ready_needs_every_required_step_but_not_the_extras():
    facts = Facts(
        agent_exists=True,
        settings={},
        number_routed=True,
        wallet_ok=True,
        tested=True,
        real_call=True,
    )
    result = build_checklist(facts)
    assert result["ready"] and not result["complete"]
    assert (result["required_done"], result["required_total"]) == (5, 5)

    facts.settings = {
        "hours": 1,
        "owner_email": "a@b.co",
        "owner_phone": "+911234567890",
        "faqs": [1],
    }
    assert build_checklist(facts)["complete"]


@pytest.mark.parametrize("missing", REQUIRED)
def test_any_one_missing_step_keeps_it_from_being_ready(missing):
    done = {
        "agent": "agent_exists",
        "number": "number_routed",
        "wallet": "wallet_ok",
        "test": "tested",
        "first_call": "real_call",
    }
    facts = Facts(**{field: True for key, field in done.items() if key != missing})
    result = build_checklist(facts)
    assert not result["ready"]
    assert not _by_key(result)[missing]["done"]


async def test_facts_come_from_what_really_exists_in_this_company_only(
    db_session, monkeypatch
):
    async def allowed(org_id):
        return CallAuthorization(allowed=True)

    monkeypatch.setattr(checklist, "authorize_call", allowed)
    mine = await _make_user(db_session, "check_mine")
    other = await _make_user(db_session, "check_other")
    org = mine.selected_organization_id

    empty = await checklist.gather_facts(org)
    assert (empty.agent_exists, empty.number_routed, empty.tested, empty.real_call) == (
        False,
    ) * 4
    assert empty.settings is None

    workflow_id = await _setup_agent(mine)
    config = await db_session.create_telephony_configuration(
        org, "Plivo - Glow", "plivo", {"auth_id": "MA1", "auth_token": "t"}
    )
    await db_session.create_phone_number(org, config.id, "+918012345678", "IN")
    facts = await checklist.gather_facts(org)
    assert facts.agent_exists and facts.settings["business_name"] == "Glow Salon"
    assert not facts.number_routed  # the number is added but sends calls nowhere yet

    await db_session.create_phone_number(
        org, config.id, "+918012345679", "IN", inbound_workflow_id=workflow_id
    )
    assert (await checklist.gather_facts(org)).number_routed

    await db_session.create_workflow_run("t", workflow_id, "textchat", mine.id)
    facts = await checklist.gather_facts(org)
    assert facts.tested and not facts.real_call
    await db_session.create_workflow_run("c", workflow_id, "plivo", mine.id)
    assert (await checklist.gather_facts(org)).real_call

    # another company's data is not ours
    theirs = await checklist.gather_facts(other.selected_organization_id)
    assert (
        theirs.agent_exists,
        theirs.number_routed,
        theirs.tested,
        theirs.real_call,
    ) == (False,) * 4


async def test_an_inactive_number_does_not_count_as_connected(db_session, monkeypatch):
    user = await _make_user(db_session, "check_inactive")
    org = user.selected_organization_id
    workflow_id = await _setup_agent(user)
    config = await db_session.create_telephony_configuration(
        org, "Plivo - Glow", "plivo", {"auth_id": "MA1", "auth_token": "t"}
    )
    await db_session.create_phone_number(
        org,
        config.id,
        "+918012345678",
        "IN",
        inbound_workflow_id=workflow_id,
        is_active=False,
    )
    assert not await db_session.has_routed_phone_number(org)


async def test_a_wallet_below_the_minimum_is_not_ready(db_session, monkeypatch):
    async def refused(org_id):
        return CallAuthorization(allowed=False, message="low")

    monkeypatch.setattr(checklist, "authorize_call", refused)
    user = await _make_user(db_session, "check_wallet")
    facts = await checklist.gather_facts(user.selected_organization_id)
    assert not facts.wallet_ok
    assert not _by_key(build_checklist(facts))["wallet"]["done"]


async def test_the_http_route_returns_the_checklist(test_client_factory, db_session):
    user = await _make_user(db_session, "check_http")
    async with test_client_factory(user) as client:
        before = (await client.get("/api/v1/onboarding/checklist")).json()
        await _setup_agent(user)
        after = (await client.get("/api/v1/onboarding/checklist")).json()

    # Five required steps plus the four business steps (profile, type, team, knowledge).
    assert before["total"] == 9 and not before["ready"]
    assert {i["key"]: i["done"] for i in before["items"]}["agent"] is False
    assert {i["key"]: i["done"] for i in after["items"]}["agent"] is True
    assert after["total"] == 13  # the four Quick-setup extras appear with the agent
    assert set(after) == {
        "items",
        "done",
        "total",
        "required_done",
        "required_total",
        "ready",
        "complete",
        "percent",
    }
    assert 0 <= after["percent"] <= 100


async def test_the_route_needs_an_organization(test_client_factory, db_session):
    user, _ = await db_session.get_or_create_user_by_provider_id("check_noorg_user")
    user = SimpleNamespace(**{**vars(user), "selected_organization_id": None})
    async with test_client_factory(user) as client:
        assert (await client.get("/api/v1/onboarding/checklist")).status_code == 400
