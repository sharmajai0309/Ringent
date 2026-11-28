import copy
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.routes import onboarding
from api.routes.onboarding import (
    AgentEssentialsIn,
    apply_essentials_to_definition,
    get_agent_essentials,
    put_agent_essentials,
)
from api.routes.workflow import CreateWorkflowFromPlanRequest, create_workflow_from_plan
from api.schemas.ai_model_configuration import (
    ManagedAIModelConfiguration,
    OrganizationAIModelConfigurationV2,
)

DEFINITION = {
    "nodes": [
        {
            "id": "1",
            "type": "startCall",
            "position": {"x": 0, "y": 0},
            "data": {
                "name": "start",
                "prompt": "hand edited",
                "tool_uuids": ["mine"],
                "document_uuids": ["by-hand"],
            },
        },
        {
            "id": "2",
            "type": "agentNode",
            "position": {"x": 0, "y": 200},
            "data": {"name": "talk", "prompt": "p"},
        },
        {
            "id": "3",
            "type": "endCall",
            "position": {"x": 0, "y": 400},
            "data": {"name": "end", "prompt": "e"},
        },
    ],
    "edges": [],
}


def test_only_the_panels_own_things_change():
    out = apply_essentials_to_definition(
        copy.deepcopy(DEFINITION), ["kb"], [], "o@x.co", ["t1"], []
    )
    start, talk, end, email = out["nodes"]
    assert start["data"]["prompt"] == "hand edited"
    assert start["data"]["document_uuids"] == ["by-hand", "kb"]
    assert start["data"]["tool_uuids"] == ["mine", "t1"]
    assert talk["data"]["document_uuids"] == ["kb"]
    assert "document_uuids" not in end["data"] and "tool_uuids" not in end["data"]
    assert (
        email["type"] == "email_followup"
        and email["data"]["email_recipient"] == "o@x.co"
    )


def test_removing_takes_away_only_what_the_panel_added():
    first = apply_essentials_to_definition(
        copy.deepcopy(DEFINITION), ["kb"], [], "o@x.co", ["t1"], []
    )
    out = apply_essentials_to_definition(first, [], ["kb"], "", [], ["t1"])
    start, talk, end = out["nodes"]
    assert start["data"]["document_uuids"] == ["by-hand"] and start["data"][
        "tool_uuids"
    ] == ["mine"]
    assert "document_uuids" not in talk["data"] and "tool_uuids" not in talk["data"]


def test_owner_answers_go_on_the_global_prompt_and_can_be_replaced():
    definition = {
        "nodes": [
            {"id": "g", "type": "globalNode", "data": {"prompt": "own rules"}},
            *copy.deepcopy(DEFINITION)["nodes"],
        ]
    }
    out = apply_essentials_to_definition(definition, [], [], "", [], [], ["Rate: 2000"])
    assert (
        "own rules" in out["nodes"][0]["data"]["prompt"]
        and "- Rate: 2000" in out["nodes"][0]["data"]["prompt"]
    )
    assert out["nodes"][1]["data"]["prompt"] == "hand edited"

    out = apply_essentials_to_definition(out, [], [], "", [], [], ["Rate: 2500"])
    assert (
        "2000" not in out["nodes"][0]["data"]["prompt"]
        and "- Rate: 2500" in out["nodes"][0]["data"]["prompt"]
    )
    out = apply_essentials_to_definition(out, [], [], "", [], [], [])
    assert out["nodes"][0]["data"]["prompt"] == "own rules"


def test_bad_values_are_refused():
    for bad in (
        {"voice": "nobody"},
        {"max_call_minutes": 7},
        {"owner_phone": "12"},
        {"owner_email": "x"},
    ):
        with pytest.raises(ValueError):
            AgentEssentialsIn(**bad)
    assert AgentEssentialsIn(owner_phone="9876543210").owner_phone == "+919876543210"


async def _owner(db_session):
    slug = uuid.uuid4().hex
    user, _ = await db_session.get_or_create_user_by_provider_id(f"ess-{slug}")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"ess-org-{slug}", user.id
    )
    await db_session.update_user_selected_organization(user.id, org.id)
    return await db_session.get_user_by_id(user.id), org


