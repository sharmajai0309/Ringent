"""Business CRM: contacts and leads, history, tasks, appointments, staff and shifts,
pipeline settings, business templates and the gym module.

Each route names the permission it needs through ``crm_actor``; the actor carries the
member's record scope, which every query applies. Records of another organization, or
outside an ``assigned`` member's scope, read as not found.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from api.services import clock
from api.db import db_client
from api.db.crm_client import BUSINESS_TZ, DuplicateKeyError
from api.db.gym_client import GymConflict
from api.db.crm_models import (
    CrmCustomFieldDefinitionModel,
    CrmLeadSourceModel,
    CrmPipelineStageModel,
    CrmStaffModel,
    CrmStaffTimeOffModel,
    GymAttendanceModel,
    GymMembershipModel,
    GymPlanModel,
)
from api.services.auth.permissions import ROLE_TRAINER
from api.services.auth.permissions import Permission as P
from api.services.crm import availability, operations, templates
from api.services.crm.access import CrmActor, crm_actor
from api.services.crm.operations import Actor, CrmError
from api.services.security import audit

router = APIRouter(prefix="/crm", tags=["crm"])

ANY_CRM_VIEW = (P.CRM_CONTACTS_VIEW, P.CRM_LEADS_VIEW, P.CRM_APPOINTMENTS_VIEW)


def _http(error: CrmError) -> HTTPException:
    detail = error.message
    if error.extra.get("existing_contact_id"):
        detail = f"{detail} (contact #{error.extra['existing_contact_id']})"
    return HTTPException(status_code=error.status_code, detail=detail)


def _by(actor: CrmActor) -> Actor:
    return Actor("user", user_id=actor.user_id)


def _page(page: int, page_size: int) -> tuple[int, int]:
    return (page - 1) * page_size, page_size


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------------ schemas


class StageOut(_Out):
    id: int
    key: str
    name: str
    position: int
    outcome: str


class SourceOut(_Out):
    id: int
    name: str


class CustomFieldOut(_Out):
    id: int
    key: str
    label: str
    field_type: str
    options: list[str] | None = None
    required: bool
    position: int


class StaffOut(_Out):
    id: int
    name: str
    job_title: str | None = None
    responsibilities: str | None = None
    specialization: str | None = None
    phone: str | None = None
    email: str | None = None
    user_id: int | None = None
    active: bool


class MemberOut(BaseModel):
    id: int
    email: str | None
    role: str


class TemplateOut(BaseModel):
    key: str
    name: str
    category: str
    description: str
    version: int
    modules: list[str]
    labels: dict[str, str]
    appointment_kinds: list[str]
    agent_operations: list[str]
    views: list[dict]
    knowledge_guide: list[dict]
    agent_business_type: str
    installed_version: int | None = None
    upgrade_available: bool = False


class MetaOut(BaseModel):
    stages: list[StageOut]
    sources: list[SourceOut]
    custom_fields: list[CustomFieldOut]
    staff: list[StaffOut]
    members: list[MemberOut]
    templates: list[TemplateOut]
    modules: list[str]
    labels: dict[str, str]
    appointment_kinds: list[str]
    record_scope: Literal["all", "assigned"]
    can_view_payments: bool


class ContactOut(_Out):
    id: int
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    lifecycle: str
    stage_id: int | None = None
    source_id: int | None = None
    interest: str | None = None
    assigned_user_id: int | None = None
    custom_fields: dict[str, Any] = {}
    created_via: str
    workflow_run_id: int | None = None
    created_at: datetime
    updated_at: datetime


class ContactPage(BaseModel):
    items: list[ContactOut]
    total: int
    page: int
    page_size: int


class ContactIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    lifecycle: Literal["lead", "customer", "inactive"] = "lead"
    stage_id: int | None = None
    source_id: int | None = None
    interest: str | None = Field(default=None, max_length=300)
    assigned_user_id: int | None = None
    custom_fields: dict[str, Any] | None = None


class ContactPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    lifecycle: Literal["lead", "customer", "inactive"] | None = None
    stage_id: int | None = None
    source_id: int | None = None
    interest: str | None = Field(default=None, max_length=300)
    assigned_user_id: int | None = None
    custom_fields: dict[str, Any] | None = None


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


class ActivityOut(_Out):
    id: int
    contact_id: int | None = None
    kind: str
    summary: str
    body: str | None = None
    actor_kind: str
    actor_user_id: int | None = None
    workflow_run_id: int | None = None
    created_at: datetime


class ActivityPage(BaseModel):
    items: list[ActivityOut]
    total: int
    contact_names: dict[int, str | None] = {}
    # workflow_run_id -> agent id, to link a call entry to its run page.
    run_workflows: dict[int, int] = {}


class TaskOut(_Out):
    id: int
    contact_id: int | None = None
    title: str
    notes: str | None = None
    due_at: datetime | None = None
    status: str
    assigned_user_id: int | None = None
    created_via: str
    completed_at: datetime | None = None
    created_at: datetime


class TaskPage(BaseModel):
    items: list[TaskOut]
    total: int
    contact_names: dict[int, str | None] = {}


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    contact_id: int | None = None
    notes: str | None = Field(default=None, max_length=5000)
    due_at: datetime | None = None
    assigned_user_id: int | None = None


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    notes: str | None = Field(default=None, max_length=5000)
    due_at: datetime | None = None
    status: Literal["open", "done", "cancelled"] | None = None
    assigned_user_id: int | None = None


class AppointmentOut(_Out):
    id: int
    contact_id: int
    kind: str
    title: str | None = None
    starts_at: datetime
    ends_at: datetime
    status: str
    staff_id: int | None = None
    assigned_user_id: int | None = None
    location: str | None = None
    notes: str | None = None
    created_via: str
    workflow_run_id: int | None = None


class AppointmentPage(BaseModel):
    items: list[AppointmentOut]
    total: int
    contact_names: dict[int, str | None] = {}


class AppointmentIn(BaseModel):
    contact_id: int
    starts_at: datetime
    ends_at: datetime
    kind: str = Field(default="appointment", max_length=30, pattern=r"^[a-z_]+$")
    title: str | None = Field(default=None, max_length=200)
    staff_id: int | None = None
    assigned_user_id: int | None = None
    location: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)
    # Staff can be booked outside their shift only when a manager says so.
    outside_shift: bool = False


class AppointmentPatch(BaseModel):
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    status: Literal["booked", "completed", "cancelled", "no_show"] | None = None
    staff_id: int | None = None
    location: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)


class SlotOut(BaseModel):
    staff_id: int
    staff_name: str
    starts_at: datetime
    ends_at: datetime


class StageIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    outcome: Literal["open", "won", "lost"] = "open"
    position: int | None = None


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class CustomFieldIn(BaseModel):
    key: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=80)
    field_type: Literal["text", "number", "date", "select", "boolean"]
    options: list[str] | None = Field(default=None, max_length=30)
    required: bool = False

    @field_validator("options")
    @classmethod
    def _options(cls, v):
        return [o.strip()[:60] for o in v if o.strip()] if v else v


class StaffIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    job_title: str | None = Field(default=None, max_length=120)
    responsibilities: str | None = Field(default=None, max_length=500)
    specialization: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    user_id: int | None = None
    active: bool = True


class StaffPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    job_title: str | None = Field(default=None, max_length=120)
    responsibilities: str | None = Field(default=None, max_length=500)
    specialization: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    user_id: int | None = None
    active: bool | None = None


class ShiftIn(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time


class ShiftOut(_Out):
    id: int
    staff_id: int
    weekday: int
    start_time: time
    end_time: time


class TimeOffIn(BaseModel):
    starts_at: datetime
    ends_at: datetime
    reason: str | None = Field(default=None, max_length=200)


class TimeOffOut(_Out):
    id: int
    staff_id: int
    starts_at: datetime
    ends_at: datetime
    reason: str | None = None


class ScheduleOut(BaseModel):
    staff: list[StaffOut]
    shifts: list[ShiftOut]
    time_off: list[TimeOffOut]
    appointments: list[AppointmentOut]
    contact_names: dict[int, str | None] = {}
    timezone: str


class InstallOut(BaseModel):
    template: TemplateOut
    added: dict[str, int]


class PlanOut(_Out):
    id: int
    name: str
    duration_days: int
    price: Decimal | None = None
    currency: str
    description: str | None = None
    plan_type: str = "custom"
    facilities: list[str] = []
    session_allowance: int | None = None
    freeze_days_allowed: int | None = None
    active: bool


class PlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    duration_days: int = Field(gt=0, le=3660)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=2000)
    plan_type: Literal["monthly", "quarterly", "half_yearly", "annual", "custom"] = (
        "custom"
    )
    facilities: list[str] = Field(default_factory=list, max_length=30)
    session_allowance: int | None = Field(default=None, ge=0, le=10000)
    freeze_days_allowed: int | None = Field(default=None, ge=0, le=365)
    active: bool = True


class PlanPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    duration_days: int | None = Field(default=None, gt=0, le=3660)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    description: str | None = Field(default=None, max_length=2000)
    plan_type: (
        Literal["monthly", "quarterly", "half_yearly", "annual", "custom"] | None
    ) = None
    facilities: list[str] | None = Field(default=None, max_length=30)
    session_allowance: int | None = Field(default=None, ge=0, le=10000)
    freeze_days_allowed: int | None = Field(default=None, ge=0, le=365)
    active: bool | None = None


class MembershipOut(_Out):
    id: int
    contact_id: int
    plan_id: int | None = None
    starts_on: date
    ends_on: date
    status: str
    # Hidden (null) for roles without crm.payments.view.
    price: Decimal | None = None
    payment_status: str | None = None
    notes: str | None = None
    expired: bool = False
    days_left: int = 0


class MembershipPage(BaseModel):
    items: list[MembershipOut]
    total: int
    contact_names: dict[int, str | None] = {}


class MembershipIn(BaseModel):
    contact_id: int
    plan_id: int | None = None
    starts_on: date
    ends_on: date | None = None
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    payment_status: Literal["unpaid", "partial", "paid", "waived"] = "unpaid"
    notes: str | None = Field(default=None, max_length=2000)


class MembershipPatch(BaseModel):
    ends_on: date | None = None
    status: Literal["active", "frozen", "cancelled"] | None = None
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    payment_status: Literal["unpaid", "partial", "paid", "waived"] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class AttendanceIn(BaseModel):
    contact_id: int
    staff_id: int | None = None


class AttendanceOut(_Out):
    id: int
    contact_id: int
    checked_in_at: datetime
    checked_out_at: datetime | None = None
    source: str = "desk"
    staff_id: int | None = None


class AttendancePage(BaseModel):
    items: list[AttendanceOut]
    contact_names: dict[int, str | None] = {}


class GymDashboardOut(BaseModel):
    total_members: int
    new_leads_7d: int
    open_leads: int
    active_memberships: int
    expiring_30d: int
    upcoming_trials: int
    upcoming_appointments: int
    open_follow_ups: int
    check_ins_today: int


# --------------------------------------------------------------------------- meta


def _template_out(template, installed_version: int | None = None) -> TemplateOut:
    return TemplateOut(
        key=template.key,
        name=template.name,
        category=template.category,
        description=template.description,
        version=template.version,
        modules=list(template.modules),
        labels=template.labels,
        appointment_kinds=list(template.appointment_kinds),
        agent_operations=list(template.agent_operations),
        views=list(template.views),
        knowledge_guide=list(template.knowledge_guide),
        agent_business_type=template.agent_business_type,
        installed_version=installed_version,
        upgrade_available=installed_version is not None
        and installed_version < template.version,
    )


async def _templates_out(organization_id: int) -> list[TemplateOut]:
    installed = {
        i.template_key: i.version
        for i in await db_client.get_template_installations(organization_id)
    }
    return [
        _template_out(t, installed.get(t.key)) for t in templates.TEMPLATES.values()
    ]


@router.get("/meta", response_model=MetaOut)
async def get_meta(
    actor: CrmActor = Depends(crm_actor(*ANY_CRM_VIEW, P.CRM_STAFF_MANAGE)),
):
    org = actor.organization_id
    template_list = await _templates_out(org)
    installed = [t for t in template_list if t.installed_version is not None]
    labels: dict[str, str] = {}
    kinds: list[str] = []
    modules = set(templates.CORE_MODULES)
    for t in installed:
        labels = {**t.labels, **labels}
        kinds += [k for k in t.appointment_kinds if k not in kinds]
        modules.update(t.modules)
    members = await db_client.get_organization_members(org)
    return MetaOut(
        stages=await db_client.crm_list(
            CrmPipelineStageModel,
            org,
            order_by=(CrmPipelineStageModel.position, CrmPipelineStageModel.id),
        ),
        sources=await db_client.crm_list(CrmLeadSourceModel, org),
        custom_fields=await db_client.crm_list(
            CrmCustomFieldDefinitionModel,
            org,
            order_by=(CrmCustomFieldDefinitionModel.position,),
        ),
        staff=await db_client.crm_list(
            CrmStaffModel, org, order_by=(CrmStaffModel.name,)
        ),
        members=[MemberOut(id=m.id, email=m.email, role=role) for m, role in members],
        templates=template_list,
        modules=sorted(modules),
        labels=labels,
        appointment_kinds=kinds or ["appointment", "meeting"],
        record_scope="assigned" if actor.scope.assigned_only else "all",
        can_view_payments=actor.can(P.CRM_PAYMENTS_VIEW),
    )


# ----------------------------------------------------------------------- contacts


def _lifecycles_for(
    actor: CrmActor, lifecycle: str | None
) -> tuple[str | None, list[str] | None]:
    """Leads need crm.leads.*, other contacts crm.contacts.*."""
    can_leads = actor.can(P.CRM_LEADS_VIEW)
    can_contacts = actor.can(P.CRM_CONTACTS_VIEW)
    if (
        lifecycle == "lead"
        and not can_leads
        or lifecycle not in (None, "lead")
        and not can_contacts
    ):
        raise HTTPException(
            status_code=403, detail="Your role doesn't allow this list."
        )
    if lifecycle is None and not (can_leads and can_contacts):
        return None, ["lead"] if can_leads else ["customer", "inactive"]
    return lifecycle, None


def _require_manage(actor: CrmActor, lifecycle: str) -> None:
    needed = P.CRM_LEADS_MANAGE if lifecycle == "lead" else P.CRM_CONTACTS_MANAGE
    if not actor.can(needed):
        raise HTTPException(
            status_code=403, detail=f"Your role doesn't allow this ({needed.value})."
        )


@router.get("/contacts", response_model=ContactPage)
async def list_contacts(
    lifecycle: Literal["lead", "customer", "inactive"] | None = None,
    stage_id: int | None = None,
    assigned_user_id: int | None = None,
    q: str | None = Query(default=None, max_length=100),
    sort: Literal[
        "-created_at", "created_at", "-updated_at", "name", "-name"
    ] = "-created_at",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW, P.CRM_LEADS_VIEW)),
):
    lifecycle, lifecycles = _lifecycles_for(actor, lifecycle)
    phone = None
    if q:
        try:
            phone = operations.normalize_phone(q)
        except CrmError:
            phone = None
    offset, limit = _page(page, page_size)
    items, total = await db_client.list_crm_contacts(
        actor.organization_id,
        actor.scope,
        lifecycle=lifecycle,
        lifecycles=lifecycles,
        stage_id=stage_id,
        assigned_user_id=assigned_user_id,
        search=q,
        phone_normalized=phone,
        sort=sort,
        offset=offset,
        limit=limit,
    )
    return ContactPage(
        items=[_for_actor(actor, c) for c in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/contacts/export")
async def export_contacts(
    http_request: Request,
    lifecycle: Literal["lead", "customer", "inactive"] | None = None,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW, P.CRM_LEADS_VIEW)),
):
    lifecycle, lifecycles = _lifecycles_for(actor, lifecycle)
    items, total = await db_client.list_crm_contacts(
        actor.organization_id,
        actor.scope,
        lifecycle=lifecycle,
        lifecycles=lifecycles,
        limit=10000,
    )
    names = await db_client.crm_lookup_names(actor.organization_id)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "id",
            "name",
            "phone",
            "email",
            "lifecycle",
            "stage",
            "source",
            "interest",
            "created_at",
        ]
    )
    for c in items:
        writer.writerow(
            [
                c.id,
                c.name or "",
                c.phone or "",
                c.email or "",
                c.lifecycle,
                names["stages"].get(c.stage_id, ""),
                names["sources"].get(c.source_id, ""),
                c.interest or "",
                c.created_at.isoformat(),
            ]
        )
    await audit.record(
        audit.CRM_CONTACTS_EXPORTED,
        user=actor.user,
        details={"rows": len(items), "lifecycle": lifecycle},
        request=http_request,
    )
    return StreamingResponse(
        iter([out.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="contacts.csv"'},
    )


@router.post("/contacts", response_model=ContactOut)
async def create_contact(
    body: ContactIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE, P.CRM_LEADS_MANAGE)),
):
    _require_manage(actor, body.lifecycle)
    values = body.model_dump()
    if values["assigned_user_id"] not in (None, actor.user_id) and not actor.can(
        P.CRM_ASSIGNMENTS_MANAGE
    ):
        raise HTTPException(
            status_code=403, detail="Only managers assign records to others."
        )
    if actor.scope.assigned_only and values["assigned_user_id"] is None:
        # Otherwise the creator could not see what they just made.
        values["assigned_user_id"] = actor.user_id
    try:
        return await operations.create_contact(
            actor.organization_id, _by(actor), **values
        )
    except CrmError as e:
        raise _http(e)


@router.get("/contacts/{contact_id}", response_model=ContactOut)
async def get_contact(
    contact_id: int,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW, P.CRM_LEADS_VIEW)),
):
    contact = await db_client.get_crm_contact(
        actor.organization_id, contact_id, actor.scope
    )
    if contact is None:
        raise HTTPException(status_code=404, detail="Contact not found.")
    _lifecycles_for(actor, contact.lifecycle)
    return _for_actor(actor, contact)


def _for_actor(actor: CrmActor, contact) -> ContactOut:
    """A trainer sees who the member is, not their email or the business's own custom fields."""
    out = ContactOut.model_validate(contact)
    if actor.role == ROLE_TRAINER:
        out.email = None
        out.custom_fields = {}
    return out


