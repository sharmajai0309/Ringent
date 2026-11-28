"""Calendar tool: check free slots and book appointments on Cal.com.

One saved calendar tool gives the agent two functions,
``<name>_check_availability`` and ``<name>_book``. Cal.com connects to the
business's Google or Outlook calendar, so bookings land there too.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from loguru import logger

from api.db import db_client
from api.services.compliance.phone import customer_phone_number
from api.services.workflow.tools.custom_tool import custom_tool_function_name
from api.utils.credential_auth import build_auth_header

CAL_API = os.getenv("CALCOM_API_URL", "https://api.cal.com/v2")
SLOTS_API_VERSION = "2024-09-04"
BOOKINGS_API_VERSION = "2024-08-13"
DEFAULT_TIMEZONE = "Asia/Kolkata"
MAX_RANGE_DAYS = 7
MAX_SLOTS_RETURNED = 24


class CalendarError(Exception):
    # Cal.com answered no, so nothing was booked. A 5xx sets this False: it may have been.
    definite_failure = True

    pass


def calendar_function_names(tool_name: str) -> tuple[str, str]:
    base = custom_tool_function_name(tool_name)
    return f"{base}_check_availability", f"{base}_book"


def calendar_function_definitions(tool: Any) -> list[dict[str, Any]]:
    """(name, description, properties, required) for both functions."""
    availability, book = calendar_function_names(tool.name)
    what = (tool.description or "an appointment").strip()
    return [
        {
            "name": availability,
            "description": (
                f"Find free appointment slots ({what}). Call this before offering times. "
                "Returns start times in the business's timezone."
            ),
            "properties": {
                "date": {
                    "type": "string",
                    "description": "First day to search, YYYY-MM-DD. Defaults to today.",
                },
                "days": {
                    "type": "integer",
                    "description": f"How many days to search, 1-{MAX_RANGE_DAYS}. Default 1.",
                },
            },
            "required": [],
        },
        {
            "name": book,
            "description": (
                f"Book {what} at a start time returned by {availability}, once the caller "
                "has confirmed the time and their name."
            ),
            "properties": {
                "start_time": {
                    "type": "string",
                    "description": "Exact slot start time as returned by the availability check.",
                },
                "name": {"type": "string", "description": "The caller's full name."},
                "email": {
                    "type": "string",
                    "description": "The caller's email, if they shared one.",
                },
                "notes": {
                    "type": "string",
                    "description": "Anything the business should know about the visit.",
                },
            },
            "required": ["start_time", "name"],
        },
    ]


def _config(tool: Any) -> dict[str, Any]:
    return ((tool.definition or {}).get("config") or {}) if tool else {}


def _timezone(config: dict) -> ZoneInfo:
    try:
        return ZoneInfo(config.get("timezone") or DEFAULT_TIMEZONE)
    except Exception:
        return ZoneInfo(DEFAULT_TIMEZONE)


async def _auth_headers(config: dict, organization_id: int | None) -> dict[str, str]:
    credential_uuid = config.get("credential_uuid")
    if not credential_uuid or not organization_id:
        raise CalendarError("The calendar tool has no Cal.com API key configured.")
    credential = await db_client.get_credential_by_uuid(
        credential_uuid, organization_id
    )
    if credential is None:
        raise CalendarError("The Cal.com credential for this tool no longer exists.")
    return build_auth_header(credential)


def _parse_day(value: Any, tz: ZoneInfo) -> date:
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return date.fromisoformat(value.strip())
    return datetime.now(tz).date()


async def check_availability(
    tool: Any, arguments: dict, organization_id: int | None
) -> dict[str, Any]:
    config = _config(tool)
    tz = _timezone(config)
    start = max(_parse_day(arguments.get("date"), tz), datetime.now(tz).date())
    try:
        days = int(arguments.get("days") or 1)
    except (TypeError, ValueError):
        days = 1
    days = min(max(days, 1), MAX_RANGE_DAYS)
    end = start + timedelta(days=days - 1)

    headers = await _auth_headers(config, organization_id)
    headers["cal-api-version"] = SLOTS_API_VERSION
    async with httpx.AsyncClient(timeout=_timeout(config)) as client:
        response = await client.get(
            f"{CAL_API}/slots",
            headers=headers,
            params={
                "eventTypeId": config.get("event_type_id"),
                "start": start.isoformat(),
                "end": end.isoformat(),
                "timeZone": str(tz),
            },
        )
    body = _json(response, "Checking availability")
    slots_by_day = body.get("data") or {}
    slots: list[str] = []
    for day in sorted(slots_by_day):
        for slot in slots_by_day[day] or []:
            value = slot.get("start") if isinstance(slot, dict) else slot
            if value:
                slots.append(str(value))
    return {
        "timezone": str(tz),
        "from": start.isoformat(),
        "to": end.isoformat(),
        "available_slots": slots[:MAX_SLOTS_RETURNED],
        "more_available": len(slots) > MAX_SLOTS_RETURNED,
        **(
            {}
            if slots
            else {"message": "No free slots in this range. Offer other days."}
        ),
    }


def _parse_start(value: Any, tz: ZoneInfo) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CalendarError("start_time is required.")
    try:
        start = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise CalendarError(
            "start_time must be one of the slot times returned by the availability check."
        )
    if start.tzinfo is None:
        start = start.replace(tzinfo=tz)
    return start


async def book(
    tool: Any,
    arguments: dict,
    organization_id: int | None,
    call_context: dict | None = None,
) -> dict[str, Any]:
    config = _config(tool)
    tz = _timezone(config)
    start = _parse_start(arguments.get("start_time"), tz)
    name = str(arguments.get("name") or "").strip()
    if not name:
        raise CalendarError("Ask the caller for their name before booking.")

    phone = customer_phone_number(call_context)
    email = str(arguments.get("email") or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        # Cal.com needs an attendee email; fall back to the business's own
        # address so the booking still lands on its calendar.
        email = (config.get("fallback_email") or "").strip()
        if not email:
            raise CalendarError("Ask the caller for their email address to book.")

    attendee: dict[str, Any] = {"name": name, "email": email, "timeZone": str(tz)}
    if phone:
        attendee["phoneNumber"] = phone
    payload: dict[str, Any] = {
        "start": start.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "eventTypeId": int(config.get("event_type_id")),
        "attendee": attendee,
        "metadata": {"source": "Ringent"},
    }
    notes = str(arguments.get("notes") or "").strip()
    if notes:
        payload["bookingFieldsResponses"] = {"notes": notes[:1000]}

    headers = await _auth_headers(config, organization_id)
    headers["cal-api-version"] = BOOKINGS_API_VERSION
    async with httpx.AsyncClient(timeout=_timeout(config)) as client:
        response = await client.post(
            f"{CAL_API}/bookings", headers=headers, json=payload
        )
    body = _json(response, "Booking")
    data = body.get("data") or {}
    booked_start = data.get("start") or payload["start"]
    try:
        local = datetime.fromisoformat(
            str(booked_start).replace("Z", "+00:00")
        ).astimezone(tz)
        when = local.strftime("%A %d %B %Y, %I:%M %p")
    except ValueError:
        when = str(booked_start)
    return {
        "status": "booked",
        "booking_uid": data.get("uid"),
        "start": booked_start,
        "start_local": when,
        "timezone": str(tz),
        "attendee_name": name,
    }


def _timeout(config: dict) -> float:
    try:
        return min(max(float(config.get("timeout_ms") or 10000) / 1000, 2.0), 30.0)
    except (TypeError, ValueError):
        return 10.0


def _json(response: httpx.Response, what: str) -> dict:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 300 or body.get("status") == "error":
        error = body.get("error") or {}
        message = error.get("message") if isinstance(error, dict) else str(error)
        logger.warning(
            f"Cal.com {what} failed ({response.status_code}): {response.text[:300]}"
        )
        error_to_raise = CalendarError(
            f"{what} failed: {message or f'Cal.com returned {response.status_code}'}"
        )
        error_to_raise.definite_failure = response.status_code < 500
        raise error_to_raise
    return body
