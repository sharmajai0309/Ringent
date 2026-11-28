"""AI call planning and the plan/from-plan endpoints of the dynamic agent builder."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.workflow import router
from api.services.auth.depends import get_user
from api.services.workflow_generator import blueprint_ai
from api.services.workflow_generator.blueprint import validate
from api.services.workflow_generator.description_parser import (
    blueprint_from_sections,
    split_sections,
)

FIXTURE = Path(__file__).parent / "fixtures" / "phone_store_description.md"
TEXT = FIXTURE.read_text()
SECTIONS = split_sections(TEXT)


def _ids(*fragments: str) -> list[int]:
    return [
        s.id for s in SECTIONS if any(f.lower() in s.title.lower() for f in fragments)
    ]


def _ai_plan(**overrides) -> dict:
    plan = {
        "role": "sales assistant of a mobile phone store",
        "topics": [
            {
                "playbook": "discover",
                "title": "Customer needs",
                "section_ids": _ids("Understand"),
                "sample_questions": ["Aapka budget kya hai?"],
            },
            {
                "playbook": "product_info",
                "title": "Phone details",
                "section_ids": _ids("iPhone", "Samsung"),
            },
            {
                "playbook": "pricing",
                "title": "Price and stock",
                "section_ids": _ids("Prices"),
            },
            {
                "playbook": "payments",
                "title": "EMI",
                "section_ids": _ids("EMI", "Other Payment"),
            },
        ],
        "general_section_ids": _ids(
            "Role", "Language", "Unknown", "Privacy", "Closing"
        ),
        "cautions": ["Never invent a price."],
        "capture": [{"name": "budget", "hint": "the caller's budget"}],
    }
    plan.update(overrides)
    return plan


def _fallback():
    return blueprint_from_sections(
        SECTIONS, business_name="Mobile Plaza", use_case="phone store"
    )


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    async def run_inference(self, context, system_instruction=None):
        self.calls.append(context.messages[-1]["content"])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


# --- turning the AI's plan into a blueprint -------------------------------------------


def test_facts_are_the_owners_text_copied_not_written_by_the_model():
    bp = blueprint_ai.blueprint_from_ai_json(_ai_plan(), SECTIONS, _fallback())
    pricing = next(t for t in bp.topics if t.playbook == "pricing")
    assert (
        "Never invent a price or assume that a model is currently in stock."
        in pricing.facts
    )
    assert pricing.sample_questions == []
    assert bp.cautions == ["Never invent a price."]
    assert [c.name for c in bp.capture] == ["budget"]


def test_sections_the_model_leaves_out_are_never_lost():
    bp = blueprint_ai.blueprint_from_ai_json(_ai_plan(), SECTIONS, _fallback())
    kept = bp.general_rules + "".join(t.facts for t in bp.topics)
    for s in SECTIONS:
        assert s.text[:60] in kept, s.title


def test_a_topic_section_filed_as_rules_becomes_a_topic():
    plan = _ai_plan(
        general_section_ids=_ids("Role", "Language", "Warranty", "Unknown", "Closing")
    )
    bp = blueprint_ai.blueprint_from_ai_json(plan, SECTIONS, _fallback())
    support = next(t for t in bp.topics if t.playbook == "support")
    assert "Never invent warranty durations" in support.facts
    assert "Never invent warranty durations" not in bp.general_rules


def test_unknown_playbooks_and_section_ids_are_handled():
    plan = _ai_plan()
    plan["topics"].append(
        {"playbook": "nonsense", "title": "Misc", "section_ids": [999, "x", None]}
    )
    plan["topics"].append(
        {
            "playbook": "custom",
            "title": "Pets",
            "section_ids": _ids("Closing"),
            "purpose": "",
        }
    )
    bp = blueprint_ai.blueprint_from_ai_json(plan, SECTIONS, _fallback())
    assert bp is not None and not validate(bp)
    assert all(t.title != "Misc" for t in bp.topics)  # no sections, custom: dropped


def test_garbage_is_rejected():
    assert (
        blueprint_ai.blueprint_from_ai_json({"raw": "oops"}, SECTIONS, _fallback())
        is None
    )
    assert (
        blueprint_ai.blueprint_from_ai_json({"topics": []}, SECTIONS, _fallback())
        is not None
    )  # all left over


def test_the_model_cannot_rename_the_agent_to_a_mismatched_voice():
    plan = _ai_plan(agent_name="Rohan")
    bp = blueprint_ai.blueprint_from_ai_json(plan, SECTIONS, _fallback())
    assert bp.agent_name == "Priya"


# --- the whole planning step ------------------------------------------------------------


async def _plan(llm, **kw):
    with patch.object(blueprint_ai, "_builder_llm", AsyncMock(return_value=llm)):
        return await blueprint_ai.plan_blueprint(
            organization_id=1,
            business_name="Mobile Plaza",
            use_case="phone store",
            description=TEXT,
            **kw,
        )


@pytest.mark.asyncio
async def test_a_good_ai_plan_is_used():
    bp, source = await _plan(FakeLLM(_ai_plan()))
    assert source == "ai" and len(bp.topics) >= 4


@pytest.mark.asyncio
async def test_the_model_sees_titles_not_the_whole_text():
    llm = FakeLLM(_ai_plan())
    await _plan(llm)
    sent = json.loads(llm.calls[0])
    assert len(sent["sections"]) == len(SECTIONS)
    assert all(len(s["opening"]) <= 200 for s in sent["sections"])


@pytest.mark.asyncio
async def test_a_bad_first_answer_gets_one_repair_attempt():
    llm = FakeLLM("not json at all", _ai_plan())
    bp, source = await _plan(llm)
    assert source == "ai" and len(llm.calls) == 2 and "rejected" in llm.calls[1]


@pytest.mark.asyncio
async def test_it_falls_back_to_the_headings_when_the_model_keeps_failing():
    bp, source = await _plan(FakeLLM(RuntimeError("down"), RuntimeError("down")))
    assert source == "headings" and bp.topics


@pytest.mark.asyncio
async def test_it_falls_back_when_there_is_no_model():
    bp, source = await _plan(None)
    assert source == "headings" and bp.topics


@pytest.mark.asyncio
async def test_ai_can_be_switched_off():
    llm = FakeLLM(_ai_plan())
    bp, source = await _plan(llm, use_ai=False)
    assert source == "headings" and llm.calls == []


# --- the endpoints ------------------------------------------------------------------------


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_user] = lambda: SimpleNamespace(
        id=1, provider_id="p1", selected_organization_id=11
    )
    return TestClient(app)


def _created():
    return SimpleNamespace(
        id=7,
        name="Mobile Plaza - assistant (inbound)",
        status="active",
        created_at="2026-01-01T00:00:00Z",
        current_definition_id=1,
        template_context_variables={},
        call_disposition_codes={},
        workflow_configurations={},
    )


def test_plan_endpoint_returns_an_editable_plan_without_creating_anything(client):
    with patch("api.routes.workflow.db_client.create_workflow", AsyncMock()) as create:
        response = client.post(
            "/workflow/create/plan",
            json={
                "business_name": "Mobile Plaza",
                "activity_description": TEXT,
                "use_ai": False,
            },
        )
    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "headings" and data["plan"]["topics"]
    create.assert_not_called()


def test_a_long_description_is_accepted(client):
    big = (
        TEXT * 4
    )  # about 18,000 characters; the old builder cut everything after 2,000
    response = client.post(
        "/workflow/create/plan",
        json={
            "business_name": "Mobile Plaza",
            "activity_description": big,
            "use_ai": False,
        },
    )
    assert response.status_code == 200


def test_an_oversized_description_is_refused(client):
    response = client.post(
        "/workflow/create/plan",
        json={
            "business_name": "X",
            "activity_description": "a" * 40_000,
            "use_ai": False,
        },
    )
    assert response.status_code == 422


def test_from_plan_builds_and_saves_the_hub_workflow(client):
    plan = client.post(
        "/workflow/create/plan",
        json={
            "business_name": "Mobile Plaza",
            "activity_description": TEXT,
            "use_ai": False,
        },
    ).json()["plan"]
    with (
        patch(
            "api.routes.workflow.db_client.create_workflow",
            AsyncMock(return_value=_created()),
        ) as create,
        patch(
            "api.routes.workflow.db_client.get_workflow",
            AsyncMock(return_value=_created()),
        ),
        patch("api.routes.onboarding.put_agent_essentials", AsyncMock()) as essentials,
        patch("api.routes.workflow.publish_workflow", AsyncMock()) as publish,
        patch("api.routes.workflow.capture_event"),
    ):
        response = client.post("/workflow/create/from-plan", json={"plan": plan})
    assert response.status_code == 200
    # The language and the voice are really set, and the agent stays live.
    essentials.assert_awaited_once()
    assert essentials.await_args.args[1].language == plan["language"]
    publish.assert_awaited_once()
    saved = create.call_args.kwargs["workflow_definition"]
    assert (
        len(saved["nodes"]) >= 12 and create.call_args.kwargs["organization_id"] == 11
    )


def test_from_plan_rejects_an_unusable_plan(client):
    plan = {"business_name": "X", "topics": []}
    response = client.post("/workflow/create/from-plan", json={"plan": plan})
    assert response.status_code == 422 and "topic" in response.json()["detail"]


def test_from_plan_says_so_when_outbound_is_asked_for(client):
    plan = client.post(
        "/workflow/create/plan",
        json={"business_name": "M", "activity_description": TEXT, "use_ai": False},
    ).json()["plan"]
    plan["call_type"] = "OUTBOUND"
    response = client.post("/workflow/create/from-plan", json={"plan": plan})
    assert response.status_code == 422 and "inbound" in response.json()["detail"]
