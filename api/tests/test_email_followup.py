"""Email follow-up: the booking mail to the business owner."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.services.integrations.email_followup import completion
from api.services.integrations.email_followup.node import EmailFollowupNodeData
from api.services.workflow.dto import ReactFlowDTO
from api.services.workflow.workflow_graph import WorkflowGraph
from api.services.workflow_generator.smb_template import SmbBusiness, build_smb_workflow


def _node(**data):
    return {
        "id": "8",
        "type": "email_followup",
        "data": {
            "name": "Email the owner",
            "email_enabled": True,
            "email_recipient": "owner@example.com",
            "email_subject": "New booking: {{gathered_context.customer_name}}",
            "email_dispositions": "qualified",
            **data,
        },
    }


def _context(disposition="qualified", **gathered):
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
            "service": "haircut",
            "call_disposition": disposition,
            **gathered,
        },
        usage_info={"call_duration_seconds": 60},
        annotations={},
        recording_url=None,
        transcript_url=None,
        created_at=None,
        workflow=SimpleNamespace(name="Glow Salon"),
    )
    return SimpleNamespace(
        workflow_run=run, public_token=None, organization_id=1, workflow_run_id=1
    )


@pytest.fixture
def sent(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr(completion, "send_email", mock)
    monkeypatch.setattr(completion, "email_configured", lambda: True)
    return mock


@pytest.mark.asyncio
async def test_a_booked_call_is_emailed_with_the_details(sent):
    result = await completion.run_completion([_node()], _context())

    email = sent.call_args.args[0]
    assert email.to == "owner@example.com"
    assert email.subject == "New booking: Seema"
    for fact in ("Seema", "+919876543210", "kal", "shaam chaar baje", "haircut"):
        assert fact in email.text
    assert "Seema" in email.html
    assert result["email_8"]["delivery"] == "sent"


@pytest.mark.asyncio
async def test_other_outcomes_send_nothing(sent):
    result = await completion.run_completion(
        [_node()], _context(disposition="not_interested")
    )
    sent.assert_not_called()
    assert result["email_8"]["reason"] == "disposition_not_selected"


@pytest.mark.asyncio
async def test_a_log_only_provider_is_reported_as_not_delivered(sent, monkeypatch):
    monkeypatch.setattr(completion, "email_configured", lambda: False)
    result = await completion.run_completion([_node()], _context())
    assert result["email_8"]["delivery"] == "logged_only"


@pytest.mark.asyncio
async def test_a_send_failure_is_reported_not_raised(sent):
    sent.side_effect = RuntimeError("smtp down")
    result = await completion.run_completion([_node()], _context())
    assert "smtp down" in result["email_8"]["error"]


@pytest.mark.asyncio
async def test_values_are_escaped_in_the_html_body(sent):
    await completion.run_completion([_node()], _context(customer_name="<b>x</b>"))
    html = sent.call_args.args[0].html
    assert "<b>x</b>" not in html and "&lt;b&gt;" in html


def test_an_enabled_node_needs_a_valid_recipient():
    with pytest.raises(ValueError):
        EmailFollowupNodeData.model_validate(_node(email_recipient="")["data"])
    with pytest.raises(ValueError):
        EmailFollowupNodeData.model_validate(_node(email_recipient="nope")["data"])
    EmailFollowupNodeData.model_validate(
        _node(email_enabled=False, email_recipient="")["data"]
    )


def test_the_template_adds_a_valid_standalone_email_node():
    built = build_smb_workflow(
        SmbBusiness("Glow Salon", "salon", "hi"), owner_email=" owner@example.com "
    )
    definition = built["workflow_definition"]
    WorkflowGraph(ReactFlowDTO.model_validate(definition))
    node = next(n for n in definition["nodes"] if n["type"] == "email_followup")
    EmailFollowupNodeData.model_validate(node["data"])
    assert node["data"]["email_recipient"] == "owner@example.com"
    assert not [
        e for e in definition["edges"] if node["id"] in (e["source"], e["target"])
    ]


def test_no_email_node_without_an_address():
    definition = build_smb_workflow(SmbBusiness("Glow Salon"))["workflow_definition"]
    assert all(n["type"] != "email_followup" for n in definition["nodes"])
