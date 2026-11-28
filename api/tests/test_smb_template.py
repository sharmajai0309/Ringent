"""The ready-made small-business booking agent."""

import re

import pytest

from api.services.workflow.dto import ReactFlowDTO
from api.services.workflow.workflow_graph import WorkflowGraph
from api.services.workflow_generator.smb_languages import TEXT, WHATSAPP_LANGUAGE
from api.services.workflow_generator.smb_template import (
    BUSINESS_TYPES,
    CALL_DISPOSITIONS,
    LANGUAGES,
    CalendarBooking,
    Faq,
    OwnerTransfer,
    SmbBusiness,
    WhatsAppConfirmation,
    build_smb_workflow,
    greeting_text,
    transfer_message,
)


def _build(**kw):
    return build_smb_workflow(SmbBusiness(business_name="Glow Salon", **kw))


@pytest.mark.parametrize("business_type", BUSINESS_TYPES)
@pytest.mark.parametrize("language", LANGUAGES)
def test_every_variant_is_a_valid_workflow(business_type, language):
    definition = _build(business_type=business_type, language=language)[
        "workflow_definition"
    ]
    WorkflowGraph(ReactFlowDTO.model_validate(definition))


def test_flow_is_greeting_name_when_confirm_goodbye():
    definition = _build()["workflow_definition"]
    names = {n["id"]: n["data"]["name"] for n in definition["nodes"]}
    path = [("1", "5"), ("5", "6"), ("6", "2"), ("2", "4")]
    edges = {(e["source"], e["target"]) for e in definition["edges"]}
    assert set(path) <= edges
    assert names["5"] == "Ask Name" and names["2"] == "Confirm Booking"


def test_every_talking_step_can_finish_the_call():
    definition = _build()["workflow_definition"]
    talking = {
        n["id"] for n in definition["nodes"] if n["type"] in ("agentNode", "startCall")
    }
    done = [e for e in definition["edges"] if e["data"]["label"] == "Caller is done"]
    assert {e["source"] for e in done} == talking
    assert all(e["target"] == "4" and e["data"]["transition_speech"] for e in done)


def test_booking_details_are_extracted_on_the_confirm_step():
    nodes = {n["id"]: n for n in _build()["workflow_definition"]["nodes"]}
    confirm = nodes["2"]["data"]
    assert confirm["extraction_enabled"]
    assert {v["name"] for v in confirm["extraction_variables"]} == {
        "customer_name",
        "appointment_day",
        "appointment_time",
        "call_status",
        "contact_number",
        "quoted_price",
    }


def test_a_gym_learns_goal_and_service_from_the_transcript_without_asking():
    built = build_smb_workflow(SmbBusiness("Fit Club", "gym"))["workflow_definition"]
    names = [n["data"].get("name") for n in built["nodes"]]
    confirm = next(n for n in built["nodes"] if n["id"] == "2")["data"]
    captured = {v["name"] for v in confirm["extraction_variables"]}
    assert {"service_wanted", "fitness_goal", "quoted_price"} <= captured
    assert not any(str(n).startswith("Ask Service") for n in names)  # no extra turn


def test_without_a_calendar_nothing_is_called_booked():
    plain = _build()["workflow_definition"]
    booked = build_smb_workflow(
        SmbBusiness("Glow Salon"),
        calendar=CalendarBooking(tool_uuid="t-1", tool_name="Booking Calendar"),
    )["workflow_definition"]

    def said_on_confirm(definition):
        edge = next(
            e for e in definition["edges"] if e["data"]["label"] == "Booking confirmed"
        )
        return edge["data"]["transition_speech"]

    def global_prompt(definition):
        return next(n for n in definition["nodes"] if n["id"] == "0")["data"]["prompt"]

    lang = SmbBusiness("Glow Salon").language
    assert TEXT[lang]["requested"] in said_on_confirm(plain)
    assert "Nothing is booked on this call" in global_prompt(plain)
    assert TEXT[lang]["confirmed"] in said_on_confirm(booked)
    assert "Nothing is booked on this call" not in global_prompt(booked)


def test_each_step_prompt_asks_for_one_thing():
    """No step prompt may hold a second, separate question to ask."""
    nodes = {n["id"]: n["data"] for n in _build()["workflow_definition"]["nodes"]}
    # The only step that offers several example questions is day-and-time, and
    # it says to do "exactly one of these".
    assert "exactly one of these" in nodes["6"]["prompt"]
    for node_id in ("1", "5", "2"):
        assert nodes[node_id]["prompt"].count("Example:") <= 1


