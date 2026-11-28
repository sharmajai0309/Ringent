"""Editing the ready-made agent later: settings are saved with it and rebuilt from them."""

from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.routes import onboarding
from api.routes import onboarding as onboarding_route_module
from api.services.onboarding.smb_agent import (
    business_from_settings,
    read_settings,
    settings_dict,
    whatsapp_from_definition,
)
from api.services.workflow_generator.smb_template import (
    BusinessHours,
    CalendarBooking,
    Faq,
    SmbBusiness,
    WhatsAppConfirmation,
    build_smb_workflow,
)


@pytest.fixture(autouse=True)
def _no_calculator_tool(monkeypatch):
    # The calculator has its own test; these count the tools the owner asked for.
    monkeypatch.setattr(
        onboarding_route_module, "_calculator_tool_uuid", AsyncMock(return_value="")
    )


async def _make_user(db_session, slug: str):
    user, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", user.id
    )
    await db_session.update_user_selected_organization(user.id, org.id)
    return await db_session.get_user_by_id(user.id)


async def _setup_agent(user, **business):
    """What Quick setup stores: the agent plus its saved settings."""
    actions = onboarding._actions(user)
    biz = SmbBusiness("Glow Salon", "salon", "en", **business)
    built = build_smb_workflow(biz, owner_email="o@example.com")
    settings = settings_dict(biz, owner_email="o@example.com")
    return await actions.create_workflow(
        built["name"], built["workflow_definition"], settings
    )


def _body(**kw):
    base = {"business_name": "Glow Salon", "business_type": "salon", "language": "en"}
    return onboarding.AgentSettings(**{**base, **kw})


def _start(definition):
    return next(n for n in definition["nodes"] if n["type"] == "startCall")["data"]


async def _definition(db_session, user, workflow_id):
    # The test session is shared, so it keeps what it loaded earlier: forget it.
    async with db_session.async_session() as session:
        session.expunge_all()
    workflow = await db_session.get_workflow(
        workflow_id, organization_id=user.selected_organization_id
    )
    return workflow, workflow.released_definition.workflow_json


def test_settings_survive_a_round_trip():
    business = SmbBusiness(
        "Glow Salon",
        "clinic",
        "hi",
        agent_name="Riya",
        details="Open late",
        hours=BusinessHours(days=(0, 2), closed_dates=("2026-12-25",)),
        faqs=(Faq("Parking?", "Free parking at the back."),),
    )
    saved = settings_dict(business, owner_phone="+919876543210")
    again = business_from_settings(saved)

    assert read_settings({"smb_settings": saved}) == saved
    assert (again.agent_name, again.details, again.business_type) == (
        "Riya",
        "Open late",
        "clinic",
    )
    assert again.hours.days == (0, 2) and again.hours.closed_dates == ("2026-12-25",)
    assert again.faqs == (Faq("Parking?", "Free parking at the back."),)


def test_other_versions_and_missing_settings_are_not_a_generated_agent():
    assert read_settings(None) is None
    assert read_settings({}) is None
    assert read_settings({"smb_settings": {"version": 99}}) is None
    assert read_settings({"smb_settings": "nope"}) is None


def test_whatsapp_node_is_found_and_an_empty_one_is_ignored():
    wa = WhatsAppConfirmation("pn-1", "tok", "booking", "en")
    definition = build_smb_workflow(SmbBusiness("Glow"), whatsapp=wa)[
        "workflow_definition"
    ]
    found = whatsapp_from_definition(definition)
    assert (found.phone_number_id, found.access_token, found.template_name) == (
        "pn-1",
        "tok",
        "booking",
    )
    for node in definition["nodes"]:
        if node["type"] == "whatsapp_followup":
            node["data"]["whatsapp_access_token"] = ""
    assert whatsapp_from_definition(definition) is None
    assert whatsapp_from_definition(None) is None


async def test_get_returns_the_saved_settings(db_session):
    user = await _make_user(db_session, "agent_get")
    workflow_id = await _setup_agent(user, agent_name="Riya")

    out = await onboarding.get_smb_agent(user=user)

    assert out.workflow_id == workflow_id
    assert out.settings.business_name == "Glow Salon"
    assert out.settings.agent_name == "Riya"
    assert out.settings.owner_email == "o@example.com"


async def test_get_is_404_without_a_ready_made_agent(db_session):
    user = await _make_user(db_session, "agent_none")
    with pytest.raises(HTTPException) as e:
        await onboarding.get_smb_agent(user=user)
    assert e.value.status_code == 404


async def test_a_hand_built_agent_is_not_editable_here(db_session):
    user = await _make_user(db_session, "agent_hand")
    hand = await db_session.create_workflow(
        "My own agent",
        {"nodes": [], "edges": []},
        user.id,
        user.selected_organization_id,
    )
    with pytest.raises(HTTPException) as e:
        await onboarding.update_smb_agent(hand.id, _body(), user=user)
    assert e.value.status_code == 404


async def test_edit_changes_the_agent_and_keeps_everything_else(db_session):
    user = await _make_user(db_session, "agent_edit")
    workflow_id = await _setup_agent(user)
    workflow, _ = await _definition(db_session, user, workflow_id)
    await db_session.update_workflow(
        workflow_id=workflow_id,
        name=None,
        workflow_definition=None,
        template_context_variables=None,
        workflow_configurations={
            **workflow.workflow_configurations,
            "max_call_duration": 99,
        },
        organization_id=user.selected_organization_id,
    )
    name_before = workflow.name

    hours = onboarding.HoursIn(days=[0, 1], open_time="09:00", close_time="17:00")
    out = await onboarding.update_smb_agent(
        workflow_id,
        _body(agent_name="Riya", details="Free parking", hours=hours),
        user=user,
    )

    workflow, definition = await _definition(db_session, user, workflow_id)
    assert out.settings.agent_name == "Riya"
    assert "Riya" in _start(definition)["greeting"]
    prompts = " ".join(n["data"].get("prompt", "") for n in definition["nodes"])
    assert "Free parking" in prompts and "OPENING HOURS" in prompts
    saved = read_settings(workflow.workflow_configurations)
    assert saved["agent_name"] == "Riya" and saved["hours"]["days"] == [0, 1]
    assert workflow.workflow_configurations["max_call_duration"] == 99
    assert [d["code"] for d in workflow.workflow_configurations["call_dispositions"]]
    assert workflow.name == name_before  # Quick setup finds its agent by this name