@router.patch("/contacts/{contact_id}", response_model=ContactOut)
async def update_contact(
    contact_id: int,
    body: ContactPatch,
    http_request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE, P.CRM_LEADS_MANAGE)),
):
    current = await db_client.get_crm_contact(
        actor.organization_id, contact_id, actor.scope
    )
    if current is None:
        raise HTTPException(status_code=404, detail="Contact not found.")
    changes = body.model_dump(exclude_unset=True)
    _require_manage(actor, current.lifecycle)
    if "lifecycle" in changes:
        _require_manage(actor, changes["lifecycle"])
    if "assigned_user_id" in changes and not actor.can(P.CRM_ASSIGNMENTS_MANAGE):
        raise HTTPException(status_code=403, detail="Only managers assign records.")
    try:
        contact = await operations.update_contact(
            actor.organization_id, _by(actor), contact_id, actor.scope, changes
        )
    except CrmError as e:
        raise _http(e)
    if "assigned_user_id" in changes:
        await audit.record(
            audit.CRM_RECORD_ASSIGNED,
            user=actor.user,
            target=f"contact {contact_id}",
            details={"to_user_id": changes["assigned_user_id"]},
            request=http_request,
        )
    return contact


@router.delete("/contacts/{contact_id}", status_code=204)
async def delete_contact(
    contact_id: int,
    http_request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_DELETE)),
):
    try:
        await operations.delete_contact(
            actor.organization_id, _by(actor), contact_id, actor.scope
        )
    except CrmError as e:
        raise _http(e)
    await audit.record(
        audit.CRM_CONTACT_DELETED,
        user=actor.user,
        target=f"contact {contact_id}",
        request=http_request,
    )