def test_prompts_have_no_template_placeholders():
    definition = _build(details="Open 10 to 8, Sundays closed.")["workflow_definition"]
    for node in definition["nodes"]:
        prompt = node["data"]["prompt"]
        assert not re.search(r"\{[a-z_]+\}", prompt), node["data"]["name"]
    glob = next(n for n in definition["nodes"] if n["type"] == "globalNode")
    assert "Sundays closed" in glob["data"]["prompt"]


def test_greeting_follows_language_and_gender():
    hi_f = greeting_text(SmbBusiness("Glow Salon", language="hi"))
    hi_m = greeting_text(SmbBusiness("Glow Salon", language="hi", agent_gender="male"))
    en = greeting_text(SmbBusiness("Glow Salon", language="en"))
    assert "बोल रही हूँ" in hi_f and "Priya" in hi_f
    assert "बोल रहा हूँ" in hi_m and "Amit" in hi_m
    assert en.startswith("Hello, this is Priya from Glow Salon")


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        SmbBusiness("  ")
    with pytest.raises(ValueError):
        SmbBusiness("X", business_type="bank")
    with pytest.raises(ValueError):
        SmbBusiness("X", language="fr")


# --- with a Cal.com calendar tool -------------------------------------------------


def _with_calendar(**kw):
    from api.services.workflow_generator.smb_template import CalendarBooking

    cal = CalendarBooking(tool_uuid="tool-1", tool_name="Booking Calendar")
    return build_smb_workflow(SmbBusiness("Glow Salon", **kw), calendar=cal)


@pytest.mark.parametrize("language", LANGUAGES)
def test_calendar_variant_is_a_valid_workflow(language):
    definition = _with_calendar(language=language)["workflow_definition"]
    WorkflowGraph(ReactFlowDTO.model_validate(definition))


def test_calendar_variant_attaches_the_tool_and_names_its_functions():
    definition = _with_calendar()["workflow_definition"]
    nodes = {n["id"]: n["data"] for n in definition["nodes"]}
    assert nodes["6"]["tool_uuids"] == ["tool-1"] and nodes["2"]["tool_uuids"] == [
        "tool-1"
    ]
    assert "`booking_calendar_check_availability`" in nodes["6"]["prompt"]
    assert "`booking_calendar_book`" in nodes["2"]["prompt"]
    # The slot-finding step must not be told to book, nor the booking step to search.
    assert (
        "ONLY the function `booking_calendar_check_availability`"
        in nodes["6"]["prompt"]
    )
    assert "ONLY the function `booking_calendar_book`" in nodes["2"]["prompt"]


def test_calendar_variant_can_go_back_to_find_another_time():
    definition = _with_calendar()["workflow_definition"]
    edges = {(e["source"], e["target"]): e for e in definition["edges"]}
    assert ("2", "6") in edges and ("2", "4") in edges
    ids = [e["id"] for e in definition["edges"]]
    assert len(ids) == len(set(ids))


def test_without_a_calendar_no_node_carries_a_tool():
    definition = _build()["workflow_definition"]
    assert all("tool_uuids" not in n["data"] for n in definition["nodes"])


def test_calendar_prompt_names_the_real_pathway_functions():
    """The booking step tells the model the exact function names to call."""
    from api.services.workflow.workflow_graph import transition_tool_name

    definition = _with_calendar()["workflow_definition"]
    book_prompt = next(n for n in definition["nodes"] if n["id"] == "2")["data"][
        "prompt"
    ]
    labels = {e["data"]["label"] for e in definition["edges"] if e["source"] == "2"}
    # "Caller is done" is the same in every step, so the global rules name it.
    for label in labels - {"Caller is done"}:
        assert f"`{transition_tool_name(label)}`" in book_prompt


# --- WhatsApp confirmation --------------------------------------------------------


def _with_whatsapp(**kw):
    from api.services.workflow_generator.smb_template import WhatsAppConfirmation

    wa = WhatsAppConfirmation(
        phone_number_id=" 123456 ",
        access_token="tok",
        template_name="booking_confirmed",
    )
    return build_smb_workflow(SmbBusiness("Glow Salon", **kw), whatsapp=wa)