async def test_edit_keeps_the_calendar_and_whatsapp_and_the_owner_email(db_session):
    user = await _make_user(db_session, "agent_keep")
    actions = onboarding._actions(user)
    biz = SmbBusiness("Glow Salon", "salon", "en")
    built = build_smb_workflow(
        biz,
        calendar=CalendarBooking("cal-uuid", "Booking Calendar"),
        whatsapp=WhatsAppConfirmation("pn-1", "tok", "booking", "en"),
        owner_email="o@example.com",
    )
    workflow_id = await actions.create_workflow(
        built["name"],
        built["workflow_definition"],
        settings_dict(biz, owner_email="o@example.com", calendar_tool_uuid="cal-uuid"),
    )

    await onboarding.update_smb_agent(
        workflow_id, _body(agent_name="Riya", owner_email="new@example.com"), user=user
    )

    _, definition = await _definition(db_session, user, workflow_id)
    wa = whatsapp_from_definition(definition)
    assert (wa.phone_number_id, wa.access_token) == ("pn-1", "tok")
    with_calendar = [
        n for n in definition["nodes"] if n["data"].get("tool_uuids") == ["cal-uuid"]
    ]
    assert len(with_calendar) == 2
    recipients = {
        n["data"]["email_recipient"]
        for n in definition["nodes"]
        if n["type"] == "email_followup"
    }
    assert recipients == {"new@example.com"}


async def test_owner_phone_adds_and_removes_the_transfer(db_session):
    user = await _make_user(db_session, "agent_phone")
    workflow_id = await _setup_agent(user)

    await onboarding.update_smb_agent(
        workflow_id, _body(owner_phone="98765 43210"), user=user
    )
    workflow, definition = await _definition(db_session, user, workflow_id)
    tool_uuids = _start(definition)["tool_uuids"]
    assert len(tool_uuids) == 1
    tool = await db_session.get_tool_by_uuid(
        tool_uuids[0], user.selected_organization_id
    )
    assert tool.definition["config"]["destination"] == "+919876543210"
    assert (
        read_settings(workflow.workflow_configurations)["owner_phone"]
        == "+919876543210"
    )

    await onboarding.update_smb_agent(workflow_id, _body(), user=user)
    _, definition = await _definition(db_session, user, workflow_id)
    assert "tool_uuids" not in _start(definition)


async def test_another_company_cannot_read_or_edit_it(db_session):
    mine = await _make_user(db_session, "agent_mine")
    other = await _make_user(db_session, "agent_other")
    workflow_id = await _setup_agent(mine)

    with pytest.raises(HTTPException) as e:
        await onboarding.get_smb_agent(workflow_id=workflow_id, user=other)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        await onboarding.update_smb_agent(workflow_id, _body(), user=other)
    assert e.value.status_code == 404


def test_bad_settings_are_rejected():
    with pytest.raises(ValidationError):
        _body(business_name="   ")
    with pytest.raises(ValidationError):
        _body(owner_email="nope")
    with pytest.raises(ValidationError):
        _body(owner_phone="12")
    with pytest.raises(ValidationError):
        _body(hours=onboarding.HoursIn(days=[0], open_time="19:00", close_time="09:00"))


async def test_faqs_are_saved_and_reach_the_agent(db_session):
    user = await _make_user(db_session, "agent_faq")
    workflow_id = await _setup_agent(user)

    faqs = [
        onboarding.FaqIn(question="Do you take cards?", answer="Yes, cards and UPI."),
        onboarding.FaqIn(question="Parking?", answer="Free parking at the back."),
    ]
    out = await onboarding.update_smb_agent(workflow_id, _body(faqs=faqs), user=user)
    assert [f.question for f in out.settings.faqs] == ["Do you take cards?", "Parking?"]

    workflow, definition = await _definition(db_session, user, workflow_id)
    global_prompt = next(n for n in definition["nodes"] if n["type"] == "globalNode")
    assert (
        "Q: Do you take cards?\nA: Yes, cards and UPI."
        in global_prompt["data"]["prompt"]
    )
    again = await onboarding.get_smb_agent(user=user)
    assert [f.answer for f in again.settings.faqs][1] == "Free parking at the back."

    await onboarding.update_smb_agent(workflow_id, _body(), user=user)
    _, definition = await _definition(db_session, user, workflow_id)
    global_prompt = next(n for n in definition["nodes"] if n["type"] == "globalNode")
    assert "# FAQ" not in global_prompt["data"]["prompt"]


def test_bad_faqs_are_rejected_before_anything_is_saved():
    with pytest.raises(ValidationError):
        _body(faqs=[onboarding.FaqIn(question=" ", answer="x")])
    with pytest.raises(ValidationError):
        _body(faqs=[onboarding.FaqIn(question="q", answer="a")] * 31)
    with pytest.raises(ValidationError):
        onboarding.FaqIn(question="q" * 201, answer="a")
    big = [onboarding.FaqIn(question="q" * 200, answer="a" * 600)] * 11
    with pytest.raises(ValidationError):
        _body(faqs=big)
