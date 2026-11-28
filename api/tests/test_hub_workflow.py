"""The dynamic agent builder: sections -> blueprint -> hub-and-spokes workflow."""

from pathlib import Path

import pytest

from api.services.workflow.dto import ReactFlowDTO
from api.services.workflow.workflow_graph import WorkflowGraph, transition_tool_name
from api.services.workflow_generator.blueprint import (
    MAX_TOPICS,
    Blueprint,
    Topic,
    blueprint_from_dict,
    blueprint_to_dict,
    normalize,
    validate,
)
from api.services.workflow_generator.description_parser import (
    blueprint_from_sections,
    split_sections,
)
from api.services.workflow_generator.hub import build_hub_workflow
from api.services.workflow_generator.playbooks import PLAYBOOKS, playbook_for_heading

FIXTURE = Path(__file__).parent / "fixtures" / "phone_store_description.md"


def _phone_store(**kw) -> Blueprint:
    return blueprint_from_sections(
        split_sections(FIXTURE.read_text()),
        business_name="Mobile Plaza",
        use_case="phone store",
        **kw,
    )


def _graph(definition: dict) -> WorkflowGraph:
    return WorkflowGraph(ReactFlowDTO.model_validate(definition))


# --- reading the owner's description -----------------------------------------------


def test_the_description_is_split_at_its_headings():
    sections = split_sections(FIXTURE.read_text())
    titles = [s.title for s in sections]
    assert len(sections) == 16
    assert titles[0].startswith("Role") and titles[-1] == "Call Closing"
    assert "EMI and No-Cost EMI Assistance" in titles


@pytest.mark.parametrize(
    "heading, playbook",
    [
        ("2. Understand the Customer's Requirements", "discover"),
        ("5. Technical Specifications and Model Comparisons", "compare"),
        ("6. Current Prices and Stock Availability", "pricing"),
        ("7. Credit Card and Debit Card Discounts", "offers"),
        ("8. EMI and No-Cost EMI Assistance", "payments"),
        ("10. Exchange and Upgrade Assistance", "exchange"),
        ("11. Warranty, Accessories and After-Sales Support", "support"),
        ("3. Apple iPhone Product Knowledge", "product_info"),
        ("13. Handling Unknown Information", None),
    ],
)
def test_headings_map_to_the_right_playbook(heading, playbook):
    assert playbook_for_heading(heading) == playbook


def test_nothing_the_owner_wrote_is_lost():
    text = FIXTURE.read_text()
    bp = _phone_store()
    kept = bp.general_rules + "".join(t.facts for t in bp.topics)
    for sentence in (
        "Never invent a price or assume that a model is currently in stock.",
        "Do not promise a fixed exchange amount without a verified valuation.",
        "Never ask customers for a card PIN, UPI PIN, banking password, OTP or card security code.",
        "Do not claim that one phone is better in every category.",
    ):
        assert sentence in text and sentence in kept


def test_a_description_without_headings_is_cut_into_chunks():
    text = "\n\n".join(f"Paragraph {i}. " + "word " * 120 for i in range(8))
    sections = split_sections(text)
    assert len(sections) > 1 and all(s.text for s in sections)


def test_an_empty_description_gives_no_sections():
    assert split_sections("   ") == []


# --- the blueprint ---------------------------------------------------------------


def test_the_phone_store_gets_a_topic_per_thing_callers_ask_about():
    bp = _phone_store()
    assert {t.playbook for t in bp.topics} >= {
        "discover",
        "pricing",
        "offers",
        "payments",
        "exchange",
        "support",
        "compare",
    }
    assert len(bp.topics) <= MAX_TOPICS
    assert bp.role == "Professional Mobile Store Sales Assistant"
    assert not validate(bp)


def test_too_many_topics_are_merged_not_dropped():
    topics = [
        Topic("custom", f"Topic {i}", facts=f"fact {i}", purpose="x") for i in range(14)
    ]
    from api.services.workflow_generator.description_parser import _limit_topics

    limited = _limit_topics(topics)
    assert len(limited) <= MAX_TOPICS
    assert all(f"fact {i}" in "".join(t.facts for t in limited) for i in range(14))