@pytest.mark.parametrize("language", LANGUAGES)
def test_whatsapp_variant_is_a_valid_workflow_and_adds_a_standalone_node(language):
    definition = _with_whatsapp(language=language)["workflow_definition"]
    WorkflowGraph(ReactFlowDTO.model_validate(definition))
    node = next(n for n in definition["nodes"] if n["type"] == "whatsapp_followup")
    assert node["data"]["whatsapp_language"] == WHATSAPP_LANGUAGE[language]
    assert node["data"]["whatsapp_phone_number_id"] == "123456"
    # A post-call action: it must not take part in the conversation graph.
    assert not [
        e for e in definition["edges"] if node["id"] in (e["source"], e["target"])
    ]


def test_whatsapp_node_passes_the_node_validator():
    from api.services.integrations.whatsapp.node import WhatsAppFollowupNodeData

    definition = _with_whatsapp()["workflow_definition"]
    node = next(n for n in definition["nodes"] if n["type"] == "whatsapp_followup")
    WhatsAppFollowupNodeData.model_validate(node["data"])


def test_whatsapp_needs_all_three_credentials():
    from api.services.workflow_generator.smb_template import WhatsAppConfirmation

    with pytest.raises(ValueError):
        WhatsAppConfirmation(phone_number_id="", access_token="t", template_name="n")


def test_suggested_template_has_three_variables_and_the_business_name():
    from api.services.workflow_generator.smb_template import suggested_template_text

    for language in LANGUAGES:
        text = suggested_template_text(SmbBusiness("Glow Salon", language=language))
        assert "Glow Salon" in text
        assert all(f"{{{{{n}}}}}" in text for n in (1, 2, 3))


@pytest.mark.asyncio
async def test_the_message_is_sent_with_name_day_and_time(monkeypatch):
    """Run the real follow-up completion over the generated node, Meta mocked."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from api.services.integrations.whatsapp import completion

    sent = AsyncMock(return_value={"message_id": "wamid.1"})
    monkeypatch.setattr(completion, "send_template", sent)

    node = next(
        n
        for n in _with_whatsapp()["workflow_definition"]["nodes"]
        if n["type"] == "whatsapp_followup"
    )
    run = SimpleNamespace(
        id=7,
        initial_context={
            "provider": "exotel",
            "direction": "inbound",
            "caller_number": "+919876543210",
        },
        gathered_context={
            "customer_name": "Seema",
            "appointment_day": "kal",
            "appointment_time": "shaam chaar baje",
            "call_disposition": "appointment_booked",
        },
        usage_info={"call_duration_seconds": 60},
        annotations={},
        recording_url=None,
        transcript_url=None,
        created_at=None,
        workflow=SimpleNamespace(name="Glow Salon"),
    )
    context = SimpleNamespace(
        workflow_run=run, public_token=None, organization_id=1, workflow_run_id=1
    )
    result = await completion.run_completion([node], context)

    kwargs = sent.call_args.kwargs
    assert kwargs["to"] == "+919876543210"
    assert kwargs["template_name"] == "booking_confirmed"
    assert kwargs["body_parameters"] == ["Seema", "kal", "shaam chaar baje"]
    assert result[f"whatsapp_{node['id']}"]["message_id"] == "wamid.1"

    # A call that did not reach the goal sends nothing.
    sent.reset_mock()
    run.gathered_context["call_disposition"] = "not_interested"
    skipped = await completion.run_completion([node], context)
    sent.assert_not_called()
    assert skipped[f"whatsapp_{node['id']}"]["reason"] == "disposition_not_selected"


# --- industries -------------------------------------------------------------------


def test_route_lists_every_industry():
    """The API's accepted business types must not drift from the industries."""
    import typing

    from api.routes.onboarding import BusinessType

    assert set(typing.get_args(BusinessType)) == set(BUSINESS_TYPES)


@pytest.mark.parametrize("business_type", BUSINESS_TYPES)
def test_every_industry_works_with_calendar_and_whatsapp(business_type):
    from api.services.workflow_generator.smb_template import (
        CalendarBooking,
        WhatsAppConfirmation,
    )

    built = build_smb_workflow(
        SmbBusiness("Acme", business_type),
        calendar=CalendarBooking("tool-1", "Booking Calendar"),
        whatsapp=WhatsAppConfirmation("1", "t", "n"),
    )
    WorkflowGraph(ReactFlowDTO.model_validate(built["workflow_definition"]))


