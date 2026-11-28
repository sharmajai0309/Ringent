"""CRM writes shared by the app's routes and the agent's tools, so both follow the same
rules: phone numbers normalized, duplicates refused, every change leaves an activity,
bookings checked against shifts and refused by the database on overlap, and connected
external CRMs told through the outbox (never inside the request or the call).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from api.db import db_client
from api.db.crm_client import DuplicateContactError, RecordScope, SlotTakenError
from api.db.crm_models import (
    CrmAppointmentModel,
    CrmContactModel,
    CrmCustomFieldDefinitionModel,
    CrmPipelineStageModel,
)
from api.services.compliance.phone import normalize_phone_number
from api.services.crm import availability, sync

LIFECYCLES = ("lead", "customer", "inactive")
APPOINTMENT_STATUSES = ("booked", "completed", "cancelled", "no_show")
TASK_STATUSES = ("open", "done", "cancelled")
MAX_CUSTOM_FIELDS = 25
MAX_CUSTOM_TEXT = 500


class CrmError(Exception):
    """A request the CRM refuses, with a message fit for the person or the agent."""

    def __init__(self, message: str, status_code: int = 400, **extra: Any):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.extra = extra


@dataclass(frozen=True)
class Actor:
    """Who made a change, for the activity and created_by columns."""

    kind: str  # user | agent | system | sync
    user_id: int | None = None
    workflow_run_id: int | None = None

    def activity(self, kind: str, summary: str, **extra) -> dict:
        return {
            "kind": kind,
            "summary": summary[:500],
            "actor_kind": self.kind,
            "actor_user_id": self.user_id,
            "workflow_run_id": self.workflow_run_id,
            **extra,
        }


def normalize_phone(raw: str | None) -> str | None:
    if raw is None or not str(raw).strip():
        return None
    normalized = normalize_phone_number(raw)
    if normalized is None:
        raise CrmError("That phone number doesn't look valid.")
    return normalized


async def validate_custom_fields(organization_id: int, values: dict | None) -> dict:
    """Only defined keys, typed and bounded. Unknown keys are refused, not stored."""
    values = values or {}
    if not values:
        return {}
    definitions = {
        d.key: d
        for d in await db_client.crm_list(
            CrmCustomFieldDefinitionModel,
            organization_id,
            CrmCustomFieldDefinitionModel.object_type == "contact",
        )
    }
    clean: dict[str, Any] = {}
    for key, value in values.items():
        definition = definitions.get(key)
        if definition is None:
            raise CrmError(f"Unknown field '{key}'.")
        if value is None or value == "":
            continue
        kind = definition.field_type
        if kind == "number":
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise CrmError(f"{definition.label} must be a number.")
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise CrmError(f"{definition.label} must be yes or no.")
        elif kind == "date":
            try:
                value = datetime.strptime(str(value), "%Y-%m-%d").date().isoformat()
            except ValueError:
                raise CrmError(f"{definition.label} must be a date (YYYY-MM-DD).")
        elif kind == "select":
            if value not in (definition.options or []):
                raise CrmError(f"{definition.label} must be one of the listed options.")
        else:
            value = str(value)[:MAX_CUSTOM_TEXT]
        clean[key] = value
    missing = [
        d.label for d in definitions.values() if d.required and d.key not in clean
    ]
    if missing:
        raise CrmError(f"Required: {', '.join(missing)}.")
    return clean


async def _check_stage(
    organization_id: int, stage_id: int | None
) -> CrmPipelineStageModel | None:
    if stage_id is None:
        return None
    stage = await db_client.crm_get(CrmPipelineStageModel, organization_id, stage_id)
    if stage is None:
        raise CrmError("Pipeline stage not found.", 404)
    return stage


async def _check_member(organization_id: int, user_id: int | None) -> None:
    if user_id is not None and not await db_client.is_user_member_of_organization(
        user_id, organization_id
    ):
        raise CrmError("That person isn't a member of this team.")


async def create_contact(
    organization_id: int,
    actor: Actor,
    *,
    name: str | None = None,
    phone: str | None = None,
    email: str | None = None,
    lifecycle: str = "lead",
    stage_id: int | None = None,
    source_id: int | None = None,
    interest: str | None = None,
    assigned_user_id: int | None = None,
    custom_fields: dict | None = None,
) -> CrmContactModel:
    if lifecycle not in LIFECYCLES:
        raise CrmError("Unknown lifecycle.")
    if not (name or phone or email):
        raise CrmError("Give at least a name, phone number or email.")
    phone_normalized = normalize_phone(phone)
    await _check_stage(organization_id, stage_id)
    await _check_member(organization_id, assigned_user_id)
    try:
        contact = await db_client.create_crm_contact(
            organization_id,
            name=(name or "").strip() or None,
            phone=(phone or "").strip() or None,
            phone_normalized=phone_normalized,
            email=(email or "").strip().lower() or None,
            lifecycle=lifecycle,
            stage_id=stage_id,
            source_id=source_id,
            interest=interest,
            assigned_user_id=assigned_user_id,
            custom_fields=await validate_custom_fields(organization_id, custom_fields),
            created_via=actor.kind,
            created_by_user_id=actor.user_id,
            workflow_run_id=actor.workflow_run_id,
            activity=actor.activity(
                "created",
                f"{'Lead' if lifecycle == 'lead' else 'Contact'} created"
                + (" by the voice agent" if actor.kind == "agent" else ""),
            ),
        )
    except DuplicateContactError as e:
        raise CrmError(
            "A contact with this phone number already exists.",
            409,
            existing_contact_id=e.existing_id,
        )
    await sync.contact_changed(organization_id, contact)
    return contact


async def update_contact(
    organization_id: int,
    actor: Actor,
    contact_id: int,
    scope: RecordScope,
    changes: dict[str, Any],
) -> CrmContactModel:
    current = await db_client.get_crm_contact(organization_id, contact_id, scope)
    if current is None:
        raise CrmError("Contact not found.", 404)
    values: dict[str, Any] = {}
    activities: list[dict] = []
    for key in ("name", "interest"):
        if key in changes:
            values[key] = (changes[key] or "").strip() or None
    if "email" in changes:
        values["email"] = (changes["email"] or "").strip().lower() or None
    if "phone" in changes:
        values["phone"] = (changes["phone"] or "").strip() or None
        values["phone_normalized"] = normalize_phone(changes["phone"])
    if "source_id" in changes:
        values["source_id"] = changes["source_id"]
    if "custom_fields" in changes:
        merged = {**(current.custom_fields or {}), **(changes["custom_fields"] or {})}
        values["custom_fields"] = await validate_custom_fields(organization_id, merged)
    if "stage_id" in changes and changes["stage_id"] != current.stage_id:
        stage = await _check_stage(organization_id, changes["stage_id"])
        values["stage_id"] = changes["stage_id"]
        activities.append(
            actor.activity(
                "status_change",
                f"Moved to {stage.name if stage else 'no stage'}",
                details={
                    "from_stage_id": current.stage_id,
                    "to_stage_id": changes["stage_id"],
                },
            )
        )
        if stage is not None and stage.outcome == "won" and "lifecycle" not in changes:
            changes = {**changes, "lifecycle": "customer"}
    if "lifecycle" in changes and changes["lifecycle"] != current.lifecycle:
        if changes["lifecycle"] not in LIFECYCLES:
            raise CrmError("Unknown lifecycle.")
        values["lifecycle"] = changes["lifecycle"]
        activities.append(
            actor.activity(
                "status_change",
                f"Now a {changes['lifecycle']}",
                details={"from": current.lifecycle, "to": changes["lifecycle"]},
            )
        )
    if (
        "assigned_user_id" in changes
        and changes["assigned_user_id"] != current.assigned_user_id
    ):
        await _check_member(organization_id, changes["assigned_user_id"])
        values["assigned_user_id"] = changes["assigned_user_id"]
        activities.append(
            actor.activity(
                "assignment",
                "Assigned" if changes["assigned_user_id"] else "Unassigned",
                details={
                    "from_user_id": current.assigned_user_id,
                    "to_user_id": changes["assigned_user_id"],
                },
            )
        )
    if not values:
        return current
    try:
        contact = await db_client.update_crm_contact(
            organization_id, contact_id, scope, values, activities=activities
        )
    except DuplicateContactError as e:
        raise CrmError(
            "Another contact already has this phone number.",
            409,
            existing_contact_id=e.existing_id,
        )
    if contact is None:
        raise CrmError("Contact not found.", 404)
    await sync.contact_changed(organization_id, contact)
    return contact


async def delete_contact(
    organization_id: int, actor: Actor, contact_id: int, scope: RecordScope
) -> None:
    contact = await db_client.update_crm_contact(
        organization_id,
        contact_id,
        scope,
        # The number is freed so the same person can come back as a new contact.
        {"deleted_at": datetime.now(UTC), "phone_normalized": None},
        activities=[actor.activity("deleted", "Contact deleted")],
    )
    if contact is None:
        raise CrmError("Contact not found.", 404)


async def add_note(
    organization_id: int, actor: Actor, contact_id: int, scope: RecordScope, text: str
):
    if await db_client.get_crm_contact(organization_id, contact_id, scope) is None:
        raise CrmError("Contact not found.", 404)
    text = (text or "").strip()
    if not text:
        raise CrmError("Write something in the note.")
    activity = await db_client.add_crm_activity(
        organization_id,
        contact_id=contact_id,
        body=text[:5000],
        **actor.activity("note", text.splitlines()[0][:200]),
    )
    await sync.note_added(organization_id, activity)
    return activity


async def create_task(
    organization_id: int,
    actor: Actor,
    scope: RecordScope,
    *,
    title: str,
    contact_id: int | None = None,
    notes: str | None = None,
    due_at: datetime | None = None,
    assigned_user_id: int | None = None,
    idempotency_key: str | None = None,
):
    title = (title or "").strip()
    if not title:
        raise CrmError("Give the task a title.")
    if (
        contact_id is not None
        and await db_client.get_crm_contact(organization_id, contact_id, scope) is None
    ):
        raise CrmError("Contact not found.", 404)
    await _check_member(organization_id, assigned_user_id)
    task, _created = await db_client.create_crm_task(
        organization_id,
        title=title[:300],
        contact_id=contact_id,
        notes=notes,
        due_at=due_at,
        assigned_user_id=assigned_user_id,
        created_via=actor.kind,
        created_by_user_id=actor.user_id,
        workflow_run_id=actor.workflow_run_id,
        idempotency_key=idempotency_key,
        activity=actor.activity("task", f"Follow-up: {title[:200]}"),
    )
    return task


async def book_appointment(
    organization_id: int,
    actor: Actor,
    scope: RecordScope,
    *,
    contact_id: int,
    starts_at: datetime,
    ends_at: datetime,
    kind: str = "appointment",
    title: str | None = None,
    staff_id: int | None = None,
    assigned_user_id: int | None = None,
    location: str | None = None,
    notes: str | None = None,
    idempotency_key: str | None = None,
    require_shift: bool = True,
):
    """Books only a time the staff member works and has free. The exclusion constraint
    settles two bookings racing for the same slot."""
    if starts_at.tzinfo is None or ends_at.tzinfo is None:
        raise CrmError("Times need a timezone.")
    if ends_at <= starts_at:
        raise CrmError("The appointment must end after it starts.")
    if await db_client.get_crm_contact(organization_id, contact_id, scope) is None:
        raise CrmError("Contact not found.", 404)
    await _check_member(organization_id, assigned_user_id)
    if idempotency_key:
        # A repeat of a booking that already happened returns it, before the slot check
        # would call its own booking a clash.
        done = await db_client.crm_list(
            CrmAppointmentModel,
            organization_id,
            CrmAppointmentModel.idempotency_key == idempotency_key,
        )
        if done:
            return done[0]
    if staff_id is not None:
        reasons = await availability.staff_conflicts(
            organization_id, staff_id, starts_at, ends_at
        )
        if not require_shift:
            reasons = [r for r in reasons if not r.startswith("Outside")]
        if reasons:
            raise CrmError(" ".join(reasons), 409)
    try:
        appointment, _created = await db_client.create_crm_appointment(
            organization_id,
            contact_id=contact_id,
            kind=kind,
            title=title,
            starts_at=starts_at,
            ends_at=ends_at,
            staff_id=staff_id,
            assigned_user_id=assigned_user_id,
            location=location,
            notes=notes,
            created_via=actor.kind,
            created_by_user_id=actor.user_id,
            workflow_run_id=actor.workflow_run_id,
            idempotency_key=idempotency_key,
            activity=actor.activity(
                "appointment",
                f"{kind.replace('_', ' ').capitalize()} booked for "
                f"{starts_at.astimezone(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
            ),
        )
    except SlotTakenError:
        raise CrmError("That time was just taken. Pick another slot.", 409)
    return appointment


async def update_appointment(
    organization_id: int,
    actor: Actor,
    appointment_id: int,
    scope: RecordScope,
    changes: dict[str, Any],
):
    current = await db_client.get_crm_appointment(
        organization_id, appointment_id, scope
    )
    if current is None:
        raise CrmError("Appointment not found.", 404)
    if "status" in changes and changes["status"] not in APPOINTMENT_STATUSES:
        raise CrmError("Unknown status.")
    starts_at = changes.get("starts_at", current.starts_at)
    ends_at = changes.get("ends_at", current.ends_at)
    staff_id = changes.get("staff_id", current.staff_id)
    status = changes.get("status", current.status)
    if ends_at <= starts_at:
        raise CrmError("The appointment must end after it starts.")
    moved = (starts_at, ends_at, staff_id) != (
        current.starts_at,
        current.ends_at,
        current.staff_id,
    )
    if moved and status == "booked" and staff_id is not None:
        reasons = await availability.staff_conflicts(
            organization_id,
            staff_id,
            starts_at,
            ends_at,
            ignore_appointment_id=current.id,
        )
        if reasons:
            raise CrmError(" ".join(reasons), 409)
    try:
        appointment = await db_client.update_crm_appointment(
            organization_id, appointment_id, scope, changes
        )
    except SlotTakenError:
        raise CrmError("That time was just taken. Pick another slot.", 409)
    if "status" in changes and changes["status"] != current.status:
        await db_client.add_crm_activity(
            organization_id,
            contact_id=current.contact_id,
            **actor.activity(
                "appointment", f"Appointment {changes['status'].replace('_', ' ')}"
            ),
        )
    return appointment