@router.post("/contacts/{contact_id}/notes", response_model=ActivityOut)
async def add_note(
    contact_id: int,
    body: NoteIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_ACTIVITIES_MANAGE)),
):
    try:
        return await operations.add_note(
            actor.organization_id, _by(actor), contact_id, actor.scope, body.text
        )
    except CrmError as e:
        raise _http(e)


@router.get("/activities", response_model=ActivityPage)
async def list_activities(
    contact_id: int | None = None,
    kind: str | None = Query(default=None, max_length=30),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(*ANY_CRM_VIEW)),
):
    offset, limit = _page(page, page_size)
    items, total = await db_client.list_crm_activities(
        actor.organization_id,
        actor.scope,
        contact_id=contact_id,
        kind=kind,
        offset=offset,
        limit=limit,
    )
    names = await db_client.crm_contact_names(
        actor.organization_id, (a.contact_id for a in items)
    )
    runs = await db_client.run_workflow_ids(
        actor.organization_id, (a.workflow_run_id for a in items)
    )
    return ActivityPage(
        items=items, total=total, contact_names=names, run_workflows=runs
    )


# -------------------------------------------------------------------------- tasks


@router.get("/tasks", response_model=TaskPage)
async def list_tasks(
    status: Literal["open", "done", "cancelled"] | None = None,
    contact_id: int | None = None,
    assigned_user_id: int | None = None,
    mine: bool = False,
    overdue: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(*ANY_CRM_VIEW)),
):
    offset, limit = _page(page, page_size)
    items, total = await db_client.list_crm_tasks(
        actor.organization_id,
        actor.scope,
        status="open" if overdue else status,
        contact_id=contact_id,
        assigned_user_id=actor.user_id if mine else assigned_user_id,
        due_before=clock.now() if overdue else None,
        offset=offset,
        limit=limit,
    )
    names = await db_client.crm_contact_names(
        actor.organization_id, (t.contact_id for t in items)
    )
    return TaskPage(items=items, total=total, contact_names=names)