@pytest.mark.parametrize("business_type", BUSINESS_TYPES)
def test_pathway_tool_names_are_unique_per_step(business_type):
    """Two pathways of one step with the same tool name would collide."""
    from api.services.workflow.workflow_graph import transition_tool_name

    definition = build_smb_workflow(SmbBusiness("Acme", business_type))[
        "workflow_definition"
    ]
    per_source: dict[str, list[str]] = {}
    for edge in definition["edges"]:
        per_source.setdefault(edge["source"], []).append(
            transition_tool_name(edge["data"]["label"])
        )
    for names in per_source.values():
        assert len(names) == len(set(names))


def test_extra_details_are_asked_in_order_between_name_and_day():
    definition = build_smb_workflow(SmbBusiness("Acme", "real_estate"))[
        "workflow_definition"
    ]
    path = {
        e["source"]: e["target"]
        for e in definition["edges"]
        if e["data"]["label"] != "Caller is done"
    }
    chain = ["5"]
    while chain[-1] in path and chain[-1] != "2":
        chain.append(path[chain[-1]])
    names = {n["id"]: n["data"]["name"] for n in definition["nodes"]}
    assert [names[i] for i in chain] == [
        "Ask Name",
        "Ask Buy or Rent",
        "Ask Area",
        "Ask Day and Time",
        "Confirm Booking",
    ]


def test_details_are_extracted_with_the_booking():
    nodes = build_smb_workflow(SmbBusiness("Acme", "real_estate"))[
        "workflow_definition"
    ]["nodes"]
    confirm = next(n for n in nodes if n["id"] == "2")["data"]
    assert {"buy_or_rent", "preferred_area", "customer_name"} <= {
        v["name"] for v in confirm["extraction_variables"]
    }


def test_clinic_never_gives_medical_advice_and_handles_emergencies():
    glob = next(
        n
        for n in build_smb_workflow(SmbBusiness("Acme", "clinic"))[
            "workflow_definition"
        ]["nodes"]
        if n["type"] == "globalNode"
    )["data"]["prompt"]
    assert "Never give medical advice" in glob and "112" in glob


def test_real_estate_never_states_prices_or_returns():
    glob = next(
        n
        for n in build_smb_workflow(SmbBusiness("Acme", "real_estate"))[
            "workflow_definition"
        ]["nodes"]
        if n["type"] == "globalNode"
    )["data"]["prompt"]
    assert "rental yield" in glob and "gain value" in glob


def test_an_industry_without_details_keeps_the_original_shape():
    definition = build_smb_workflow(SmbBusiness("Acme", "other"))["workflow_definition"]
    assert {n["id"] for n in definition["nodes"]} == {
        "0",
        "1",
        "5",
        "6",
        "2",
        "4",
        "20",
        "21",
    }


# --- callers who say unclear or unrelated things ----------------------------------


@pytest.mark.parametrize("business_type", BUSINESS_TYPES)
def test_an_off_topic_reply_never_ends_the_call(business_type):
    """On the free managed model, 'arre kuch bhi' made the agent hang up."""
    definition = build_smb_workflow(SmbBusiness("Acme", business_type))[
        "workflow_definition"
    ]
    nodes = {n["id"]: n["data"] for n in definition["nodes"]}
    assert "never a reason to end the call" in nodes["0"]["prompt"]
    assert "Do not call any tool" in nodes["1"]["prompt"]
    assert 'choose "End call"' not in nodes["1"]["prompt"]
    to_end = [
        e for e in definition["edges"] if e["source"] == "1" and e["target"] == "4"
    ]
    assert [e["data"]["label"] for e in to_end] == ["Caller is done"]
    assert "Never because a reply was unclear" in to_end[0]["data"]["condition"]


# --- leaving a message ------------------------------------------------------------


def test_a_caller_who_does_not_want_a_booking_can_leave_a_message():
    definition = _build()["workflow_definition"]
    edges = {(e["source"], e["target"]) for e in definition["edges"]}
    assert {("1", "20"), ("20", "21"), ("21", "4")} <= edges
    # The message path never reaches the booking steps.
    assert not {("20", "5"), ("20", "6"), ("21", "2"), ("21", "6")} & edges


