"""CRM tool: the agent's typed access to Ringent's own CRM during a call.

One saved CRM tool gives the agent one function per operation the owner turned on, named
``<tool>_<operation>``. The organization and the run come from the call, never from the
model; arguments are declared and checked here; results list only the fields named below
(no phone, email, payment or notes). Caller ID finds a record but is not proof of who is
speaking: membership details need the caller to give the name on the record first.

Writes are idempotent per call (keys from the run id and the request), so a repeated or
retried function call returns the first result instead of writing twice. The agent is told
a booking or lead exists only from what the database returned.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from api.services import clock
from api.db import db_client
from api.db.business_context import use_business
from api.db.crm_client import ALL_RECORDS
from api.db.crm_models import CrmContactModel, CrmPipelineStageModel, GymPlanModel
from api.services.compliance.phone import customer_phone_number
from api.services.crm import availability, operations, sync, templates, verification
from api.services.crm import hours as business_hours
from api.services.crm.operations import Actor, CrmError
from api.services.workflow.tools.custom_tool import custom_tool_function_name

READ_OPERATIONS = {
    "find_customer",
    "check_availability",
    "membership_status",
    "business_info",
    "freeze_status",
    "my_appointments",
    "verify_code",
}
# Operations slow enough that the caller hears a short line first (tool config wait_message).
SLOW_OPERATIONS = {"book_appointment", "reschedule_appointment"}


@dataclass(frozen=True)
class CallContext:
    organization_id: int
    workflow_run_id: int | None
    caller_phone: str | None  # trusted only on phone calls (customer_phone_number)

    @property
    def actor(self) -> Actor:
        return Actor("agent", workflow_run_id=self.workflow_run_id)


def call_context(
    organization_id: int, workflow_run_id: Any, initial_context: dict | None
) -> CallContext:
    return CallContext(
        organization_id=organization_id,
        workflow_run_id=workflow_run_id if isinstance(workflow_run_id, int) else None,
        caller_phone=customer_phone_number(initial_context),
    )


def crm_function_name(tool_name: str, operation: str) -> str:
    return f"{custom_tool_function_name(tool_name)}_{operation}"


def _key(context: CallContext, *parts: Any) -> str:
    raw = json.dumps([context.workflow_run_id, *parts], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:48]


_PHONE = {
    "type": "string",
    "description": "Caller's phone number if they gave one; leave empty to use the number they are calling from.",
}
_CONTACT_ID = {
    "type": "integer",
    "description": "contact_id returned by find_customer or create_lead.",
}


def crm_function_definitions(tool: Any) -> list[dict[str, Any]]:
    config = (tool.definition or {}).get("config") or {}
    kind = config.get("appointment_kind", "trial").replace("_", " ")
    defs = {
        "find_customer": (
            "Look up the caller in the business's records. Call this early. Returns whether "
            "they are known and their status, never personal details.",
            {"phone": _PHONE},
            [],
        ),
        "create_lead": (
            "Save a new enquiry once you have the caller's name and what they want. Only "
            "after find_customer said they are not known.",
            {
                "name": {"type": "string", "description": "Caller's full name."},
                "interest": {
                    "type": "string",
                    "description": "What they want, in a few words.",
                },
                "phone": _PHONE,
            },
            ["name"],
        ),
        "update_lead_status": (
            "Move the caller's enquiry to a pipeline stage that matches what happened.",
            {
                "contact_id": _CONTACT_ID,
                "stage": {
                    "type": "string",
                    "description": "Stage name, from find_customer's stages list.",
                },
            },
            ["contact_id", "stage"],
        ),
        "log_activity": (
            "Record a short summary of this call on the customer's history.",
            {
                "contact_id": _CONTACT_ID,
                "summary": {"type": "string", "description": "One or two sentences."},
            },
            ["contact_id", "summary"],
        ),
        "create_follow_up": (
            "Ask the team to follow up with the caller (a call back, a price quote).",
            {
                "contact_id": _CONTACT_ID,
                "what": {"type": "string", "description": "What the team should do."},
            },
            ["contact_id", "what"],
        ),
        "check_availability": (
            f"Find free times for a {kind}. Call before offering times; offer only times it returns.",
            {
                "date": {
                    "type": "string",
                    "description": "First day: YYYY-MM-DD, 'today' or 'tomorrow'. Defaults to today.",
                },
                "days": {
                    "type": "integer",
                    "description": "How many days to search, 1-7. Default 1.",
                },
            },
            [],
        ),
        "book_appointment": (
            f"Book a {kind} at a slot from check_availability after the caller agreed to it. "
            "Say it is booked only if this returns status booked.",
            {
                "contact_id": _CONTACT_ID,
                "starts_at": {
                    "type": "string",
                    "description": "Exact starts_at of the chosen slot.",
                },
                "staff_id": {
                    "type": "integer",
                    "description": "staff_id of the chosen slot.",
                },
            },
            ["contact_id", "starts_at", "staff_id"],
        ),
        "membership_status": (
            "Tell a member when their membership ends. Works only after verify_code succeeded for "
            "this caller in this call.",
            {
                "contact_id": _CONTACT_ID,
            },
            ["contact_id"],
        ),
        "send_verification_code": (
            "Before sharing or changing anything private (membership, freeze days, appointments), send a "
            "one-time code to the member's registered mobile. Then ask the caller to read it out.",
            {"contact_id": _CONTACT_ID},
            ["contact_id"],
        ),
        "verify_code": (
            "Check the code the caller read out. Only status verified means it is them; anything else "
            "means share nothing private.",
            {
                "contact_id": _CONTACT_ID,
                "code": {
                    "type": "string",
                    "description": "The digits the caller said.",
                },
            },
            ["contact_id", "code"],
        ),
        "business_info": (
            "Opening hours for a day and the membership plans with their prices, exactly as the business "
            "has set them. Use it for questions about timings and prices; never quote from memory.",
            {
                "date": {
                    "type": "string",
                    "description": "Day to give hours for: YYYY-MM-DD, 'today' or 'tomorrow'. Defaults to today.",
                },
            },
            [],
        ),
        "freeze_status": (
            "How many membership freeze (leave) days a member has used and has left. Works only after "
            "verify_code succeeded for this caller in this call.",
            {
                "contact_id": _CONTACT_ID,
            },
            ["contact_id"],
        ),
        "my_appointments": (
            "The caller's own upcoming appointments. Works only after verify_code succeeded.",
            {
                "contact_id": _CONTACT_ID,
            },
            ["contact_id"],
        ),
        "reschedule_appointment": (
            "Move one of the caller's appointments to a slot from check_availability. Say it moved only if "
            "this returns status rescheduled.",
            {
                "contact_id": _CONTACT_ID,
                "appointment_id": {
                    "type": "integer",
                    "description": "appointment_id from my_appointments.",
                },
                "starts_at": {
                    "type": "string",
                    "description": "Exact starts_at of the new slot.",
                },
                "staff_id": {
                    "type": "integer",
                    "description": "staff_id of the new slot (the same trainer or another).",
                },
            },
            ["contact_id", "appointment_id", "starts_at"],
        ),
        "cancel_appointment": (
            "Cancel one of the caller's appointments after they confirm. Say it is cancelled only if this "
            "returns status cancelled.",
            {
                "contact_id": _CONTACT_ID,
                "appointment_id": {
                    "type": "integer",
                    "description": "appointment_id from my_appointments.",
                },
            },
            ["contact_id", "appointment_id"],
        ),
        "log_complaint": (
            "Record a complaint so a person follows up. This does not resolve anything: tell the caller the "
            "team will call back, never that it is fixed.",
            {
                "contact_id": _CONTACT_ID,
                "category": {
                    "type": "string",
                    "enum": ["service", "billing", "trainer", "facility", "other"],
                },
                "description": {
                    "type": "string",
                    "description": "What went wrong, in the caller's words.",
                },
            },
            ["contact_id", "category", "description"],
        ),
    }
    return [
        {
            "name": crm_function_name(tool.name, op),
            "operation": op,
            "description": defs[op][0],
            "properties": defs[op][1],
            "required": defs[op][2],
        }
        for op in config.get("operations") or []
        if op in defs
    ]


async def _stages(organization_id: int) -> list[CrmPipelineStageModel]:
    return await db_client.crm_list(
        CrmPipelineStageModel,
        organization_id,
        order_by=(CrmPipelineStageModel.position, CrmPipelineStageModel.id),
    )


async def _contact(context: CallContext, contact_id: Any) -> CrmContactModel:
    try:
        contact_id = int(contact_id)
    except (TypeError, ValueError):
        raise CrmError("contact_id must be the number find_customer returned.")
    contact = await db_client.get_crm_contact(
        context.organization_id, contact_id, ALL_RECORDS
    )
    if contact is None:
        raise CrmError("No such customer. Use find_customer first.")
    return contact


def _phone_from(context: CallContext, arguments: dict) -> str | None:
    given = str(arguments.get("phone") or "").strip()
    if given:
        return operations.normalize_phone(given)
    return context.caller_phone


async def _find_customer(tool, context: CallContext, arguments: dict) -> dict:
    phone = _phone_from(context, arguments)
    stages = [s.name for s in await _stages(context.organization_id)]
    if not phone:
        return {
            "status": "need_phone",
            "message": "Ask the caller for their phone number.",
            "stages": stages,
        }
    contact = await db_client.find_crm_contact_by_phone(context.organization_id, phone)
    if contact is None:
        external = await sync.external_lookup(context.organization_id, phone)
        if external:
            return {
                "status": "found_in_external_crm",
                "name": external.get("name"),
                "stages": stages,
            }
        return {"status": "not_found", "stages": stages}
    stage = next(
        (s for s in await _stages(context.organization_id) if s.id == contact.stage_id),
        None,
    )
    return {
        "status": "found",
        "contact_id": contact.id,
        "name": contact.name,
        "is": contact.lifecycle,
        "stage": stage.name if stage else None,
        "interest": contact.interest,
        "stages": stages,
    }


async def _create_lead(tool, context: CallContext, arguments: dict) -> dict:
    phone = _phone_from(context, arguments)
    name = str(arguments.get("name") or "").strip()[:200]
    if not name:
        raise CrmError("Ask the caller's name first.")
    existing = (
        await db_client.find_crm_contact_by_phone(context.organization_id, phone)
        if phone
        else None
    )
    if existing is not None:
        return {
            "status": "already_exists",
            "contact_id": existing.id,
            "name": existing.name,
        }
    stages = await _stages(context.organization_id)
    sources = {
        s.lower(): i
        for i, s in (await db_client.crm_lookup_names(context.organization_id))[
            "sources"
        ].items()
    }
    try:
        contact = await operations.create_contact(
            context.organization_id,
            context.actor,
            name=name,
            phone=phone,
            interest=str(arguments.get("interest") or "").strip()[:300] or None,
            stage_id=stages[0].id if stages else None,
            source_id=sources.get("phone call"),
        )
    except CrmError as e:
        if e.extra.get("existing_contact_id"):
            return {
                "status": "already_exists",
                "contact_id": e.extra["existing_contact_id"],
            }
        raise
    return {"status": "created", "contact_id": contact.id, "name": contact.name}


async def _update_lead_status(tool, context: CallContext, arguments: dict) -> dict:
    contact = await _contact(context, arguments.get("contact_id"))
    wanted = str(arguments.get("stage") or "").strip().lower()
    stage = next(
        (
            s
            for s in await _stages(context.organization_id)
            if wanted in (s.name.lower(), s.key)
        ),
        None,
    )
    if stage is None:
        raise CrmError("Unknown stage. Use one of the stages find_customer listed.")
    await operations.update_contact(
        context.organization_id,
        context.actor,
        contact.id,
        ALL_RECORDS,
        {"stage_id": stage.id},
    )
    return {"status": "updated", "stage": stage.name}


async def _log_activity(tool, context: CallContext, arguments: dict) -> dict:
    contact = await _contact(context, arguments.get("contact_id"))
    summary = str(arguments.get("summary") or "").strip()
    if not summary:
        raise CrmError("Give a short summary.")
    activity = await db_client.add_crm_activity(
        context.organization_id,
        contact_id=contact.id,
        body=summary[:2000],
        **context.actor.activity("call", summary.splitlines()[0][:200]),
    )
    return {"status": "saved", "activity_id": activity.id}


async def _create_follow_up(tool, context: CallContext, arguments: dict) -> dict:
    config = (tool.definition or {}).get("config") or {}
    contact = await _contact(context, arguments.get("contact_id"))
    what = str(arguments.get("what") or "").strip()
    if not what:
        raise CrmError("Say what the team should do.")
    assignee = config.get("follow_up_user_id")
    if assignee is not None and not await db_client.is_user_member_of_organization(
        assignee, context.organization_id
    ):
        assignee = None
    task = await operations.create_task(
        context.organization_id,
        context.actor,
        ALL_RECORDS,
        title=what[:300],
        contact_id=contact.id,
        due_at=clock.now()
        + timedelta(hours=int(config.get("follow_up_due_hours") or 24)),
        assigned_user_id=assignee if assignee is not None else contact.assigned_user_id,
        idempotency_key=_key(context, "follow_up", contact.id, what.lower()),
    )
    return {"status": "created", "task_id": task.id}


async def _check_availability(tool, context: CallContext, arguments: dict) -> dict:
    config = (tool.definition or {}).get("config") or {}
    tz = await availability.organization_tz(context.organization_id)
    today = clock.today(tz)
    today_text = f"{today.isoformat()} ({today.strftime('%A')})"
    asked = str(arguments.get("date") or "").strip().lower()
    if asked in ("", "today"):
        first = today
    elif asked == "tomorrow":
        first = today + timedelta(days=1)
    else:
        try:
            first = date.fromisoformat(asked)
        except ValueError:
            raise CrmError(
                f"date must be YYYY-MM-DD, 'today' or 'tomorrow'. Today is {today_text}."
            )
    if first < today:
        # A model does not know today's date and may guess a past year.
        raise CrmError(
            f"That date has passed. Today is {today_text}; ask again for that day."
        )
    try:
        days = max(1, min(int(arguments.get("days") or 1), 7))
    except (TypeError, ValueError):
        days = 1
    slots = await availability.free_slots(
        context.organization_id,
        first_day=first,
        days=days,
        duration_minutes=int(config.get("appointment_minutes") or 60),
        staff_ids=config.get("staff_ids") or None,
    )
    return {
        "status": "ok" if slots else "no_free_slots",
        "today": today_text,
        "searched_from": first.isoformat(),
        "timezone": str(tz),
        "slots": [
            {
                "starts_at": s.starts_at.astimezone(tz).isoformat(),
                "staff_id": s.staff_id,
                "with": s.staff_name,
            }
            for s in slots[:12]
        ],
    }


async def _book_appointment(tool, context: CallContext, arguments: dict) -> dict:
    config = (tool.definition or {}).get("config") or {}
    contact = await _contact(context, arguments.get("contact_id"))
    try:
        starts_at = datetime.fromisoformat(str(arguments.get("starts_at")))
        staff_id = int(arguments.get("staff_id"))
    except (TypeError, ValueError):
        raise CrmError(
            "Use starts_at and staff_id exactly as check_availability returned them."
        )
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(
            tzinfo=await availability.organization_tz(context.organization_id)
        )
    allowed_staff = config.get("staff_ids") or None
    if allowed_staff and staff_id not in allowed_staff:
        raise CrmError("That staff member can't be booked by the agent.")
    if starts_at < clock.now():
        raise CrmError("That time has passed.")
    minutes = int(config.get("appointment_minutes") or 60)
    kind = config.get("appointment_kind") or "appointment"
    appointment = await operations.book_appointment(
        context.organization_id,
        context.actor,
        ALL_RECORDS,
        contact_id=contact.id,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=minutes),
        kind=kind,
        title=f"{kind.replace('_', ' ').capitalize()} with {contact.name or 'caller'}",
        staff_id=staff_id,
        idempotency_key=_key(
            context, "book", contact.id, starts_at.isoformat(), staff_id
        ),
    )
    if appointment.status != "booked":
        return {"status": appointment.status, "appointment_id": appointment.id}
    tz = await availability.organization_tz(context.organization_id)
    return {
        "status": "booked",
        "appointment_id": appointment.id,
        "starts_at": appointment.starts_at.astimezone(tz).isoformat(),
    }


async def _membership_status(tool, context: CallContext, arguments: dict) -> dict:
    if "gym_memberships" not in await templates.installed_modules(
        context.organization_id
    ):
        raise CrmError("Memberships are not set up for this business.")
    try:
        contact = await _verified_contact(context, arguments)
    except NotVerified:
        return _NOT_VERIFIED
    membership = await db_client.gym_membership_summary(
        context.organization_id, contact.id
    )
    if membership is None:
        return {"status": "no_membership"}
    plan = (
        await db_client.crm_get(
            GymPlanModel, context.organization_id, membership.plan_id
        )
        if membership.plan_id
        else None
    )
    today = clock.today(await availability.organization_tz(context.organization_id))
    return {
        "status": "expired" if membership.ends_on < today else membership.status,
        "plan": plan.name if plan else None,
        "ends_on": membership.ends_on.isoformat(),
        "days_left": max((membership.ends_on - today).days, 0),
    }


async def _business_info(tool, context: CallContext, arguments: dict) -> dict:
    from api.db.business_context import current_business_id

    business = await db_client.get_business_workspace(
        context.organization_id, current_business_id()
    )
    settings = (business.settings if business else None) or {}
    tz = await availability.organization_tz(context.organization_id)
    today = clock.today(tz)
    asked = str(arguments.get("date") or "").strip().lower()
    if asked in ("", "today"):
        day = today
    elif asked == "tomorrow":
        day = today + timedelta(days=1)
    else:
        try:
            day = date.fromisoformat(asked)
        except ValueError:
            raise CrmError("date must be YYYY-MM-DD, 'today' or 'tomorrow'.")
    plans = await db_client.crm_list(
        GymPlanModel, context.organization_id, GymPlanModel.active.is_(True)
    )
    found = business_hours.for_day(settings, day)
    return {
        "status": "ok" if found["hours"] else "hours_not_set",
        "date": f"{day.isoformat()} ({day.strftime('%A')})",
        "business": business.name if business else None,
        **found,
        "plans": [
            {
                "name": p.name,
                "duration_days": p.duration_days,
                "price": f"{p.price:.2f}" if p.price is not None else None,
            }
            for p in sorted(plans, key=lambda p: p.duration_days)
        ],
    }


async def _verified_contact(context: CallContext, arguments: dict) -> CrmContactModel:
    """The record, only when this call proved it is this member (verify_code). The backend decides, from
    the stored proof for this call and contact; a caller id, a name or the model's word is never enough.
    An unknown id and an unverified one look the same to the caller."""
    try:
        contact = await _contact(context, arguments.get("contact_id"))
    except CrmError:
        raise NotVerified()
    if not await verification.is_verified(
        context.organization_id, context.workflow_run_id, contact.id
    ):
        raise NotVerified()
    return contact


class NotVerified(Exception):
    pass


_NOT_VERIFIED = {
    "status": "not_verified",
    "message": "The caller is not verified in this call. Share or change nothing private; send a "
    "verification code or offer a call back from the team.",
}


async def _audit_verification(
    step: str, result: str, context: CallContext, contact_id: int
) -> None:
    """Who was asked to prove themselves and what happened; never the code."""
    from api.services.security import audit

    await audit.record(
        f"crm.caller_verification_{step}",
        organization_id=context.organization_id,
        target=f"contact {contact_id}",
        details={"result": result, "workflow_run_id": context.workflow_run_id},
    )


async def _send_verification_code(tool, context: CallContext, arguments: dict) -> dict:
    from api.db.business_context import current_business_id

    generic = {
        "status": "sent_if_registered",
        "message": "If this member has a registered mobile, a 6-digit code was sent to it. Ask the caller to read it out.",
    }
    if context.workflow_run_id is None:
        return {
            "status": "unavailable",
            "message": "Verification works only during a call.",
        }
    try:
        contact = await _contact(context, arguments.get("contact_id"))
    except CrmError:
        return generic  # the same answer whether or not the record exists
    if not contact.phone_normalized:
        return generic
    result = await verification.send_code(
        context.organization_id,
        current_business_id(),
        context.workflow_run_id,
        contact.id,
        contact.phone_normalized,
    )
    await _audit_verification("send", result, context, contact.id)
    if result == "sent":
        return generic
    if result == "wait":
        return {
            "status": "wait",
            "message": "A code was sent a moment ago. Ask the caller to wait for it.",
        }
    if result == "limit":
        return {
            "status": "limit",
            "message": "Too many codes in this call. Offer a call back from the team.",
        }
    return {
        "status": "unavailable",
        "message": "Verification is not available. Share nothing private; offer a call back from the team.",
    }


async def _verify_code(tool, context: CallContext, arguments: dict) -> dict:
    if context.workflow_run_id is None:
        return {"status": "unavailable"}
    try:
        contact = await _contact(context, arguments.get("contact_id"))
    except CrmError:
        return {"status": "wrong"}
    result = await verification.check_code(
        context.organization_id,
        context.workflow_run_id,
        contact.id,
        str(arguments.get("code") or ""),
    )
    await _audit_verification("check", result, context, contact.id)
    messages = {
        "verified": "Verified. You may now share this member's own details.",
        "wrong": "That code is not right. Ask once more.",
        "expired": "The code expired. Offer to send a new one.",
        "locked": "Too many wrong codes. Share nothing private; offer a call back from the team.",
        "no_code": "No code is waiting. Send a new one first.",
    }
    return {"status": result, "message": messages[result]}


async def _freeze_status(tool, context: CallContext, arguments: dict) -> dict:
    from api.db.business_context import current_business_id
    from api.services.gym import rules

    try:
        contact = await _verified_contact(context, arguments)
    except NotVerified:
        return _NOT_VERIFIED
    membership = await db_client.gym_membership_summary(
        context.organization_id, contact.id
    )
    if membership is None:
        return {"status": "no_membership"}
    business = await db_client.get_business_workspace(
        context.organization_id, current_business_id()
    )
    policy = rules.FreezePolicy.from_settings(business.settings if business else None)
    summary = await db_client.gym_freeze_summary(
        context.organization_id, membership.id, policy
    )
    return {
        "status": "ok",
        "membership_status": membership.status,
        "ends_on": membership.ends_on.isoformat(),
        "freeze_days_allowed": summary["allowance_days"],
        "freeze_days_used": summary["used_days"],
        "freeze_days_left": summary["remaining_days"],
    }


async def _own_appointment(context: CallContext, contact, appointment_id: Any):
    try:
        appointment = await db_client.get_crm_appointment(
            context.organization_id, int(appointment_id), ALL_RECORDS
        )
    except (TypeError, ValueError):
        appointment = None
    # Someone else's appointment reads as missing, the same as a number that does not exist.
    if appointment is None or appointment.contact_id != contact.id:
        raise CrmError("Appointment not found.")
    return appointment


async def _my_appointments(tool, context: CallContext, arguments: dict) -> dict:
    try:
        contact = await _verified_contact(context, arguments)
    except NotVerified:
        return _NOT_VERIFIED
    tz = await availability.organization_tz(context.organization_id)
    rows, _ = await db_client.list_crm_appointments(
        context.organization_id,
        ALL_RECORDS,
        contact_id=contact.id,
        status="booked",
        starts_after=clock.now(),
    )
    return {
        "status": "ok",
        "appointments": [
            {
                "appointment_id": a.id,
                "starts_at": a.starts_at.astimezone(tz).isoformat(),
                "kind": a.kind,
                "staff_id": a.staff_id,
            }
            for a in rows
        ],
    }


async def _reschedule_appointment(tool, context: CallContext, arguments: dict) -> dict:
    config = (tool.definition or {}).get("config") or {}
    try:
        contact = await _verified_contact(context, arguments)
    except NotVerified:
        return _NOT_VERIFIED
    appointment = await _own_appointment(
        context, contact, arguments.get("appointment_id")
    )
    if appointment.status != "booked":
        raise CrmError("Only a booked appointment can be moved.")
    try:
        starts_at = datetime.fromisoformat(str(arguments.get("starts_at")))
        staff_id = int(arguments.get("staff_id") or appointment.staff_id)
    except (TypeError, ValueError):
        raise CrmError(
            "Use starts_at and staff_id exactly as check_availability returned them."
        )
    tz = await availability.organization_tz(context.organization_id)
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=tz)
    if starts_at < clock.now():
        raise CrmError("That time has passed.")
    allowed_staff = config.get("staff_ids") or None
    if allowed_staff and staff_id not in allowed_staff:
        raise CrmError("That staff member can't be booked by the agent.")
    old_start = appointment.starts_at
    duration = appointment.ends_at - appointment.starts_at
    # The availability check and the exclusion constraint both run inside update_appointment.
    moved = await operations.update_appointment(
        context.organization_id,
        context.actor,
        appointment.id,
        ALL_RECORDS,
        {"starts_at": starts_at, "ends_at": starts_at + duration, "staff_id": staff_id},
    )
    await db_client.add_crm_activity(
        context.organization_id,
        contact_id=contact.id,
        **context.actor.activity(
            "appointment",
            f"Appointment moved from {old_start.astimezone(tz):%Y-%m-%d %H:%M} to "
            f"{moved.starts_at.astimezone(tz):%Y-%m-%d %H:%M}",
        ),
    )
    return {
        "status": "rescheduled",
        "appointment_id": moved.id,
        "starts_at": moved.starts_at.astimezone(tz).isoformat(),
    }


async def _cancel_appointment(tool, context: CallContext, arguments: dict) -> dict:
    try:
        contact = await _verified_contact(context, arguments)
    except NotVerified:
        return _NOT_VERIFIED
    appointment = await _own_appointment(
        context, contact, arguments.get("appointment_id")
    )
    if appointment.status == "cancelled":
        return {"status": "cancelled", "appointment_id": appointment.id}
    if appointment.status != "booked":
        raise CrmError("Only a booked appointment can be cancelled.")
    done = await operations.update_appointment(
        context.organization_id,
        context.actor,
        appointment.id,
        ALL_RECORDS,
        {"status": "cancelled"},
    )
    return {"status": done.status, "appointment_id": done.id}


COMPLAINT_CATEGORIES = ("service", "billing", "trainer", "facility", "other")


async def _log_complaint(tool, context: CallContext, arguments: dict) -> dict:
    config = (tool.definition or {}).get("config") or {}
    contact = await _contact(context, arguments.get("contact_id"))
    category = str(arguments.get("category") or "").strip().lower()
    if category not in COMPLAINT_CATEGORIES:
        raise CrmError(f"category must be one of: {', '.join(COMPLAINT_CATEGORIES)}.")
    description = str(arguments.get("description") or "").strip()
    if not description:
        raise CrmError("Say what went wrong.")
    assignee = config.get("complaint_user_id") or config.get("follow_up_user_id")
    if assignee is not None and not await db_client.is_user_member_of_organization(
        assignee, context.organization_id
    ):
        assignee = None
    activity = await db_client.add_crm_activity(
        context.organization_id,
        contact_id=contact.id,
        body=description[:2000],
        **context.actor.activity("complaint", f"Complaint ({category})"),
    )
    task = await operations.create_task(
        context.organization_id,
        context.actor,
        ALL_RECORDS,
        title=f"Complaint ({category}): {description}"[:300],
        notes=description[:2000],
        contact_id=contact.id,
        due_at=clock.now() + timedelta(hours=4),
        assigned_user_id=assignee if assignee is not None else contact.assigned_user_id,
        idempotency_key=_key(
            context, "complaint", contact.id, category, description.lower()
        ),
    )
    return {"status": "logged", "task_id": task.id, "activity_id": activity.id}


_RUNNERS = {
    "find_customer": _find_customer,
    "create_lead": _create_lead,
    "update_lead_status": _update_lead_status,
    "log_activity": _log_activity,
    "create_follow_up": _create_follow_up,
    "check_availability": _check_availability,
    "book_appointment": _book_appointment,
    "membership_status": _membership_status,
    "send_verification_code": _send_verification_code,
    "verify_code": _verify_code,
    "business_info": _business_info,
    "freeze_status": _freeze_status,
    "my_appointments": _my_appointments,
    "reschedule_appointment": _reschedule_appointment,
    "cancel_appointment": _cancel_appointment,
    "log_complaint": _log_complaint,
}


async def run_crm_operation(
    tool: Any, operation: str, arguments: dict, context: CallContext
) -> dict:
    """Runs one operation the tool allows. Errors come back as a status the agent can say,
    never as a claim that something happened."""
    allowed = ((tool.definition or {}).get("config") or {}).get("operations") or []
    if operation not in allowed or operation not in _RUNNERS:
        return {"status": "error", "error": "This function is not enabled."}
    declared = {
        p
        for d in crm_function_definitions(tool)
        if d["operation"] == operation
        for p in d["properties"]
    }
    arguments = {k: v for k, v in (arguments or {}).items() if k in declared}
    business_id = await _business_for_call(context)
    if business_id is None:
        return {
            "status": "error",
            "error": "This agent is not assigned to a business, so it cannot use the CRM.",
        }
    try:
        # The agent's CRM is its business's CRM and nothing else.
        with use_business(business_id):
            return await _RUNNERS[operation](tool, context, arguments)
    except CrmError as e:
        return {"status": "error", "error": e.message}


async def _business_for_call(context: CallContext) -> int | None:
    """The business of the agent this call runs for. An agent with none is used only when
    its organization has a single business, never guessed among several."""
    if context.workflow_run_id is not None:
        found = await db_client.business_id_for_workflow_run(
            context.organization_id, context.workflow_run_id
        )
        if found is not None:
            return found
    return await db_client.only_business_id(context.organization_id)