@router.post("/tasks", response_model=TaskOut)
async def create_task(
    body: TaskIn, actor: CrmActor = Depends(crm_actor(P.CRM_ACTIVITIES_MANAGE))
):
    if body.assigned_user_id not in (None, actor.user_id) and not actor.can(
        P.CRM_ASSIGNMENTS_MANAGE
    ):
        raise HTTPException(
            status_code=403, detail="Only managers assign tasks to others."
        )
    assigned = body.assigned_user_id
    if assigned is None and actor.scope.assigned_only:
        assigned = actor.user_id
    try:
        return await operations.create_task(
            actor.organization_id,
            _by(actor),
            actor.scope,
            title=body.title,
            contact_id=body.contact_id,
            notes=body.notes,
            due_at=body.due_at,
            assigned_user_id=assigned,
        )
    except CrmError as e:
        raise _http(e)


@router.patch("/tasks/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: int,
    body: TaskPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_ACTIVITIES_MANAGE)),
):
    task = await db_client.get_crm_task(actor.organization_id, task_id, actor.scope)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    changes = body.model_dump(exclude_unset=True)
    if "assigned_user_id" in changes and not actor.can(P.CRM_ASSIGNMENTS_MANAGE):
        raise HTTPException(status_code=403, detail="Only managers reassign tasks.")
    if changes.get(
        "assigned_user_id"
    ) is not None and not await db_client.is_user_member_of_organization(
        changes["assigned_user_id"], actor.organization_id
    ):
        raise HTTPException(
            status_code=400, detail="That person isn't a member of this team."
        )
    if "status" in changes:
        changes["completed_at"] = (
            datetime.now(UTC) if changes["status"] == "done" else None
        )
    updated = await db_client.crm_update(
        type(task), actor.organization_id, task_id, **changes
    )
    if "status" in changes and changes["status"] != task.status and task.contact_id:
        await db_client.add_crm_activity(
            actor.organization_id,
            contact_id=task.contact_id,
            **_by(actor).activity(
                "task", f"Task {changes['status']}: {task.title[:200]}"
            ),
        )
    return updated