def test_the_message_and_the_name_are_extracted_on_the_message_step():
    nodes = {n["id"]: n["data"] for n in _build()["workflow_definition"]["nodes"]}
    assert nodes["21"]["extraction_enabled"]
    assert {v["name"] for v in nodes["21"]["extraction_variables"]} == {
        "customer_name",
        "message",
    }
    assert "message" in nodes["21"]["extraction_prompt"]
    assert not nodes["20"]["extraction_enabled"]


def test_the_opening_step_offers_both_pathways():
    nodes = {n["id"]: n["data"] for n in _build()["workflow_definition"]["nodes"]}
    assert '"Book appointment"' in nodes["1"]["prompt"]
    assert '"Leave a message"' in nodes["1"]["prompt"]


def test_owner_gets_one_mail_for_a_booking_and_one_for_a_message():
    definition = build_smb_workflow(
        SmbBusiness(business_name="Glow Salon"), owner_email="owner@example.com"
    )["workflow_definition"]
    mails = {
        n["data"]["email_dispositions"]: n["data"]["email_subject"]
        for n in definition["nodes"]
        if n["type"] == "email_followup"
    }
    assert mails == {
        "appointment_booked": "New booking: {{gathered_context.customer_name}}",
        "message_left": "New message: {{gathered_context.customer_name}}",
    }


def test_follow_ups_only_listen_for_outcomes_the_agent_is_configured_with():
    """A follow-up keyed on an outcome the workflow never produces sends nothing."""
    definition = build_smb_workflow(
        SmbBusiness(business_name="Glow Salon"),
        whatsapp=WhatsAppConfirmation("1", "t", "n"),
        owner_email="owner@example.com",
    )["workflow_definition"]
    codes = {d["code"] for d in CALL_DISPOSITIONS}
    wanted = set()
    for n in definition["nodes"]:
        for key in ("email_dispositions", "whatsapp_dispositions"):
            if key in n["data"]:
                wanted |= {c.strip() for c in n["data"][key].split(",")}
    assert wanted and wanted <= codes


# --- opening hours ----------------------------------------------------------------


def _hours_workflow(**hours):
    from api.services.workflow_generator.smb_template import BusinessHours

    return build_smb_workflow(SmbBusiness("Glow Salon", hours=BusinessHours(**hours)))[
        "workflow_definition"
    ]


def test_without_hours_the_prompts_do_not_mention_them():
    nodes = {n["id"]: n["data"] for n in _build()["workflow_definition"]["nodes"]}
    assert "OPENING HOURS" not in nodes["0"]["prompt"]
    assert "OPENING HOURS" not in nodes["6"]["prompt"]


def test_hours_give_the_agent_the_time_now_and_the_schedule():
    nodes = {n["id"]: n["data"] for n in _hours_workflow()["nodes"]}
    prompt = nodes["0"]["prompt"]
    assert "{{current_weekday_Asia/Kolkata}}" in prompt
    assert "{{current_time_Asia/Kolkata}}" in prompt
    assert (
        "Open Monday, Tuesday, Wednesday, Thursday, Friday, Saturday, 10 am to 7 pm"
        in prompt
    )
    assert "Closed on Sunday" in prompt
    assert "OPENING HOURS" in nodes["6"]["prompt"]


def test_the_time_variables_are_filled_in_at_call_time():
    from api.utils.template_renderer import render_template

    prompt = {n["id"]: n["data"] for n in _hours_workflow()["nodes"]}["0"]["prompt"]
    rendered = render_template(prompt, {})
    assert "{{" not in rendered
    assert "IST" in rendered


def test_closed_dates_and_a_timezone_are_in_the_prompt():
    nodes = {
        n["id"]: n["data"]
        for n in _hours_workflow(
            days=(0, 1, 2, 3, 4, 5, 6),
            close_time="21:30",
            closed_dates=("2026-11-08", "2026-10-31"),
            timezone="Asia/Dubai",
        )["nodes"]
    }
    prompt = nodes["0"]["prompt"]
    assert "Open every day, 10 am to 9:30 pm" in prompt
    assert "2026-10-31, 2026-11-08" in prompt
    assert "{{current_time_Asia/Dubai}}" in prompt


@pytest.mark.parametrize(
    "bad",
    [
        {"days": ()},
        {"days": (7,)},
        {"open_time": "9:00"},
        {"open_time": "19:00", "close_time": "10:00"},
        {"closed_dates": ("31-10-2026",)},
        {"timezone": "Nowhere/Land"},
    ],
)
def test_bad_hours_are_rejected(bad):
    from api.services.workflow_generator.smb_template import BusinessHours

    with pytest.raises(ValueError):
        BusinessHours(**bad)


