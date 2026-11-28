"""The path a call takes inside the ready-made agent is the same in every variant.

Checked for every language, business type and combination of options: each step
can be reached from the opening, every step can reach the goodbye, and the
pathway names the model chooses between are valid and not repeated.
"""

from collections import defaultdict, deque

import pytest

from api.routes.workflow import _transition_tool_name_validation_errors
from api.services.workflow.dto import ReactFlowDTO
from api.services.workflow.workflow_graph import WorkflowGraph
from api.services.workflow_generator.smb_languages import LANGUAGES
from api.services.workflow_generator.smb_template import (
    BUSINESS_TYPES,
    BusinessHours,
    CalendarBooking,
    Faq,
    OwnerTransfer,
    SmbBusiness,
    WhatsAppConfirmation,
    build_smb_workflow,
)

# The nodes a call walks through. Follow-up nodes (email, WhatsApp) and the global
# prompt are not on the call's path: they run after it or alongside it.
CALL_NODE_TYPES = {"startCall", "agentNode", "endCall"}

OPTIONS = {
    "plain": {},
    "calendar": {"calendar": CalendarBooking("cal", "Booking Calendar")},
    "transfer": {"transfer": OwnerTransfer("t-1")},
    "everything": {
        "calendar": CalendarBooking("cal", "Booking Calendar"),
        "transfer": OwnerTransfer("t-1"),
        "whatsapp": WhatsAppConfirmation("pn", "tok", "booking"),
        "owner_email": "o@example.com",
    },
}


def _build(language, business_type, option, extras):
    business = SmbBusiness(
        "Glow Salon",
        business_type,
        language,
        hours=BusinessHours() if extras else None,
        faqs=(Faq("Parking?", "Free."),) if extras else (),
    )
    return build_smb_workflow(business, **OPTIONS[option])["workflow_definition"]


def _walk(definition):
    nodes = {n["id"]: n for n in definition["nodes"]}
    out, back = defaultdict(list), defaultdict(list)
    for edge in definition["edges"]:
        out[edge["source"]].append(edge["target"])
        back[edge["target"]].append(edge["source"])
    return nodes, out, back


def _reach(start, graph):
    seen, queue = {start}, deque([start])
    while queue:
        for nxt in graph[queue.popleft()]:
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


@pytest.mark.parametrize("extras", [False, True])
@pytest.mark.parametrize("option", OPTIONS)
@pytest.mark.parametrize("business_type", BUSINESS_TYPES)
@pytest.mark.parametrize("language", LANGUAGES)
def test_every_step_is_reachable_and_every_step_can_end_the_call(
    language, business_type, option, extras
):
    definition = _build(language, business_type, option, extras)
    WorkflowGraph(ReactFlowDTO.model_validate(definition))  # the real validators
    nodes, out, back = _walk(definition)

    starts = [i for i, n in nodes.items() if n["type"] == "startCall"]
    ends = [i for i, n in nodes.items() if n["type"] == "endCall"]
    assert len(starts) == 1 and len(ends) == 1

    on_call = {i for i, n in nodes.items() if n["type"] in CALL_NODE_TYPES}
    from_start = _reach(starts[0], out)
    to_end = _reach(ends[0], back)
    assert on_call <= from_start, f"unreachable: {sorted(on_call - from_start)}"
    assert on_call <= to_end, f"dead ends: {sorted(on_call - to_end)}"
    assert not out[ends[0]]  # nothing happens after the goodbye


@pytest.mark.parametrize("option", OPTIONS)
@pytest.mark.parametrize("language", LANGUAGES)
def test_the_pathway_names_are_valid_and_each_step_offers_distinct_ones(
    language, option
):
    definition = _build(language, "clinic", option, True)
    nodes, out, _ = _walk(definition)

    assert _transition_tool_name_validation_errors(definition) == []
    labels = defaultdict(list)
    for edge in definition["edges"]:
        assert edge["source"] in nodes and edge["target"] in nodes
        assert edge["source"] != edge["target"]
        labels[edge["source"]].append(edge["data"]["label"])
    for source, names in labels.items():
        assert len(names) == len(set(names)), (
            f"step {source} repeats a pathway: {names}"
        )
    # the opening offers the two ways into the agent's work, and a way to finish
    start = next(i for i, n in nodes.items() if n["type"] == "startCall")
    assert sorted(labels[start]) == [
        "Book appointment",
        "Caller is done",
        "Leave a message",
    ]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_caller_who_only_leaves_a_message_never_passes_a_booking_step(language):
    definition = _build(language, "salon", "everything", True)
    nodes, out, _ = _walk(definition)
    start = next(i for i, n in nodes.items() if n["type"] == "startCall")
    message_first = next(
        e["target"]
        for e in definition["edges"]
        if e["source"] == start and e["data"]["label"] == "Leave a message"
    )

    path = _reach(message_first, out)
    booking_steps = {
        "Ask Name",
        "Ask Day and Time",
        "Find a Time",
        "Book the Time",
        "Confirm Booking",
    }
    assert not {nodes[i]["data"]["name"] for i in path} & booking_steps
    assert any(nodes[i]["type"] == "endCall" for i in path)


@pytest.mark.parametrize("language", LANGUAGES)
def test_tools_sit_only_on_the_steps_that_need_them(language):
    definition = _build(language, "salon", "everything", True)
    with_tools = {
        n["data"]["name"]: n["data"]["tool_uuids"]
        for n in definition["nodes"]
        if n["data"].get("tool_uuids")
    }
    assert with_tools == {
        "start call": ["t-1"],
        "Find a Time": ["cal"],
        "Book the Time": ["cal"],
    }