# ------------------------------------------------------------------- appointments


@router.get("/appointments", response_model=AppointmentPage)
async def list_appointments(
    starts_after: datetime | None = None,
    starts_before: datetime | None = None,
    status: Literal["booked", "completed", "cancelled", "no_show"] | None = None,
    kind: str | None = Query(default=None, max_length=30),
    staff_id: int | None = None,
    contact_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=200),
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_VIEW)),
):
    offset, limit = _page(page, page_size)
    items, total = await db_client.list_crm_appointments(
        actor.organization_id,
        actor.scope,
        starts_after=starts_after,
        starts_before=starts_before,
        status=status,
        kind=kind,
        staff_id=staff_id,
        contact_id=contact_id,
        offset=offset,
        limit=limit,
    )
    names = await db_client.crm_contact_names(
        actor.organization_id, (a.contact_id for a in items)
    )
    return AppointmentPage(items=items, total=total, contact_names=names)


@router.post("/appointments", response_model=AppointmentOut)
async def create_appointment(
    body: AppointmentIn, actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_MANAGE))
):
    if body.outside_shift and not actor.can(P.CRM_STAFF_MANAGE):
        raise HTTPException(
            status_code=403, detail="Only managers book outside a shift."
        )
    try:
        return await operations.book_appointment(
            actor.organization_id,
            _by(actor),
            actor.scope,
            contact_id=body.contact_id,
            starts_at=body.starts_at,
            ends_at=body.ends_at,
            kind=body.kind,
            title=body.title,
            staff_id=body.staff_id,
            assigned_user_id=body.assigned_user_id,
            location=body.location,
            notes=body.notes,
            require_shift=not body.outside_shift,
        )
    except CrmError as e:
        raise _http(e)


@router.patch("/appointments/{appointment_id}", response_model=AppointmentOut)
async def update_appointment(
    appointment_id: int,
    body: AppointmentPatch,
    actor: CrmActor = Depends(
        crm_actor(P.CRM_APPOINTMENTS_MANAGE, P.CRM_ACTIVITIES_MANAGE)
    ),
):
    changes = body.model_dump(exclude_unset=True)
    if not actor.can(P.CRM_APPOINTMENTS_MANAGE) and set(changes) - {"status", "notes"}:
        # Staff record how a session went; they do not move it.
        raise HTTPException(
            status_code=403, detail="Your role can only record the outcome."
        )
    try:
        return await operations.update_appointment(
            actor.organization_id, _by(actor), appointment_id, actor.scope, changes
        )
    except CrmError as e:
        raise _http(e)


@router.get("/availability", response_model=list[SlotOut])
async def get_availability(
    day: date,
    days: int = Query(default=1, ge=1, le=availability.MAX_DAYS),
    duration_minutes: int = Query(default=60, ge=15, le=480),
    staff_id: list[int] | None = Query(default=None),
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_VIEW)),
):
    slots = await availability.free_slots(
        actor.organization_id,
        first_day=day,
        days=days,
        duration_minutes=duration_minutes,
        staff_ids=staff_id,
    )
    return [SlotOut(**s.__dict__) for s in slots]


# ------------------------------------------------------------------- crm settings


async def _settings_changed(
    actor: CrmActor, request: Request, what: str, **details
) -> None:
    await audit.record(
        audit.CRM_SETTINGS_CHANGED,
        user=actor.user,
        target=what,
        details=details or None,
        request=request,
    )