def _plan(language="ta"):
    return {
        "business_name": "Gym",
        "role": "assistant",
        "language": language,
        "agent_gender": "male",
        "topics": [
            {
                "playbook": "custom",
                "title": "Fees",
                "purpose": "Explain fees",
                "facts": "Monthly 2000",
                "enabled": True,
            }
        ],
    }


async def test_a_planned_agent_really_gets_the_language_and_voice(
    db_session, monkeypatch
):
    async def managed_org(organization_id):
        return SimpleNamespace(
            organization_configuration=OrganizationAIModelConfigurationV2(
                mode="managed", managed=ManagedAIModelConfiguration()
            ),
            source="organization_v2",
        )

    monkeypatch.setattr(onboarding, "get_resolved_ai_model_configuration", managed_org)
    for name in (
        "MANAGED_DEEPSEEK_API_KEY",
        "MANAGED_DEEPGRAM_API_KEY",
        "MANAGED_SARVAM_API_KEY",
    ):
        monkeypatch.setenv(name, "test-key")
    user, org = await _owner(db_session)
    created = await create_workflow_from_plan(
        CreateWorkflowFromPlanRequest(plan=_plan(), voice="amit"), user
    )
    workflow = await db_session.get_workflow(created["id"], organization_id=org.id)
    managed = workflow.released_definition.workflow_configurations[
        "model_configuration_v2_override"
    ]["managed"]
    assert managed["language"] == "ta-IN" and managed["voice"] == "amit"


async def test_saving_essentials_keeps_editor_work_as_a_draft(db_session):
    user, org = await _owner(db_session)
    created = await create_workflow_from_plan(
        CreateWorkflowFromPlanRequest(plan=_plan("en")), user
    )
    wid = created["id"]
    before = await get_agent_essentials(wid, user)
    assert before.language == "en" and before.generated is False

    out = await put_agent_essentials(
        wid,
        AgentEssentialsIn(
            language="hi", agent_gender="female", reply_speed="fast", max_call_minutes=5
        ),
        user,
    )
    assert (out.language, out.reply_speed, out.max_call_minutes) == ("hi", "fast", 5)
    draft = await db_session.get_draft_version(wid)
    assert draft.workflow_configurations["max_call_duration"] == 300
    live = await db_session.get_workflow(wid, organization_id=org.id)
    assert (
        live.released_definition.workflow_configurations.get("max_call_duration") != 300
    )
    released = {
        n["id"]: n["data"].get("prompt")
        for n in live.released_definition.workflow_json["nodes"]
    }
    assert {
        n["id"]: n["data"].get("prompt") for n in draft.workflow_json["nodes"]
    } == released


async def test_a_document_from_another_organization_is_refused(db_session):
    user, _ = await _owner(db_session)
    created = await create_workflow_from_plan(
        CreateWorkflowFromPlanRequest(plan=_plan("en")), user
    )
    with pytest.raises(HTTPException) as e:
        await put_agent_essentials(
            created["id"], AgentEssentialsIn(document_uuids=[str(uuid.uuid4())]), user
        )
    assert e.value.status_code == 422


async def test_the_calculator_switch_adds_and_removes_the_tool(db_session):
    user, _ = await _owner(db_session)
    created = await create_workflow_from_plan(
        CreateWorkflowFromPlanRequest(plan=_plan("en")), user
    )
    wid = created["id"]
    # A planned agent gets it from the start.
    assert (await get_agent_essentials(wid, user)).calculator is True

    async def tools():
        draft = await db_session.get_draft_version(wid)
        return [
            n["data"].get("tool_uuids")
            for n in draft.workflow_json["nodes"]
            if n["type"] == "startCall"
        ][0]

    out = await put_agent_essentials(wid, AgentEssentialsIn(calculator=False), user)
    assert out.calculator is False and not await tools()
    out = await put_agent_essentials(wid, AgentEssentialsIn(calculator=True), user)
    assert out.calculator is True and len(await tools()) == 1
    # Saving something else leaves it alone.
    out = await put_agent_essentials(wid, AgentEssentialsIn(reply_speed="fast"), user)
    assert out.calculator is True and len(await tools()) == 1
