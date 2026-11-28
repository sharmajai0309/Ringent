"""Tests for the local workflow generator (no external platform involved)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.workflow import router
from api.services.auth.depends import get_user
from api.services.workflow.dto import ReactFlowDTO
from api.services.workflow.workflow_graph import WorkflowGraph
from api.services.workflow_generator import generator
from api.services.workflow_generator.template import (
    DEFAULT_LANGUAGE_INSTRUCTION,
    QuestionGroup,
    WorkflowSlots,
    build_workflow_definition,
)

LLM_JSON = {
    "workflow_name": "Table Booking",
    "agent_name": "Priya",
    "company_name": "Spice Garden",
    "purpose": "handling table booking requests for the Spice Garden restaurant",
    "use_cases": ["new table bookings", "checking availability"],
    "goals": ["Find the number of guests", "Confirm date and time"],
    "question_groups": [
        {"topic": "Number of Guests", "questions": ["Kitne log aa rahe hain?"]},
        {"topic": "bad", "questions": []},
        "not-a-dict",
    ],
    "wrap_up": ["Repeat the booking details."],
    "language_instruction": "Reply in Hinglish.",
}


def _assert_valid(definition: dict) -> None:
    WorkflowGraph(ReactFlowDTO.model_validate(definition))


@pytest.mark.parametrize("call_type", ["INBOUND", "OUTBOUND"])
def test_built_definition_is_a_valid_workflow(call_type):
    slots = WorkflowSlots(
        call_type=call_type,
        workflow_name="Test",
        agent_name="Sam",
        company_name="",
        purpose="testing",
        use_cases=["a"],
        goals=["b"],
        question_groups=[QuestionGroup(topic="Name", questions=["Your name?"])],
        wrap_up=["Bye"],
    )
    definition = build_workflow_definition(slots)
    _assert_valid(definition)
    start = next(n for n in definition["nodes"] if n["type"] == "startCall")
    assert start["data"]["detect_voicemail"] is (call_type == "OUTBOUND")


def test_slots_from_llm_json_keeps_only_usable_groups():
    slots = generator.slots_from_llm_json(LLM_JSON, "INBOUND", "Booking", "desc")
    assert slots is not None
    assert slots.agent_name == "Priya"
    assert [g.topic for g in slots.question_groups] == ["Number of Guests"]
    main = build_workflow_definition(slots)["nodes"][2]["data"]["prompt"]
    assert '1. "Kitne log aa rahe hain?"' in main


def test_llm_placeholders_cannot_become_template_variables():
    data = {**LLM_JSON, "wrap_up": ["Booking for {date} at {{time}}"]}
    slots = generator.slots_from_llm_json(data, "INBOUND", "Booking", "desc")
    assert slots.wrap_up == ["Booking for [date] at [[time]]"]


def test_slots_from_llm_json_rejects_missing_core_fields():
    assert generator.slots_from_llm_json({"raw": "oops"}, "INBOUND", "x", "y") is None


@pytest.mark.asyncio
async def test_generate_falls_back_without_llm():
    with patch.object(generator, "_llm_slots", AsyncMock(return_value=None)):
        result = await generator.generate_workflow(
            organization_id=1,
            call_type="outbound",
            use_case="Lead Qualification",
            activity_description="Qualify real-estate leads.",
        )
    assert result["name"] == "Lead Qualification - outbound"
    _assert_valid(result["workflow_definition"])
    assert "Qualify real-estate leads." in str(result["workflow_definition"])


@pytest.mark.asyncio
async def test_generate_survives_llm_exception():
    with patch.object(
        generator, "_llm_slots", AsyncMock(side_effect=RuntimeError("x"))
    ):
        result = await generator.generate_workflow(
            organization_id=1,
            call_type="INBOUND",
            use_case="Support",
            activity_description="Help customers.",
        )
    _assert_valid(result["workflow_definition"])


def test_template_route_creates_workflow_from_generator():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_user] = lambda: SimpleNamespace(
        id=1, provider_id="provider-1", selected_organization_id=11
    )
    generated = {
        "name": "Booking - inbound",
        "workflow_definition": build_workflow_definition(
            generator.slots_from_llm_json(LLM_JSON, "INBOUND", "Booking", "d")
        ),
    }
    created = SimpleNamespace(
        id=5,
        name="Booking - inbound",
        status="active",
        created_at="2026-01-01T00:00:00Z",
        current_definition_id=1,
        template_context_variables={},
        call_disposition_codes={},
        workflow_configurations={},
    )
    with (
        patch(
            "api.routes.workflow.generate_workflow", AsyncMock(return_value=generated)
        ),
        patch(
            "api.routes.workflow.db_client.create_workflow",
            AsyncMock(return_value=created),
        ),
        patch("api.routes.workflow.capture_event"),
    ):
        response = TestClient(app).post(
            "/workflow/create/template",
            json={
                "call_type": "inbound",
                "use_case": "Booking",
                "activity_description": "Book tables",
            },
        )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Booking - inbound"


def _global_prompt_of(slots: WorkflowSlots) -> str:
    definition = build_workflow_definition(slots)
    return next(n for n in definition["nodes"] if n["type"] == "globalNode")["data"][
        "prompt"
    ]


def test_no_language_given_defaults_to_hinglish():
    slots = generator._fallback_slots("INBOUND", "Support", "Help customers.")
    assert slots.agent_name == "Priya"
    prompt = _global_prompt_of(slots)
    assert DEFAULT_LANGUAGE_INSTRUCTION in prompt
    assert "Hinglish" in prompt


def test_explicit_language_instruction_replaces_default():
    slots = generator.slots_from_llm_json(LLM_JSON, "INBOUND", "Booking", "desc")
    prompt = _global_prompt_of(slots)
    assert "Reply in Hinglish." in prompt
    assert DEFAULT_LANGUAGE_INSTRUCTION not in prompt


def test_business_details_reach_the_agent_verbatim():
    description = "Clinic khula hai Monday se Saturday, 10 se 7. Fees {500} rupees."
    for slots in (
        generator.slots_from_llm_json(LLM_JSON, "INBOUND", "Booking", description),
        generator._fallback_slots("INBOUND", "Booking", description),
    ):
        prompt = _global_prompt_of(slots)
        assert "## BUSINESS DETAILS" in prompt
        assert "Monday se Saturday, 10 se 7" in prompt
        # Braces would become template variables; they stay literal.
        assert "[500]" in prompt and "{500}" not in prompt


def test_generated_prompts_do_not_tell_the_agent_to_hang_up_on_confusion():
    """An unclear or off-topic reply must never end the call (it did, on a live agent)."""
    for call_type in ("INBOUND", "OUTBOUND"):
        slots = WorkflowSlots(
            call_type=call_type,
            workflow_name="Test",
            agent_name="Sam",
            company_name="",
            purpose="testing",
            use_cases=["a"],
            goals=["b"],
            question_groups=[],
            wrap_up=[],
        )
        definition = build_workflow_definition(slots)
        text = " ".join(
            n["data"].get("prompt", "") for n in definition["nodes"]
        ) + " ".join(e["data"]["condition"] for e in definition["edges"])
        assert "confused, or does not want to continue" not in text
        assert "politely end the call" not in text
        assert "UNCLEAR OR OFF-TOPIC CALLERS" in text
        assert "(Waiting for user)" in text  # named only as something never to write