def test_blueprint_round_trips_through_json():
    bp = _phone_store()
    again = blueprint_from_dict(blueprint_to_dict(bp))
    assert blueprint_to_dict(again) == blueprint_to_dict(normalize(bp))


def test_validation_catches_unusable_plans():
    bp = Blueprint(business_name="X", role="r", topics=[])
    assert validate(bp)
    bp.topics = [Topic("pricing", "Same"), Topic("offers", "same")]
    assert any("same name" in p for p in validate(bp))
    bp.topics = [Topic("custom", "Misc")]
    assert any("purpose" in p for p in validate(bp))


# --- the workflow ----------------------------------------------------------------


def test_the_flow_is_a_valid_hub_and_spokes_workflow():
    bp = _phone_store()
    definition = build_hub_workflow(bp)["workflow_definition"]
    _graph(definition)
    kinds = [n["type"] for n in definition["nodes"]]
    assert kinds.count("agentNode") >= len(bp.topics) + 1  # topics, menu
    assert len(definition["nodes"]) >= 12


def test_every_topic_is_reachable_and_returns_to_the_menu():
    definition = build_hub_workflow(_phone_store())["workflow_definition"]
    edges = definition["edges"]
    topic_ids = [
        n["id"] for n in definition["nodes"] if int(n["id"]) >= 10 and n["id"] != "9"
    ]
    for tid in topic_ids:
        assert any(e["source"] == "3" and e["target"] == tid for e in edges)
        assert any(e["source"] == tid and e["target"] == "3" for e in edges)


def test_caller_is_done_goes_straight_to_the_end_from_every_step():
    definition = build_hub_workflow(_phone_store())["workflow_definition"]
    talking = {
        n["id"] for n in definition["nodes"] if n["type"] in ("agentNode", "startCall")
    }
    done = [e for e in definition["edges"] if e["data"]["label"] == "Caller is done"]
    assert {e["source"] for e in done} == talking
    assert all(e["target"] == "9" for e in done)
    assert all(e["data"]["transition_speech"] for e in done)


def test_pathway_function_names_are_unique_and_plain_ascii():
    definition = build_hub_workflow(_phone_store())["workflow_definition"]
    per_source: dict[str, list[str]] = {}
    for e in definition["edges"]:
        per_source.setdefault(e["source"], []).append(
            transition_tool_name(e["data"]["label"])
        )
    for names in per_source.values():
        assert len(names) == len(set(names))
    assert all(
        set(n) <= set("abcdefghijklmnopqrstuvwxyz0123456789_")
        for ns in per_source.values()
        for n in ns
    )


def test_non_english_topic_titles_still_make_valid_function_names():
    bp = _phone_store()
    bp.topics[1].title = "किस्त और ईएमआई"
    bp.topics[2].title = "ऑफर"
    definition = build_hub_workflow(bp)["workflow_definition"]
    _graph(definition)
    labels = [e["data"]["label"] for e in definition["edges"] if e["source"] == "3"]
    assert len(labels) == len(set(labels))


def test_every_step_can_answer_from_all_the_facts():
    bp = _phone_store()
    definition = build_hub_workflow(bp)["workflow_definition"]
    glob = next(n for n in definition["nodes"] if n["type"] == "globalNode")["data"][
        "prompt"
    ]
    assert "Never guarantee debit-card EMI eligibility" in glob
    assert "Never invent a price" in glob
    # Once, not again in the step.
    pricing = next(t for t in bp.topics if t.playbook == "pricing")
    nodes = {n["data"]["name"]: n["data"]["prompt"] for n in definition["nodes"]}
    assert "Never invent a price or assume" not in nodes[pricing.title]


def test_no_step_holds_a_question_back():
    definition = build_hub_workflow(_phone_store())["workflow_definition"]
    for node in definition["nodes"]:
        prompt = node["data"]["prompt"]
        assert "Do not answer questions" not in prompt
        assert "Never answer questions" not in prompt
        assert "do NOT answer" not in prompt
    assert "Ask Name" not in [n["data"]["name"] for n in definition["nodes"]]