@router.post("/stages", response_model=StageOut)
async def create_stage(
    body: StageIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    existing = await db_client.crm_list(CrmPipelineStageModel, actor.organization_id)
    key = (
        "".join(c if c.isalnum() else "_" for c in body.name.lower()).strip("_")[:40]
        or "stage"
    )
    keys = {s.key for s in existing}
    base, n = key, 2
    while key in keys:
        key, n = f"{base}_{n}", n + 1
    stage = await db_client.crm_create(
        CrmPipelineStageModel,
        actor.organization_id,
        key=key,
        name=body.name,
        outcome=body.outcome,
        position=body.position if body.position is not None else len(existing),
    )
    await _settings_changed(actor, request, "pipeline stage", name=body.name)
    return stage


@router.patch("/stages/{stage_id}", response_model=StageOut)
async def update_stage(
    stage_id: int,
    body: StageIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    values = body.model_dump(exclude_none=True)
    stage = await db_client.crm_update(
        CrmPipelineStageModel, actor.organization_id, stage_id, **values
    )
    if stage is None:
        raise HTTPException(status_code=404, detail="Stage not found.")
    await _settings_changed(actor, request, "pipeline stage", name=body.name)
    return stage


@router.delete("/stages/{stage_id}", status_code=204)
async def delete_stage(
    stage_id: int,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    # Contacts in it keep their record; their stage becomes empty (ON DELETE SET NULL).
    if not await db_client.crm_delete(
        CrmPipelineStageModel, actor.organization_id, stage_id
    ):
        raise HTTPException(status_code=404, detail="Stage not found.")
    await _settings_changed(actor, request, "pipeline stage deleted", id=stage_id)


@router.post("/sources", response_model=SourceOut)
async def create_source(
    body: SourceIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    try:
        source = await db_client.crm_create(
            CrmLeadSourceModel, actor.organization_id, name=body.name.strip()
        )
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="That source already exists.")
    await _settings_changed(actor, request, "lead source", name=body.name)
    return source


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(
    source_id: int,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    if not await db_client.crm_delete(
        CrmLeadSourceModel, actor.organization_id, source_id
    ):
        raise HTTPException(status_code=404, detail="Source not found.")
    await _settings_changed(actor, request, "lead source deleted", id=source_id)


@router.post("/custom-fields", response_model=CustomFieldOut)
async def create_custom_field(
    body: CustomFieldIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    count = await db_client.count_custom_fields(actor.organization_id, "contact")
    if count >= operations.MAX_CUSTOM_FIELDS:
        raise HTTPException(
            status_code=400,
            detail=f"Up to {operations.MAX_CUSTOM_FIELDS} custom fields.",
        )
    if body.field_type == "select" and not body.options:
        raise HTTPException(status_code=400, detail="A list field needs options.")
    try:
        field = await db_client.crm_create(
            CrmCustomFieldDefinitionModel,
            actor.organization_id,
            object_type="contact",
            position=count,
            **body.model_dump(),
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409, detail="A field with this key already exists."
        )
    await _settings_changed(actor, request, "custom field", key=body.key)
    return field


@router.delete("/custom-fields/{field_id}", status_code=204)
async def delete_custom_field(
    field_id: int,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    # Stored values stay in the contacts' JSON; they stop showing and can't be edited.
    if not await db_client.crm_delete(
        CrmCustomFieldDefinitionModel, actor.organization_id, field_id
    ):
        raise HTTPException(status_code=404, detail="Field not found.")
    await _settings_changed(actor, request, "custom field deleted", id=field_id)


# -------------------------------------------------------------- staff and shifts


async def _check_staff_user(actor: CrmActor, user_id: int | None) -> None:
    if user_id is not None and not await db_client.is_user_member_of_organization(
        user_id, actor.organization_id
    ):
        raise HTTPException(
            status_code=400, detail="That person isn't a member of this team."
        )


@router.get("/staff", response_model=list[StaffOut])
async def list_staff(
    actor: CrmActor = Depends(crm_actor(*ANY_CRM_VIEW, P.CRM_STAFF_MANAGE)),
):
    return await db_client.crm_list(
        CrmStaffModel, actor.organization_id, order_by=(CrmStaffModel.name,)
    )


@router.post("/staff", response_model=StaffOut)
async def create_staff(
    body: StaffIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_STAFF_MANAGE)),
):
    await _check_staff_user(actor, body.user_id)
    try:
        staff = await db_client.crm_create(
            CrmStaffModel, actor.organization_id, **body.model_dump()
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409, detail="That team member already has a staff profile."
        )
    await audit.record(
        audit.CRM_STAFF_CHANGED,
        user=actor.user,
        target=f"staff {staff.id}",
        request=request,
    )
    return staff


@router.patch("/staff/{staff_id}", response_model=StaffOut)
async def update_staff(
    staff_id: int,
    body: StaffPatch,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_STAFF_MANAGE)),
):
    changes = body.model_dump(exclude_unset=True)
    if "user_id" in changes:
        await _check_staff_user(actor, changes["user_id"])
    try:
        staff = await db_client.crm_update(
            CrmStaffModel, actor.organization_id, staff_id, **changes
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409, detail="That team member already has a staff profile."
        )
    if staff is None:
        raise HTTPException(status_code=404, detail="Staff member not found.")
    await audit.record(
        audit.CRM_STAFF_CHANGED,
        user=actor.user,
        target=f"staff {staff_id}",
        request=request,
    )
    return staff


@router.put("/staff/{staff_id}/shifts", response_model=list[ShiftOut])
async def set_shifts(
    staff_id: int,
    body: list[ShiftIn],
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_STAFF_MANAGE)),
):
    if await db_client.crm_get(CrmStaffModel, actor.organization_id, staff_id) is None:
        raise HTTPException(status_code=404, detail="Staff member not found.")
    if len(body) > 50:
        raise HTTPException(status_code=400, detail="Up to 50 shifts a week.")
    for shift in body:
        if shift.start_time >= shift.end_time:
            raise HTTPException(
                status_code=400,
                detail="A shift must end after it starts, on the same day.",
            )
    by_day: dict[int, list[ShiftIn]] = {}
    for shift in body:
        by_day.setdefault(shift.weekday, []).append(shift)
    for shifts in by_day.values():
        shifts.sort(key=lambda s: s.start_time)
        for a, b in zip(shifts, shifts[1:]):
            if b.start_time < a.end_time:
                raise HTTPException(
                    status_code=400, detail="Two shifts on the same day overlap."
                )
    rows = await db_client.replace_staff_shifts(
        actor.organization_id, staff_id, [s.model_dump() for s in body]
    )
    await audit.record(
        audit.CRM_STAFF_CHANGED,
        user=actor.user,
        target=f"staff {staff_id} shifts",
        request=request,
    )
    return rows


@router.post("/staff/{staff_id}/time-off", response_model=TimeOffOut)
async def add_time_off(
    staff_id: int,
    body: TimeOffIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_STAFF_MANAGE)),
):
    if await db_client.crm_get(CrmStaffModel, actor.organization_id, staff_id) is None:
        raise HTTPException(status_code=404, detail="Staff member not found.")
    if body.ends_at <= body.starts_at:
        raise HTTPException(status_code=400, detail="Leave must end after it starts.")
    return await db_client.crm_create(
        CrmStaffTimeOffModel,
        actor.organization_id,
        staff_id=staff_id,
        **body.model_dump(),
    )


