"""CRM Sync and WhatsApp Follow-up post-call integrations."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from api.services.integrations.base import IntegrationCompletionContext
from api.services.integrations.crm import completion as crm_completion
from api.services.integrations.crm.clients import CrmError, sync_leadsquared
from api.services.integrations.crm.node import CrmSyncNodeData
from api.services.integrations.registry import get_node_registration
from api.services.integrations.whatsapp import completion as wa_completion
from api.services.integrations.whatsapp.client import clean_parameter
from api.services.integrations.whatsapp.node import WhatsAppFollowupNodeData
from api.services.workflow.call_outcome import build_call_outcome, disposition_matches


def _run(**overrides):
    values = dict(
        id=11,
        workflow=SimpleNamespace(name="Clinic Receptionist"),
        initial_context={
            "provider": "twilio",
            "direction": "outbound",
            "called_number": "9876543210",
        },
        gathered_context={
            "call_disposition": "appointment_booked",
            "customer_name": "Asha Verma",
            "email": "asha@example.com",
            "appointment_time": "Friday 5 PM",
        },
        usage_info={"call_duration_seconds": 93.4},
        annotations={
            "qa_1": {"node_results": {"n1": {"summary": "Booked a check-up."}}}
        },
        recording_url="s3://rec",
        transcript_url="s3://tr",
        created_at=datetime(2026, 10, 7, 10, 0, tzinfo=UTC),
        logs={},
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _context(run, nodes):
    return IntegrationCompletionContext(
        workflow_run_id=run.id,
        workflow_run=run,
        workflow_definition={"nodes": nodes},
        definition_id=1,
        organization_id=42,
        public_token="tok",
    )


@pytest.fixture
def http(monkeypatch):
    """Route every httpx.AsyncClient request to a recording handler."""
    calls: list[httpx.Request] = []
    responses: dict[str, httpx.Response] = {}
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        for fragment, response in responses.items():
            if fragment in str(request.url):
                return response
        return httpx.Response(404, json={"error": "unexpected"})

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    return SimpleNamespace(calls=calls, responses=responses)


# ---------------------------------------------------------------------------
# Call outcome
# ---------------------------------------------------------------------------


def test_call_outcome_collects_customer_and_call():
    outcome = build_call_outcome(_run(), "tok")

    assert outcome.phone_number == "+919876543210"
    assert outcome.customer_name == "Asha Verma"
    assert outcome.customer_email == "asha@example.com"
    assert outcome.disposition == "appointment_booked"
    assert outcome.summary == "Booked a check-up."
    assert outcome.recording_url.endswith("/public/download/workflow/tok/recording")
    assert outcome.variables == {"appointment_time": "Friday 5 PM"}
    assert outcome.connected
    note = outcome.note_text()
    assert "Outcome: appointment_booked" in note and "Duration: 93s" in note


def test_unanswered_call_is_not_connected():
    run = _run(gathered_context={"call_disposition": "no-answer"}, usage_info={})
    assert not build_call_outcome(run, None).connected


def test_disposition_allowlist():
    outcome = build_call_outcome(_run(), None)
    assert disposition_matches(outcome, None)
    assert disposition_matches(outcome, "interested, Appointment_Booked")
    assert not disposition_matches(outcome, "interested")


def test_nodes_are_registered_with_secrets_masked():
    assert get_node_registration("crm_sync").sensitive_fields == (
        "crm_api_key",
        "crm_api_secret",
    )
    assert get_node_registration("whatsapp_followup").sensitive_fields == (
        "whatsapp_access_token",
    )


# ---------------------------------------------------------------------------
# CRM
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data,missing",
    [
        ({"crm_provider": "hubspot"}, "crm_api_key"),
        (
            {"crm_provider": "leadsquared", "crm_api_key": "k", "crm_api_secret": "s"},
            "crm_region",
        ),
        (
            {"crm_provider": "zoho", "crm_api_key": "r", "crm_api_secret": "s"},
            "crm_client_id",
        ),
    ],
)
def test_crm_node_requires_provider_fields(data, missing):
    with pytest.raises(ValidationError, match=missing):
        CrmSyncNodeData.model_validate({"name": "CRM", **data})


def test_disabled_crm_node_needs_nothing():
    CrmSyncNodeData.model_validate({"name": "CRM", "crm_enabled": False})


def _crm_node(**data):
    return {"id": "crm1", "type": "crm_sync", "data": {"name": "CRM", **data}}


@pytest.mark.asyncio
async def test_hubspot_creates_contact_and_note(http):
    http.responses["contacts/search"] = httpx.Response(200, json={"results": []})
    http.responses["objects/contacts"] = httpx.Response(201, json={"id": "c1"})
    http.responses["objects/notes"] = httpx.Response(201, json={"id": "n1"})

    results = await crm_completion.run_completion(
        [_crm_node(crm_provider="hubspot", crm_api_key="pat")], _context(_run(), [])
    )

    assert results["crm_crm1"]["contact_id"] == "c1"
    assert results["crm_crm1"]["contact_created"] is True
    create = json.loads(http.calls[1].content)
    assert create["properties"] == {
        "phone": "+919876543210",
        "firstname": "Asha",
        "lastname": "Verma",
        "email": "asha@example.com",
    }
    note = json.loads(http.calls[2].content)
    assert note["associations"][0]["to"]["id"] == "c1"
    assert http.calls[0].headers["authorization"] == "Bearer pat"


@pytest.mark.asyncio
async def test_hubspot_reuses_existing_contact(http):
    http.responses["contacts/search"] = httpx.Response(
        200, json={"results": [{"id": "c9"}]}
    )
    http.responses["objects/notes"] = httpx.Response(201, json={"id": "n1"})

    results = await crm_completion.run_completion(
        [_crm_node(crm_provider="hubspot", crm_api_key="pat")], _context(_run(), [])
    )

    assert results["crm_crm1"]["contact_id"] == "c9"
    assert results["crm_crm1"]["contact_created"] is False
    assert len(http.calls) == 2


@pytest.mark.asyncio
async def test_leadsquared_upserts_lead_and_note(http):
    http.responses["Lead.CreateOrUpdate"] = httpx.Response(
        200, json={"Status": "Success", "Message": {"Id": "lead-1"}}
    )
    http.responses["CreateNote"] = httpx.Response(200, json={"Status": "Success"})

    results = await crm_completion.run_completion(
        [
            _crm_node(
                crm_provider="leadsquared",
                crm_api_key="ak",
                crm_api_secret="sk",
                crm_region="https://api-in21.leadsquared.com/",
            )
        ],
        _context(_run(), []),
    )

    assert results["crm_crm1"]["lead_id"] == "lead-1"
    upsert = http.calls[0]
    assert upsert.url.host == "api-in21.leadsquared.com"
    assert upsert.url.params["accessKey"] == "ak"
    assert {"Attribute": "SearchBy", "Value": "Phone"} in json.loads(upsert.content)


@pytest.mark.asyncio
async def test_leadsquared_without_lead_id_is_an_error(http):
    http.responses["Lead.CreateOrUpdate"] = httpx.Response(
        200, json={"Status": "Error"}
    )
    with pytest.raises(CrmError):
        await sync_leadsquared(
            build_call_outcome(_run(), None),
            access_key="a",
            secret_key="s",
            host="h.com",
        )


@pytest.mark.asyncio
async def test_zoho_refreshes_token_then_upserts(http):
    http.responses["accounts.zoho.in"] = httpx.Response(
        200, json={"access_token": "at"}
    )
    http.responses["Leads/upsert"] = httpx.Response(
        200,
        json={
            "data": [{"status": "success", "action": "insert", "details": {"id": "z1"}}]
        },
    )
    http.responses["Leads/z1/Notes"] = httpx.Response(201, json={"data": []})

    results = await crm_completion.run_completion(
        [
            _crm_node(
                crm_provider="zoho",
                crm_api_key="refresh",
                crm_api_secret="secret",
                crm_client_id="cid",
            )
        ],
        _context(_run(), []),
    )

    assert results["crm_crm1"]["lead_id"] == "z1"
    assert http.calls[1].headers["authorization"] == "Zoho-oauthtoken at"
    record = json.loads(http.calls[1].content)["data"][0]
    assert record["Last_Name"] == "Verma" and record["Phone"] == "+919876543210"


@pytest.mark.asyncio
async def test_crm_skips_unanswered_and_unselected_calls(http):
    unanswered = _run(gathered_context={"call_disposition": "busy"}, usage_info={})
    results = await crm_completion.run_completion(
        [_crm_node(crm_provider="hubspot", crm_api_key="pat")], _context(unanswered, [])
    )
    assert results["crm_crm1"] == {"skipped": True, "reason": "not_connected"}

    results = await crm_completion.run_completion(
        [
            _crm_node(
                crm_provider="hubspot", crm_api_key="pat", crm_dispositions="interested"
            )
        ],
        _context(_run(), []),
    )
    assert results["crm_crm1"]["reason"] == "disposition_not_selected"
    assert http.calls == []


@pytest.mark.asyncio
async def test_crm_error_is_recorded_not_raised(http):
    http.responses["contacts/search"] = httpx.Response(
        401, json={"message": "bad token"}
    )
    results = await crm_completion.run_completion(
        [_crm_node(crm_provider="hubspot", crm_api_key="pat")], _context(_run(), [])
    )
    assert "401" in results["crm_crm1"]["error"]


# ---------------------------------------------------------------------------
# WhatsApp
# ---------------------------------------------------------------------------


def _wa_node(**data):
    return {
        "id": "wa1",
        "type": "whatsapp_followup",
        "data": {
            "name": "WA",
            "whatsapp_phone_number_id": "1234",
            "whatsapp_access_token": "EAAG",
            "whatsapp_template_name": "booking_confirmation",
            "whatsapp_language": "hi",
            "whatsapp_body_parameters": "{{customer_name}}\n\n{{gathered_context.appointment_time}}",
            **data,
        },
    }


def test_whatsapp_node_requires_template_fields():
    with pytest.raises(ValidationError, match="whatsapp_template_name"):
        WhatsAppFollowupNodeData.model_validate(
            {
                "name": "WA",
                "whatsapp_phone_number_id": "1",
                "whatsapp_access_token": "t",
            }
        )


@pytest.mark.asyncio
async def test_whatsapp_sends_rendered_template(http):
    http.responses["/1234/messages"] = httpx.Response(
        200, json={"messages": [{"id": "wamid.1"}]}
    )

    results = await wa_completion.run_completion([_wa_node()], _context(_run(), []))

    assert results["whatsapp_wa1"]["message_id"] == "wamid.1"
    request = http.calls[0]
    assert request.headers["authorization"] == "Bearer EAAG"
    body = json.loads(request.content)
    assert body["to"] == "919876543210"
    assert body["template"]["name"] == "booking_confirmation"
    assert body["template"]["language"] == {"code": "hi"}
    params = body["template"]["components"][0]["parameters"]
    assert [p["text"] for p in params] == ["Asha Verma", "Friday 5 PM"]


@pytest.mark.asyncio
async def test_whatsapp_without_variables_sends_no_components(http):
    http.responses["/1234/messages"] = httpx.Response(
        200, json={"messages": [{"id": "m"}]}
    )
    await wa_completion.run_completion(
        [_wa_node(whatsapp_body_parameters="")], _context(_run(), [])
    )
    assert "components" not in json.loads(http.calls[0].content)["template"]


@pytest.mark.asyncio
async def test_whatsapp_api_error_is_recorded(http):
    http.responses["/1234/messages"] = httpx.Response(
        400, json={"error": {"message": "Template name does not exist"}}
    )
    results = await wa_completion.run_completion([_wa_node()], _context(_run(), []))
    assert "Template name does not exist" in results["whatsapp_wa1"]["error"]


@pytest.mark.asyncio
async def test_whatsapp_skips_calls_without_a_number(http):
    run = _run(initial_context={"provider": "twilio", "direction": "outbound"})
    results = await wa_completion.run_completion([_wa_node()], _context(run, []))
    assert results["whatsapp_wa1"] == {"skipped": True, "reason": "no_phone_number"}
    assert http.calls == []


@pytest.mark.asyncio
async def test_whatsapp_never_messages_widget_visitors(http):
    run = _run(
        initial_context={
            "provider": "smallwebrtc",
            "direction": "inbound",
            "caller_number": "9876543210",
        }
    )
    results = await wa_completion.run_completion([_wa_node()], _context(run, []))
    assert results["whatsapp_wa1"] == {"skipped": True, "reason": "no_phone_number"}
    assert http.calls == []


def test_template_parameters_are_cleaned():
    assert clean_parameter("line one\nline\ttwo") == "line one line two"
    assert clean_parameter("a      b") == "a   b"
    assert clean_parameter("") == "-"
    assert len(clean_parameter("x" * 5000)) == 1000
