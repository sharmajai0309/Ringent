"""A Quick setup agent that uses Ringent's CRM, and the call note written after a call."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from api.services.crm import call_activity
from api.services.workflow_generator.smb_template import (
    CalendarBooking,
    CrmTools,
    SmbBusiness,
    build_smb_workflow,
)

CRM = CrmTools(tool_uuid="crm-1", tool_name="Business CRM")


def _flow(**kw):
    built = build_smb_workflow(SmbBusiness("Fit Club", "gym"), **kw)[
        "workflow_definition"
    ]
    nodes = {n["id"]: n["data"] for n in built["nodes"]}
    edges = {(e["source"], e["target"]): e["data"]["label"] for e in built["edges"]}
    return nodes, edges


def test_without_crm_nothing_changes():
    nodes, edges = _flow()
    assert not any("crm-1" in (d.get("tool_uuids") or []) for d in nodes.values())
    assert nodes["6"]["name"] == "Ask Day and Time"
    assert edges[("6", "2")] == "Day and time received"


def test_crm_books_from_staff_shifts_when_no_calendar():
    nodes, edges = _flow(crm=CRM)
    for node_id in ("5", "20", "21", "6", "2"):
        assert nodes[node_id]["tool_uuids"] == ["crm-1"], node_id
    assert "business_crm_find_customer" in nodes["5"]["prompt"]
    assert "business_crm_create_lead" in nodes["5"]["prompt"]
    assert "business_crm_check_availability" in nodes["6"]["prompt"]
    assert "business_crm_book_appointment" in nodes["2"]["prompt"]
    assert "business_crm_create_follow_up" in nodes["21"]["prompt"]
    # A real booking system is connected, so the agent may say a booking is made, but
    # only once the function said so.
    assert edges[("6", "2")] == "Time chosen"
    assert ("2", "6") in edges
    assert "Nothing is booked on this call" not in nodes["0"]["prompt"]
    assert 'status "booked"' in nodes["2"]["prompt"]


def test_with_a_calendar_the_crm_only_keeps_the_record():
    calendar = CalendarBooking(tool_uuid="cal-1", tool_name="Booking Calendar")
    nodes, _ = _flow(crm=CRM, calendar=calendar)
    assert nodes["6"]["tool_uuids"] == ["cal-1"] and nodes["2"]["tool_uuids"] == [
        "cal-1"
    ]
    assert nodes["5"]["tool_uuids"] == ["crm-1"]


async def test_the_call_goes_on_the_history_of_the_customers_it_concerned():
    run = SimpleNamespace(
        initial_context={
            "provider": "plivo",
            "direction": "inbound",
            "caller_number": "+919876500090",
        },
        gathered_context={"call_disposition": "appointment_booked"},
        usage_info={"call_duration_seconds": 75},
        recording_url=None,
        transcript_url=None,
        annotations={},
        id=11,
        created_at=None,
        workflow=SimpleNamespace(name="Fit Club agent"),
    )
    added = AsyncMock(return_value=SimpleNamespace(id=5, contact_id=3))
    with (
        patch.object(
            call_activity.db_client,
            "get_workflow_run_by_id",
            AsyncMock(return_value=run),
        ),
        patch.object(
            call_activity.db_client,
            "get_organization_id_by_workflow_run_id",
            AsyncMock(return_value=7),
        ),
        patch.object(
            call_activity.db_client,
            "crm_contact_ids_for_run",
            AsyncMock(return_value=[3]),
        ),
        patch.object(
            call_activity.db_client,
            "crm_call_logged",
            AsyncMock(side_effect=[False, True]),
        ),
        patch.object(call_activity.db_client, "add_crm_activity", added),
        patch.object(call_activity.sync, "note_added", AsyncMock()),
    ):
        assert await call_activity.record_call(11) == 1
        # The completion job can run twice; the second time writes nothing.
        assert await call_activity.record_call(11) == 0
    kwargs = added.await_args.kwargs
    assert (
        kwargs["kind"] == "call"
        and kwargs["actor_kind"] == "system"
        and kwargs["workflow_run_id"] == 11
    )
    assert kwargs["contact_id"] == 3 and "75 s" in kwargs["summary"]


async def test_a_call_from_an_unknown_number_creates_nobody():
    run = SimpleNamespace(
        initial_context={
            "provider": "plivo",
            "direction": "inbound",
            "caller_number": "+919876500091",
        }
    )
    added = AsyncMock()
    with (
        patch.object(
            call_activity.db_client,
            "get_workflow_run_by_id",
            AsyncMock(return_value=run),
        ),
        patch.object(
            call_activity.db_client,
            "get_organization_id_by_workflow_run_id",
            AsyncMock(return_value=7),
        ),
        patch.object(
            call_activity.db_client,
            "crm_contact_ids_for_run",
            AsyncMock(return_value=[]),
        ),
        patch.object(
            call_activity.db_client,
            "find_crm_contact_by_phone",
            AsyncMock(return_value=None),
        ),
        patch.object(call_activity.db_client, "add_crm_activity", added),
    ):
        assert await call_activity.record_call(12) == 0
    added.assert_not_awaited()