@router.delete("/staff/{staff_id}/time-off/{time_off_id}", status_code=204)
async def delete_time_off(
    staff_id: int,
    time_off_id: int,
    actor: CrmActor = Depends(crm_actor(P.CRM_STAFF_MANAGE)),
):
    if not await db_client.crm_delete(
        CrmStaffTimeOffModel, actor.organization_id, time_off_id
    ):
        raise HTTPException(status_code=404, detail="Not found.")


@router.get("/staff/schedule", response_model=ScheduleOut)
async def get_schedule(
    week_start: date,
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_VIEW, P.CRM_STAFF_MANAGE)),
):
    """A week: who works when, who is on leave, and what is booked."""
    tz = await availability.organization_tz(actor.organization_id)
    start = datetime.combine(week_start, time.min, tzinfo=tz)
    end = start + timedelta(days=7)
    staff = await db_client.crm_list(
        CrmStaffModel, actor.organization_id, order_by=(CrmStaffModel.name,)
    )
    shifts, time_off = await db_client.staff_schedule(
        actor.organization_id, [s.id for s in staff], start, end
    )
    appointments, _ = await db_client.list_crm_appointments(
        actor.organization_id,
        actor.scope,
        starts_after=start,
        starts_before=end,
        limit=500,
    )
    names = await db_client.crm_contact_names(
        actor.organization_id, (a.contact_id for a in appointments)
    )
    return ScheduleOut(
        staff=staff,
        shifts=shifts,
        time_off=time_off,
        appointments=appointments,
        contact_names=names,
        timezone=str(tz),
    )


# ---------------------------------------------------------------------- templates


@router.get("/templates", response_model=list[TemplateOut])
async def list_templates(
    actor: CrmActor = Depends(crm_actor(*ANY_CRM_VIEW, P.CRM_SETTINGS_MANAGE)),
):
    return await _templates_out(actor.organization_id)


@router.post("/templates/{template_key}/install", response_model=InstallOut)
async def install_template(
    template_key: str,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    template = templates.manifest(template_key)
    if template is None:
        raise HTTPException(status_code=404, detail="Template not found.")
    current = await db_client.get_business_workspace(
        actor.organization_id, actor.business_id
    )
    if current.template_key and current.template_key != template_key:
        raise HTTPException(
            status_code=409,
            detail="This business already uses another template. Create a new business for it.",
        )
    result = await templates.install(actor.organization_id, template_key, actor.user_id)
    await db_client.update_business_workspace(
        actor.organization_id, actor.business_id, template_key=template_key
    )
    await audit.record(
        audit.CRM_TEMPLATE_INSTALLED,
        user=actor.user,
        target=template_key,
        details={"version": template.version, **result["added"]},
        request=request,
    )
    return InstallOut(
        template=_template_out(template, template.version), added=result["added"]
    )


# ---------------------------------------------------------------------------- gym


async def _require_gym(actor: CrmActor) -> None:
    if "gym_memberships" not in await templates.installed_modules(
        actor.organization_id
    ):
        raise HTTPException(
            status_code=404, detail="Install the Gym template to use this."
        )


def _membership_out(m: GymMembershipModel, actor: CrmActor) -> MembershipOut:
    today = clock.today(BUSINESS_TZ)
    out = MembershipOut.model_validate(m)
    out.expired = m.ends_on < today
    out.days_left = max((m.ends_on - today).days, 0)
    if not actor.can(P.CRM_PAYMENTS_VIEW):
        out.price = None
        out.payment_status = None
    return out


def _plan_out(plan: GymPlanModel, actor: CrmActor) -> PlanOut:
    out = PlanOut.model_validate(plan)
    if not actor.can(P.CRM_PAYMENTS_VIEW):
        out.price = None
    return out


@router.get("/gym/dashboard", response_model=GymDashboardOut)
async def gym_dashboard(
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW, P.CRM_LEADS_VIEW)),
):
    await _require_gym(actor)
    return await db_client.gym_dashboard_counts(actor.organization_id, actor.scope)


@router.get("/gym/plans", response_model=list[PlanOut])
async def list_plans(actor: CrmActor = Depends(crm_actor(*ANY_CRM_VIEW))):
    await _require_gym(actor)
    plans = await db_client.crm_list(
        GymPlanModel, actor.organization_id, order_by=(GymPlanModel.duration_days,)
    )
    return [_plan_out(p, actor) for p in plans]


@router.post("/gym/plans", response_model=PlanOut)
async def create_plan(
    body: PlanIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    await _require_gym(actor)
    try:
        plan = await db_client.crm_create(
            GymPlanModel, actor.organization_id, **body.model_dump()
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409, detail="A plan with this name already exists."
        )
    await _settings_changed(actor, request, "gym plan", name=body.name)
    return _plan_out(plan, actor)


@router.patch("/gym/plans/{plan_id}", response_model=PlanOut)
async def update_plan(
    plan_id: int,
    body: PlanPatch,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    await _require_gym(actor)
    try:
        plan = await db_client.crm_update(
            GymPlanModel,
            actor.organization_id,
            plan_id,
            **body.model_dump(exclude_unset=True),
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409, detail="A plan with this name already exists."
        )
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found.")
    await _settings_changed(actor, request, "gym plan", id=plan_id)
    return _plan_out(plan, actor)


@router.get("/gym/memberships", response_model=MembershipPage)
async def list_memberships(
    contact_id: int | None = None,
    status: Literal["active", "frozen", "cancelled"] | None = None,
    expiring_within_days: int | None = Query(default=None, ge=0, le=365),
    expired: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW)),
):
    await _require_gym(actor)
    offset, limit = _page(page, page_size)
    items, total = await db_client.list_gym_memberships(
        actor.organization_id,
        actor.scope,
        contact_id=contact_id,
        status=status,
        expiring_within_days=expiring_within_days,
        expired=expired,
        offset=offset,
        limit=limit,
    )
    names = await db_client.crm_contact_names(
        actor.organization_id, (m.contact_id for m in items)
    )
    return MembershipPage(
        items=[_membership_out(m, actor) for m in items],
        total=total,
        contact_names=names,
    )


