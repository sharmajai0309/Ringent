"""Calendar (Cal.com) tool: schemas, availability and booking."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from api.enums import ToolCategory
from api.schemas.tool import CreateToolRequest
from api.services.workflow.tool_name_validation import _DYNAMIC_SCHEMA_CATEGORIES
from api.services.workflow.tools import calendar as cal


def _tool(**config):
    return SimpleNamespace(
        name="Dental Appointment",
        description="a 30 minute dental check-up",
        definition={
            "type": "calendar",
            "config": {
                "provider": "cal_com",
                "credential_uuid": "cred-1",
                "event_type_id": 555,
                "timezone": "Asia/Kolkata",
                **config,
            },
        },
    )


@pytest.fixture
def http(monkeypatch):
    calls: list[httpx.Request] = []
    state = SimpleNamespace(
        response=httpx.Response(200, json={"status": "success", "data": {}})
    )
    real = httpx.AsyncClient

    def handler(request):
        calls.append(request)
        return state.response

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}),
    )
    monkeypatch.setattr(
        cal.db_client,
        "get_credential_by_uuid",
        AsyncMock(return_value=SimpleNamespace(name="cal")),
    )
    monkeypatch.setattr(
        cal,
        "build_auth_header",
        lambda credential: {"Authorization": "Bearer cal_live_x"},
    )
    state.calls = calls
    return state


def test_tool_gives_two_named_functions():
    definitions = cal.calendar_function_definitions(_tool())
    names = [d["name"] for d in definitions]
    assert names == [
        "dental_appointment_check_availability",
        "dental_appointment_book",
    ]
    assert definitions[1]["required"] == ["start_time", "name"]
    assert "dental check-up" in definitions[0]["description"]


def test_calendar_is_a_known_category_with_dynamic_names():
    assert ToolCategory.CALENDAR.value == "calendar"
    assert ToolCategory.CALENDAR.value in _DYNAMIC_SCHEMA_CATEGORIES


def test_create_request_validates_calendar_config():
    request = CreateToolRequest.model_validate(
        {
            "name": "Appointment",
            "category": "calendar",
            "definition": {
                "type": "calendar",
                "config": {"credential_uuid": "c", "event_type_id": 1},
            },
        }
    )
    assert request.definition.config.timezone == "Asia/Kolkata"

    for bad in (
        {"credential_uuid": "c", "event_type_id": 0},
        {"credential_uuid": "c", "event_type_id": 1, "timezone": "Nowhere/Land"},
        {"event_type_id": 1},
    ):
        with pytest.raises(ValidationError):
            CreateToolRequest.model_validate(
                {"name": "A", "definition": {"type": "calendar", "config": bad}}
            )


@pytest.mark.asyncio
async def test_availability_lists_slots(http):
    http.response = httpx.Response(
        200,
        json={
            "status": "success",
            "data": {
                "2099-01-02": [{"start": "2099-01-02T10:00:00.000+05:30"}],
                "2099-01-01": [
                    {"start": "2099-01-01T09:00:00.000+05:30"},
                    {"start": "2099-01-01T09:30:00.000+05:30"},
                ],
            },
        },
    )

    result = await cal.check_availability(
        _tool(), {"date": "2099-01-01", "days": 2}, 42
    )

    assert result["available_slots"] == [
        "2099-01-01T09:00:00.000+05:30",
        "2099-01-01T09:30:00.000+05:30",
        "2099-01-02T10:00:00.000+05:30",
    ]
    request = http.calls[0]
    assert request.url.params["eventTypeId"] == "555"
    assert request.url.params["start"] == "2099-01-01"
    assert request.url.params["end"] == "2099-01-02"
    assert request.url.params["timeZone"] == "Asia/Kolkata"
    assert request.headers["cal-api-version"] == cal.SLOTS_API_VERSION
    assert request.headers["authorization"] == "Bearer cal_live_x"


@pytest.mark.asyncio
async def test_availability_never_searches_the_past_and_caps_range(http):
    await cal.check_availability(_tool(), {"date": "2000-01-01", "days": 99}, 42)
    params = http.calls[0].url.params
    assert params["start"] >= "2026-01-01"
    from datetime import date

    span = date.fromisoformat(params["end"]) - date.fromisoformat(params["start"])
    assert span.days == cal.MAX_RANGE_DAYS - 1


@pytest.mark.asyncio
async def test_empty_availability_tells_agent_to_offer_other_days(http):
    result = await cal.check_availability(_tool(), {}, 42)
    assert result["available_slots"] == []
    assert "Offer other days" in result["message"]


@pytest.mark.asyncio
async def test_booking_sends_attendee_with_caller_phone(http):
    http.response = httpx.Response(
        201,
        json={
            "status": "success",
            "data": {"uid": "bk_1", "start": "2099-01-01T03:30:00.000Z"},
        },
    )

    result = await cal.book(
        _tool(),
        {
            "start_time": "2099-01-01T09:00:00.000+05:30",
            "name": "Asha Verma",
            "email": "asha@example.com",
            "notes": "first visit",
        },
        42,
        call_context={
            "direction": "inbound",
            "caller_number": "9876543210",
            "provider": "exotel",
        },
    )

    body = json.loads(http.calls[0].content)
    assert body["start"] == "2099-01-01T03:30:00Z"
    assert body["eventTypeId"] == 555
    assert body["attendee"] == {
        "name": "Asha Verma",
        "email": "asha@example.com",
        "timeZone": "Asia/Kolkata",
        "phoneNumber": "+919876543210",
    }
    assert body["bookingFieldsResponses"] == {"notes": "first visit"}
    assert http.calls[0].headers["cal-api-version"] == cal.BOOKINGS_API_VERSION
    assert result["status"] == "booked"
    assert result["booking_uid"] == "bk_1"
    assert "09:00 AM" in result["start_local"]


@pytest.mark.asyncio
async def test_booking_uses_fallback_email_or_asks(http):
    http.response = httpx.Response(
        201, json={"status": "success", "data": {"uid": "b"}}
    )
    await cal.book(
        _tool(fallback_email="bookings@clinic.in"),
        {"start_time": "2099-01-01T09:00:00+05:30", "name": "Asha"},
        42,
    )
    assert (
        json.loads(http.calls[0].content)["attendee"]["email"] == "bookings@clinic.in"
    )

    with pytest.raises(cal.CalendarError, match="email"):
        await cal.book(
            _tool(), {"start_time": "2099-01-01T09:00:00+05:30", "name": "Asha"}, 42
        )


@pytest.mark.asyncio
async def test_booking_validates_arguments(http):
    with pytest.raises(cal.CalendarError, match="name"):
        await cal.book(
            _tool(fallback_email="b@c.in"), {"start_time": "2099-01-01T09:00:00"}, 42
        )
    with pytest.raises(cal.CalendarError, match="slot"):
        await cal.book(
            _tool(fallback_email="b@c.in"),
            {"start_time": "kal 5 baje", "name": "A"},
            42,
        )
    assert http.calls == []


@pytest.mark.asyncio
async def test_naive_start_time_is_read_in_tool_timezone(http):
    http.response = httpx.Response(201, json={"status": "success", "data": {}})
    await cal.book(
        _tool(fallback_email="b@c.in"),
        {"start_time": "2099-01-01T09:00:00", "name": "A"},
        42,
    )
    assert json.loads(http.calls[0].content)["start"] == "2099-01-01T03:30:00Z"


@pytest.mark.asyncio
async def test_calcom_error_message_reaches_the_agent(http):
    http.response = httpx.Response(
        400,
        json={
            "status": "error",
            "error": {
                "message": "User either already has booking at this time or is not available"
            },
        },
    )
    with pytest.raises(cal.CalendarError, match="not available"):
        await cal.book(
            _tool(fallback_email="b@c.in"),
            {"start_time": "2099-01-01T09:00:00+05:30", "name": "A"},
            42,
        )


@pytest.mark.asyncio
async def test_missing_credential_is_reported(monkeypatch):
    monkeypatch.setattr(
        cal.db_client, "get_credential_by_uuid", AsyncMock(return_value=None)
    )
    with pytest.raises(cal.CalendarError, match="no longer exists"):
        await cal.check_availability(_tool(), {}, 42)
    with pytest.raises(cal.CalendarError, match="no Cal.com API key"):
        await cal.check_availability(_tool(credential_uuid=None), {}, 42)