def test_the_opening_goes_straight_to_a_topic():
    definition = build_hub_workflow(_phone_store())["workflow_definition"]
    from_menu = {e["target"] for e in definition["edges"] if e["source"] == "3"}
    from_opening = {e["target"] for e in definition["edges"] if e["source"] == "1"}
    assert from_menu <= from_opening and "9" in from_opening


def test_the_global_prompt_carries_the_owners_rules_and_the_safety_rules():
    glob = next(
        n
        for n in build_hub_workflow(_phone_store())["workflow_definition"]["nodes"]
        if n["type"] == "globalNode"
    )["data"]["prompt"]
    assert "Never ask customers for a card PIN" in glob
    assert "never a reason to end the call" in glob
    assert "(Waiting" not in glob.replace("never write brackets", "")


def test_the_goodbye_extracts_what_was_captured():
    definition = build_hub_workflow(_phone_store())["workflow_definition"]
    end = next(n for n in definition["nodes"] if n["id"] == "9")["data"]
    assert end["extraction_enabled"]
    assert {v["name"] for v in end["extraction_variables"]} >= {
        "customer_name",
        "interested_in",
    }


def test_the_name_is_asked_only_when_collecting_it():
    def glob(bp):
        definition = build_hub_workflow(bp)["workflow_definition"]
        _graph(definition)
        return next(n for n in definition["nodes"] if n["type"] == "globalNode")[
            "data"
        ]["prompt"]

    bp = _phone_store()
    assert "ask for the caller's name once" in glob(bp)
    bp.collect_name = False
    assert "ask for the caller's name once" not in glob(bp)


def test_disabled_topics_are_left_out():
    bp = _phone_store()
    bp.topics[0].enabled = False
    definition = build_hub_workflow(bp)["workflow_definition"]
    assert bp.topics[0].title not in [n["data"]["name"] for n in definition["nodes"]]


def test_english_agents_get_english_words():
    bp = _phone_store(language="en")
    definition = build_hub_workflow(bp)["workflow_definition"]
    start = next(n for n in definition["nodes"] if n["type"] == "startCall")["data"]
    assert start["greeting"].startswith("Hello, this is Priya from Mobile Plaza")


def test_outbound_is_not_supported_yet_and_says_so():
    bp = _phone_store()
    bp.call_type = "OUTBOUND"
    with pytest.raises(ValueError, match="inbound"):
        build_hub_workflow(bp)


def test_every_playbook_is_known_to_the_builder():
    assert {"discover", "pricing", "offers", "payments", "exchange", "support"} <= set(
        PLAYBOOKS
    )


def test_every_generated_agent_puts_the_caller_first():
    from api.services.workflow_generator.smb_template import (
        SmbBusiness,
        build_smb_workflow,
    )
    from api.services.workflow_generator.template import (
        CALLER_FIRST_RULES,
        WorkflowSlots,
        build_workflow_definition,
    )

    definitions = [
        build_hub_workflow(_phone_store())["workflow_definition"],
        build_smb_workflow(SmbBusiness(business_name="Glow", business_type="salon"))[
            "workflow_definition"
        ],
        build_workflow_definition(
            WorkflowSlots(
                call_type="INBOUND",
                workflow_name="Glow",
                agent_name="Priya",
                company_name="Glow",
                purpose="book",
                use_cases=["book"],
                goals=["book"],
            )
        ),
    ]
    for definition in definitions:
        glob = next(n for n in definition["nodes"] if n["type"] == "globalNode")[
            "data"
        ]["prompt"]
        assert CALLER_FIRST_RULES in glob


def test_a_request_is_noted_only_with_a_number_to_call_back():
    definition = build_hub_workflow(_phone_store())["workflow_definition"]
    glob = next(n for n in definition["nodes"] if n["type"] == "globalNode")["data"]
    assert "which phone number the team should call back on" in glob["prompt"]