@router.post("/gym/memberships", response_model=MembershipOut)
async def create_membership(
    body: MembershipIn, actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE))
):
    await _require_gym(actor)
    if (body.price is not None or body.payment_status != "unpaid") and not actor.can(
        P.CRM_PAYMENTS_VIEW
    ):
        raise HTTPException(
            status_code=403, detail="Your role can't set payment details."
        )
    contact = await db_client.get_crm_contact(
        actor.organization_id, body.contact_id, actor.scope
    )
    if contact is None:
        raise HTTPException(status_code=404, detail="Contact not found.")
    plan = None
    if body.plan_id is not None:
        plan = await db_client.crm_get(
            GymPlanModel, actor.organization_id, body.plan_id
        )
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found.")
    ends_on = body.ends_on or (
        body.starts_on + timedelta(days=plan.duration_days - 1) if plan else None
    )
    if ends_on is None:
        raise HTTPException(status_code=400, detail="Give an end date or pick a plan.")
    if ends_on < body.starts_on:
        raise HTTPException(
            status_code=400, detail="The membership must end after it starts."
        )
    membership = await db_client.gym_create_membership(
        actor.organization_id,
        contact_id=body.contact_id,
        plan_id=body.plan_id,
        starts_on=body.starts_on,
        ends_on=ends_on,
        price=body.price if body.price is not None else (plan.price if plan else None),
        payment_status=body.payment_status,
        notes=body.notes,
        user_id=actor.user_id,
    )
    changes = {"lifecycle": "customer"} if contact.lifecycle != "customer" else {}
    try:
        await operations.update_contact(
            actor.organization_id, _by(actor), contact.id, actor.scope, changes
        )
    except CrmError:
        pass
    await db_client.add_crm_activity(
        actor.organization_id,
        contact_id=contact.id,
        **_by(actor).activity(
            "membership",
            f"Membership {plan.name if plan else ''} from {body.starts_on} to {ends_on}".replace(
                "  ", " "
            ),
        ),
    )
    return _membership_out(membership, actor)


@router.patch("/gym/memberships/{membership_id}", response_model=MembershipOut)
async def update_membership(
    membership_id: int,
    body: MembershipPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_gym(actor)
    changes = body.model_dump(exclude_unset=True)
    if {"price", "payment_status"} & set(changes) and not actor.can(
        P.CRM_PAYMENTS_VIEW
    ):
        raise HTTPException(
            status_code=403, detail="Your role can't set payment details."
        )
    current = await db_client.crm_get(
        GymMembershipModel, actor.organization_id, membership_id
    )
    if (
        current is None
        or await db_client.get_crm_contact(
            actor.organization_id, current.contact_id, actor.scope
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Membership not found.")
    if "ends_on" in changes and changes["ends_on"] < current.starts_on:
        raise HTTPException(
            status_code=400, detail="The membership must end after it starts."
        )
    membership = await db_client.crm_update(
        GymMembershipModel, actor.organization_id, membership_id, **changes
    )
    summary = ", ".join(
        f"{k} {v}" for k, v in changes.items() if k not in ("price", "notes")
    )
    if summary:
        await db_client.add_crm_activity(
            actor.organization_id,
            contact_id=current.contact_id,
            **_by(actor).activity("membership", f"Membership updated: {summary}"),
        )
    return _membership_out(membership, actor)


@router.get("/gym/attendance", response_model=AttendancePage)
async def list_attendance(
    day: date | None = None,
    contact_id: int | None = None,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW)),
):
    await _require_gym(actor)
    tz = await availability.organization_tz(actor.organization_id)
    start = datetime.combine(day or clock.today(tz), time.min, tzinfo=tz)
    conditions = [
        GymAttendanceModel.checked_in_at >= start,
        GymAttendanceModel.checked_in_at < start + timedelta(days=1),
    ]
    if contact_id is not None:
        conditions = [GymAttendanceModel.contact_id == contact_id]
    rows = await db_client.crm_list(
        GymAttendanceModel,
        actor.organization_id,
        *conditions,
        order_by=(GymAttendanceModel.checked_in_at.desc(),),
        limit=500,
    )
    if actor.scope.assigned_only:
        visible, _ = await db_client.list_crm_contacts(
            actor.organization_id, actor.scope, limit=10000
        )
        allowed = {c.id for c in visible}
        rows = [r for r in rows if r.contact_id in allowed]
    names = await db_client.crm_contact_names(
        actor.organization_id, (r.contact_id for r in rows)
    )
    return AttendancePage(items=rows, contact_names=names)


@router.post("/gym/attendance", response_model=AttendanceOut)
async def check_in(
    body: AttendanceIn, actor: CrmActor = Depends(crm_actor(P.CRM_ACTIVITIES_MANAGE))
):
    await _require_gym(actor)
    if (
        await db_client.get_crm_contact(
            actor.organization_id, body.contact_id, actor.scope
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Contact not found.")
    if (
        body.staff_id is not None
        and await db_client.crm_get(CrmStaffModel, actor.organization_id, body.staff_id)
        is None
    ):
        raise HTTPException(status_code=404, detail="Staff member not found.")
    tz = await availability.organization_tz(actor.organization_id)
    try:
        return await db_client.gym_check_in(
            actor.organization_id,
            body.contact_id,
            today=clock.today(tz),
            staff_id=body.staff_id,
            user_id=actor.user_id,
        )
    except GymConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