@pytest.mark.parametrize("language", LANGUAGES)
def test_hours_work_in_every_language_and_industry(language):
    from api.services.workflow_generator.smb_template import BusinessHours

    for business_type in BUSINESS_TYPES:
        definition = build_smb_workflow(
            SmbBusiness("Acme", business_type, language=language, hours=BusinessHours())
        )["workflow_definition"]
        WorkflowGraph(ReactFlowDTO.model_validate(definition))


@pytest.mark.parametrize("language", ["hi", "en"])
def test_owner_transfer_goes_on_the_opening_step_only(language):
    business = SmbBusiness("Glow Salon", "salon", language)
    built = build_smb_workflow(business, transfer=OwnerTransfer(tool_uuid="t-1"))
    nodes = built["workflow_definition"]["nodes"]

    with_tool = [n for n in nodes if n["data"].get("tool_uuids") == ["t-1"]]
    assert [n["type"] for n in with_tool] == ["startCall"]
    assert "transfer tool" in with_tool[0]["data"]["prompt"]
    assert transfer_message(language)
    plain = build_smb_workflow(business)["workflow_definition"]["nodes"]
    assert not any("transfer" in n["data"].get("prompt", "") for n in plain)


def _faqs(n=2):
    return tuple(Faq(f"Question {i}?", f"Answer {i}.") for i in range(n))


@pytest.mark.parametrize("language", ["hi", "en"])
def test_faqs_are_in_the_global_prompt_and_the_opening_step(language):
    business = SmbBusiness("Glow Salon", "salon", language, faqs=_faqs())
    nodes = build_smb_workflow(business)["workflow_definition"]["nodes"]
    prompt = next(n for n in nodes if n["type"] == "globalNode")["data"]["prompt"]
    opening = next(n for n in nodes if n["type"] == "startCall")["data"]["prompt"]

    assert "# FAQ" in prompt and "Q: Question 1?\nA: Answer 1." in prompt
    assert "the FAQ or the business details answer" in opening


def test_no_faqs_means_no_faq_text_anywhere():
    nodes = build_smb_workflow(SmbBusiness("Glow Salon"))["workflow_definition"][
        "nodes"
    ]
    text = " ".join(n["data"].get("prompt", "") for n in nodes)
    assert "FAQ" not in text


def test_faq_limits():
    assert Faq("  a   b ? ", " x  y ").question == "a b ?"
    with pytest.raises(ValueError):
        Faq("", "answer")
    with pytest.raises(ValueError):
        Faq("question", "   ")
    with pytest.raises(ValueError):
        Faq("q" * 201, "a")
    with pytest.raises(ValueError):
        Faq("q", "a" * 601)
    with pytest.raises(ValueError):
        SmbBusiness("Glow", faqs=_faqs(31))
    with pytest.raises(ValueError):  # each is fine; together they are too long
        SmbBusiness("Glow", faqs=tuple(Faq("q" * 200, "a" * 600) for _ in range(11)))


def test_every_asking_step_answers_a_caller_question_and_goes_on():
    nodes = {n["id"]: n["data"] for n in _build()["workflow_definition"]["nodes"]}
    asking = [
        n for n in nodes.values() if n.get("name", "").startswith(("Ask ", "Take "))
    ]
    assert asking
    for node in asking:
        assert "asks a question instead of answering" in node["prompt"], node["name"]
        assert "the team will share it" in node["prompt"], node["name"]
    # No FAQ and no hours configured: the rule must not point at sections that are not there.
    assert "FAQ" not in " ".join(n["prompt"] for n in asking)


def test_the_clock_is_the_last_thing_in_the_shared_prompt():
    """The provider's prompt cache stops at the first changed character."""
    from api.services.workflow_generator.smb_template import BusinessHours

    built = build_smb_workflow(
        SmbBusiness("Glow Salon", details="Haircut 300.", hours=BusinessHours())
    )["workflow_definition"]
    prompt = next(n for n in built["nodes"] if n["id"] == "0")["data"]["prompt"]
    clock = prompt.index("{{current_time_")
    assert prompt.index("Haircut 300.") < clock
    assert prompt.index("# HARD RULES") < clock
    assert "# " not in prompt[prompt.index("# OPENING HOURS") + 1 :]  # nothing after it
