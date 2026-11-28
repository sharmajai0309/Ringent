"""Gym CRM: members, memberships (renewal, extension, cancellation, history), freezes,
attendance, trainers, sessions and bookings, the gym's own payments, and the dashboard.

All of it runs inside the business named by ``X-Business-Id`` and needs the Gym template
installed in that business. Plans, check-in and the first membership routes live in
``routes/crm.py``. Payment amounts are what members pay the gym; they are shown only to
roles with ``crm.payments.view`` and never touch Ringent's own billing.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from api.services import clock
from api.db import db_client
from api.db.crm_models import CrmStaffModel, GymPlanModel
from api.db.gym_client import GymConflict, GymNotFound
from api.routes.crm import _by, _http, _require_gym
from api.services.auth.permissions import ROLE_TRAINER
from api.services.auth.permissions import Permission as P
from api.services.crm import availability, operations
from api.services.crm.access import CrmActor, crm_actor
from api.services.crm.operations import CrmError
from api.services.gym import rules
from api.services.security import audit

router = APIRouter(prefix="/crm/gym", tags=["gym"])

VIEW = (P.CRM_CONTACTS_VIEW, P.CRM_LEADS_VIEW)
Freeze = Literal["requested", "approved", "rejected", "ended", "cancelled"]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


async def _today(actor: CrmActor) -> date:
    tz = await availability.organization_tz(actor.organization_id)
    return clock.today(tz)


async def _policy(actor: CrmActor) -> rules.FreezePolicy:
    business = await db_client.get_business_workspace(
        actor.organization_id, actor.business_id
    )
    return rules.FreezePolicy.from_settings(business.settings if business else None)


def _guard(error: Exception) -> HTTPException:
    if isinstance(error, GymNotFound):
        return HTTPException(status_code=404, detail=str(error))
    return HTTPException(status_code=409, detail=str(error))


def _amt(value) -> str:
    """Money leaves the API as an exact two-place string, never a float."""
    return f"{Decimal(str(value or 0)):.2f}"


def _need_money(actor: CrmActor) -> None:
    if not actor.can(P.CRM_PAYMENTS_VIEW):
        raise HTTPException(
            status_code=403, detail="Your role can't see or set payment details."
        )


def _state(m, today: date, on_hold: bool) -> str:
    return rules.membership_state(
        status=m.status,
        starts_on=m.starts_on,
        ends_on=m.ends_on,
        today=today,
        on_hold=on_hold,
    )


# ------------------------------------------------------------------------ members


class MemberRow(BaseModel):
    contact_id: int
    name: str | None
    phone: str | None
    email: str | None
    member_code: str | None
    joined_on: date | None
    trainer_id: int | None
    trainer_name: str | None
    plan_name: str | None
    membership_id: int | None
    starts_on: date | None
    ends_on: date | None
    state: str
    days_left: int | None
    payment_status: str | None = None


class MemberPage(BaseModel):
    items: list[MemberRow]
    total: int
    page: int
    page_size: int


def _member_row(r: dict, today: date, money: bool) -> MemberRow:
    state = "no_membership"
    days_left = None
    if r["membership_id"] is not None:
        state = rules.membership_state(
            status=r["membership_status"],
            starts_on=r["starts_on"],
            ends_on=r["ends_on"],
            today=today,
            on_hold=bool(r["on_hold"]),
        )
        days_left = max((r["ends_on"] - today).days, 0)
    return MemberRow(
        contact_id=r["contact_id"],
        name=r["name"],
        phone=r["phone"],
        email=r["email"],
        member_code=r["member_code"],
        joined_on=r["joined_on"],
        trainer_id=r["assigned_trainer_id"],
        trainer_name=r["trainer_name"],
        plan_name=r["plan_name"],
        membership_id=r["membership_id"],
        starts_on=r["starts_on"],
        ends_on=r["ends_on"],
        state=state,
        days_left=days_left,
        payment_status=r["payment_status"] if money else None,
    )


@router.get("/members", response_model=MemberPage)
async def list_members(
    q: str | None = Query(default=None, max_length=100),
    state: Literal[
        "active",
        "expiring_soon",
        "expired",
        "on_hold",
        "upcoming",
        "cancelled",
        "no_membership",
    ]
    | None = None,
    trainer_id: int | None = None,
    sort: Literal["name", "joined", "expiry", "code"] = "name",
    descending: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_gym(actor)
    today = await _today(actor)
    rows, total = await db_client.gym_list_members(
        actor.organization_id,
        actor.scope,
        today=today,
        q=q,
        state=state,
        trainer_id=trainer_id,
        sort=sort,
        descending=descending,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    money = actor.can(P.CRM_PAYMENTS_VIEW)
    return MemberPage(
        items=[_member_row(r, today, money) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(min_length=5, max_length=40)
    email: str | None = Field(default=None, max_length=320)
    address: str | None = Field(default=None, max_length=400)
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, max_length=40)
    joined_on: date | None = None
    assigned_trainer_id: int | None = None
    notes: str | None = Field(default=None, max_length=2000)
    # Optional: start the first membership in the same step.
    plan_id: int | None = None
    starts_on: date | None = None


class MemberPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    phone: str | None = Field(default=None, min_length=5, max_length=40)
    email: str | None = Field(default=None, max_length=320)
    address: str | None = Field(default=None, max_length=400)
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, max_length=40)
    joined_on: date | None = None
    assigned_trainer_id: int | None = None
    notes: str | None = Field(default=None, max_length=2000)


async def _check_trainer(actor: CrmActor, trainer_id: int | None) -> None:
    if trainer_id is not None and (
        await db_client.crm_get(CrmStaffModel, actor.organization_id, trainer_id)
        is None
    ):
        raise HTTPException(status_code=404, detail="Trainer not found.")


@router.post("/members", status_code=201)
async def create_member(
    body: MemberIn, actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE))
):
    await _require_gym(actor)
    await _check_trainer(actor, body.assigned_trainer_id)
    plan = None
    if body.plan_id is not None:
        plan = await db_client.crm_get(
            GymPlanModel, actor.organization_id, body.plan_id
        )
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found.")
    assigned = actor.user_id if actor.scope.assigned_only else None
    try:
        contact = await operations.create_contact(
            actor.organization_id,
            _by(actor),
            name=body.name,
            phone=body.phone,
            email=body.email,
            lifecycle="customer",
            assigned_user_id=assigned,
        )
    except CrmError as e:
        raise _http(e)
    joined = body.joined_on or body.starts_on or await _today(actor)
    profile = await db_client.gym_ensure_profile(
        actor.organization_id,
        contact.id,
        address=body.address,
        emergency_contact_name=body.emergency_contact_name,
        emergency_contact_phone=body.emergency_contact_phone,
        joined_on=joined,
        assigned_trainer_id=body.assigned_trainer_id,
        notes=body.notes,
    )
    membership_id = None
    if plan is not None:
        starts_on = body.starts_on or joined
        try:
            membership = await db_client.gym_create_membership(
                actor.organization_id,
                contact_id=contact.id,
                plan_id=plan.id,
                starts_on=starts_on,
                ends_on=rules.plan_end_date(starts_on, plan.duration_days),
                price=plan.price,
                user_id=actor.user_id,
            )
        except GymConflict as e:
            raise _guard(e)
        membership_id = membership.id
    return {
        "contact_id": contact.id,
        "member_code": profile.member_code,
        "membership_id": membership_id,
    }


class ConvertIn(BaseModel):
    plan_id: int
    starts_on: date | None = None
    assigned_trainer_id: int | None = None
    assigned_user_id: int | None = None
    address: str | None = Field(default=None, max_length=400)
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


@router.post("/members/{contact_id}/convert")
async def convert_lead_to_member(
    contact_id: int,
    body: ConvertIn,
    http_request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    """Turn an existing lead into a member by registering a membership: the same contact (source, notes
    and call history stay), a member profile and the first membership. It does not record a payment, so the
    membership starts unpaid until one is added. Repeating the request changes nothing and returns the
    membership already created."""
    await _require_gym(actor)
    contact = await db_client.get_crm_contact(
        actor.organization_id, contact_id, actor.scope
    )
    if contact is None:
        raise HTTPException(status_code=404, detail="Contact not found.")
    plan = await db_client.crm_get(GymPlanModel, actor.organization_id, body.plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found.")
    if not plan.active:
        raise HTTPException(status_code=409, detail="This plan is not on sale.")
    if not (contact.name or "").strip() or not contact.phone_normalized:
        raise HTTPException(
            status_code=400, detail="A member needs a name and a phone number."
        )
    await _check_trainer(actor, body.assigned_trainer_id)
    if body.assigned_user_id is not None and not actor.can(P.CRM_ASSIGNMENTS_MANAGE):
        raise HTTPException(
            status_code=403, detail="You cannot assign this customer to someone."
        )
    today = await _today(actor)
    core = await db_client.gym_member_core(actor.organization_id, contact_id, today)
    existing = [
        m
        for m, _name, _hold in (core or {}).get("memberships", [])
        if m.status != "cancelled"
    ]
    if existing:
        return {
            "contact_id": contact_id,
            "membership_id": existing[0].id,
            "already_member": True,
        }
    starts_on = body.starts_on or today
    profile = await db_client.gym_ensure_profile(
        actor.organization_id,
        contact_id,
        address=body.address,
        emergency_contact_name=body.emergency_contact_name,
        emergency_contact_phone=body.emergency_contact_phone,
        joined_on=starts_on,
        assigned_trainer_id=body.assigned_trainer_id,
        notes=body.notes,
    )
    try:
        membership = await db_client.gym_create_membership(
            actor.organization_id,
            contact_id=contact_id,
            plan_id=plan.id,
            starts_on=starts_on,
            ends_on=rules.plan_end_date(starts_on, plan.duration_days),
            price=plan.price,
            user_id=actor.user_id,
        )
    except GymConflict as e:
        raise _guard(e)
    changes = {"lifecycle": "customer"}
    if body.assigned_user_id is not None:
        changes["assigned_user_id"] = body.assigned_user_id
    try:
        await operations.update_contact(
            actor.organization_id, _by(actor), contact_id, actor.scope, changes
        )
    except CrmError as e:
        raise _http(e)
    await audit.record(
        "crm.lead_converted",
        user=actor.user,
        target=f"contact {contact_id}",
        details={"membership_id": membership.id, "plan_id": plan.id},
        request=http_request,
    )
    return {
        "contact_id": contact_id,
        "member_code": profile.member_code,
        "membership_id": membership.id,
        "already_member": False,
    }


class PaymentOut(_Out):
    id: int
    contact_id: int
    membership_id: int | None
    kind: str
    amount: Decimal
    method: str
    paid_on: date
    reference: str | None
    notes: str | None


class EventOut(_Out):
    id: int
    kind: str
    summary: str
    created_at: datetime
    actor_user_id: int | None


class FreezeOut(_Out):
    id: int
    membership_id: int
    starts_on: date
    ends_on: date
    days: int
    reason: str | None
    status: str
    extended_days: int


class MembershipCard(BaseModel):
    id: int
    plan_id: int | None
    plan_name: str | None
    starts_on: date
    ends_on: date
    original_ends_on: date | None
    state: str
    days_left: int
    on_hold: bool
    renewed_from_id: int | None
    price: Decimal | None = None
    discount: Decimal | None = None
    paid: Decimal | None = None
    due: Decimal | None = None
    payment_status: str | None = None
    notes: str | None


@router.get("/members/export")
async def export_members(
    request: Request, actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE))
):
    await _require_gym(actor)
    today = await _today(actor)
    rows, _ = await db_client.gym_list_members(
        actor.organization_id, actor.scope, today=today, limit=5000, offset=0
    )

    def safe(value) -> str:
        text = "" if value is None else str(value)
        # A cell that starts like a formula would run in a spreadsheet.
        return "'" + text if text[:1] in ("=", "+", "-", "@") else text

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Member ID",
            "Name",
            "Phone",
            "Email",
            "Joined",
            "Trainer",
            "Plan",
            "Status",
            "Expires",
        ]
    )
    for r in rows:
        m = _member_row(r, today, False)
        writer.writerow(
            [
                safe(x)
                for x in (
                    m.member_code,
                    m.name,
                    m.phone,
                    m.email,
                    m.joined_on,
                    m.trainer_name,
                    m.plan_name,
                    m.state,
                    m.ends_on,
                )
            ]
        )
    await audit.record(
        audit.CRM_CONTACTS_EXPORTED,
        user=actor.user,
        details={"rows": len(rows), "kind": "gym_members"},
        request=request,
    )
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="members.csv"'},
    )


class BulkIn(BaseModel):
    contact_ids: list[int] = Field(min_length=1, max_length=200)
    action: Literal["assign_trainer"]
    trainer_id: int | None = None
    confirm: bool = False


@router.post("/members/bulk")
async def bulk_members(
    body: BulkIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_ASSIGNMENTS_MANAGE)),
):
    await _require_gym(actor)
    if not body.confirm:
        raise HTTPException(
            status_code=400, detail="Confirm the bulk change by sending confirm=true."
        )
    await _check_trainer(actor, body.trainer_id)
    try:
        changed = await db_client.gym_bulk_assign_trainer(
            actor.organization_id, body.contact_ids, body.trainer_id, actor.scope
        )
    except GymConflict as e:
        raise _guard(e)
    await audit.record(
        audit.CRM_RECORD_ASSIGNED,
        user=actor.user,
        details={"members": changed, "trainer_id": body.trainer_id},
        request=request,
    )
    return {"changed": changed}


@router.get("/members/{contact_id}")
async def member_detail(contact_id: int, actor: CrmActor = Depends(crm_actor(*VIEW))):
    await _require_gym(actor)
    if (
        await db_client.get_crm_contact(actor.organization_id, contact_id, actor.scope)
        is None
    ):
        raise HTTPException(status_code=404, detail="Member not found.")
    today = await _today(actor)
    core = await db_client.gym_member_core(actor.organization_id, contact_id, today)
    if core is None:
        raise HTTPException(status_code=404, detail="Member not found.")
    money = actor.can(P.CRM_PAYMENTS_VIEW)
    policy = await _policy(actor)
    contact, profile, trainer = core["contact"], core["profile"], core["trainer"]
    cards: list[MembershipCard] = []
    for m, plan_name, on_hold in core["memberships"]:
        card = MembershipCard(
            id=m.id,
            plan_id=m.plan_id,
            plan_name=plan_name,
            starts_on=m.starts_on,
            ends_on=m.ends_on,
            original_ends_on=m.original_ends_on,
            state=_state(m, today, on_hold),
            days_left=max((m.ends_on - today).days, 0),
            on_hold=on_hold,
            renewed_from_id=m.renewed_from_id,
            notes=m.notes,
        )
        if money:
            paid = sum(
                (
                    p.amount if p.kind != "refund" else -p.amount
                    for p in core["payments"]
                    if p.membership_id == m.id
                ),
                Decimal(0),
            )
            owed = max(
                (m.price or Decimal(0)) - (m.discount or Decimal(0)) - paid, Decimal(0)
            )
            card.price, card.discount, card.paid, card.due = (
                m.price,
                m.discount,
                paid,
                owed,
            )
            card.payment_status = m.payment_status
        cards.append(card)
    current = next((c for c in cards if c.state != "cancelled"), None)
    freeze = None
    if current is not None:
        freeze = await db_client.gym_freeze_summary(
            actor.organization_id, current.id, policy
        )
    # A trainer gets what a session needs (name, phone, membership, attendance, notes), not the
    # member's home address, email or emergency contacts.
    private = actor.role == ROLE_TRAINER
    return {
        "contact_id": contact.id,
        "name": contact.name,
        "phone": contact.phone,
        "email": None if private else contact.email,
        "lifecycle": contact.lifecycle,
        "member_code": profile.member_code if profile else None,
        "joined_on": profile.joined_on if profile else None,
        "address": profile.address if profile and not private else None,
        "emergency_contact_name": profile.emergency_contact_name
        if profile and not private
        else None,
        "emergency_contact_phone": profile.emergency_contact_phone
        if profile and not private
        else None,
        "notes": profile.notes if profile else None,
        "trainer": {"id": trainer.id, "name": trainer.name} if trainer else None,
        "memberships": cards,
        "current_membership_id": current.id if current else None,
        "freeze_allowance": freeze,
        "attendance": {
            "visits_last_30_days": core["visits_30d"],
            "visits_total": core["visits_total"],
            "last_visit": core["last_visit"],
            "absences": core["absences"],
        },
        "payments": [PaymentOut.model_validate(p) for p in core["payments"]]
        if money
        else None,
        "appointments": [
            {"id": a.id, "kind": a.kind, "starts_at": a.starts_at, "status": a.status}
            for a in core["appointments"]
        ],
        "follow_ups": [
            {"id": t.id, "title": t.title, "due_at": t.due_at, "status": t.status}
            for t in core["tasks"]
        ],
    }


@router.patch("/members/{contact_id}")
async def update_member(
    contact_id: int,
    body: MemberPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_gym(actor)
    changes = body.model_dump(exclude_unset=True)
    if (
        await db_client.get_crm_contact(actor.organization_id, contact_id, actor.scope)
        is None
    ):
        raise HTTPException(status_code=404, detail="Member not found.")
    if "assigned_trainer_id" in changes:
        await _check_trainer(actor, changes["assigned_trainer_id"])
    contact_changes = {
        k: changes.pop(k) for k in ("name", "phone", "email") if k in changes
    }
    if contact_changes:
        try:
            await operations.update_contact(
                actor.organization_id,
                _by(actor),
                contact_id,
                actor.scope,
                contact_changes,
            )
        except CrmError as e:
            raise _http(e)
    profile = await db_client.gym_ensure_profile(
        actor.organization_id, contact_id, **changes
    )
    return {"contact_id": contact_id, "member_code": profile.member_code}


# ------------------------------------------------------------------------ memberships


@router.get("/memberships/{membership_id}")
async def membership_detail(
    membership_id: int, actor: CrmActor = Depends(crm_actor(*VIEW))
):
    await _require_gym(actor)
    try:
        detail = await db_client.gym_membership_detail(
            actor.organization_id, membership_id
        )
    except GymNotFound as e:
        raise _guard(e)
    m = detail["membership"]
    if (
        await db_client.get_crm_contact(
            actor.organization_id, m.contact_id, actor.scope
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Membership not found.")
    today = await _today(actor)
    policy = await _policy(actor)
    on_hold = any(
        f.status == "approved" and f.starts_on <= today <= f.ends_on
        for f in detail["freezes"]
    )
    out = {
        "id": m.id,
        "contact_id": m.contact_id,
        "plan": {"id": detail["plan"].id, "name": detail["plan"].name}
        if detail["plan"]
        else None,
        "starts_on": m.starts_on,
        "ends_on": m.ends_on,
        "original_ends_on": m.original_ends_on,
        "state": _state(m, today, on_hold),
        "status": m.status,
        "cancel_reason": m.cancel_reason,
        "renewed_from_id": m.renewed_from_id,
        "notes": m.notes,
        "freezes": [FreezeOut.model_validate(f) for f in detail["freezes"]],
        "freeze_allowance": await db_client.gym_freeze_summary(
            actor.organization_id, m.id, policy
        ),
        # A payment event's summary carries the amount, so it is left out for roles without payment access.
        "history": [
            EventOut.model_validate(e)
            for e in detail["events"]
            if e.kind != "payment" or actor.can(P.CRM_PAYMENTS_VIEW)
        ],
    }
    if actor.can(P.CRM_PAYMENTS_VIEW):
        owed = max(
            (m.price or Decimal(0)) - (m.discount or Decimal(0)) - detail["paid"],
            Decimal(0),
        )
        out |= {
            "price": _amt(m.price) if m.price is not None else None,
            "discount": _amt(m.discount),
            "paid": _amt(detail["paid"]),
            "due": _amt(owed),
            "payment_status": m.payment_status,
        }
    return out


class RenewIn(BaseModel):
    plan_id: int | None = None
    starts_on: date | None = None
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    discount: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    notes: str | None = Field(default=None, max_length=2000)


@router.post("/memberships/{membership_id}/renew", status_code=201)
async def renew_membership(
    membership_id: int,
    body: RenewIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_gym(actor)
    if (body.price is not None or body.discount) and not actor.can(P.CRM_PAYMENTS_VIEW):
        raise HTTPException(
            status_code=403, detail="Your role can't set payment details."
        )
    old = await db_client.gym_get_membership(actor.organization_id, membership_id)
    if (
        old is None
        or await db_client.get_crm_contact(
            actor.organization_id, old.contact_id, actor.scope
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Membership not found.")
    plan_id = body.plan_id or old.plan_id
    plan = (
        await db_client.crm_get(GymPlanModel, actor.organization_id, plan_id)
        if plan_id
        else None
    )
    if plan is None:
        raise HTTPException(status_code=400, detail="Pick a plan to renew into.")
    today = await _today(actor)
    starts_on = body.starts_on or (
        old.ends_on + timedelta(days=1) if old.ends_on >= today else today
    )
    try:
        new = await db_client.gym_create_membership(
            actor.organization_id,
            contact_id=old.contact_id,
            plan_id=plan.id,
            starts_on=starts_on,
            ends_on=rules.plan_end_date(starts_on, plan.duration_days),
            price=body.price if body.price is not None else plan.price,
            discount=body.discount,
            notes=body.notes,
            user_id=actor.user_id,
            renewed_from_id=old.id,
            assigned_staff_id=old.assigned_staff_id,
        )
    except GymConflict as e:
        raise _guard(e)
    return {"membership_id": new.id, "starts_on": new.starts_on, "ends_on": new.ends_on}


class ExtendIn(BaseModel):
    days: int = Field(ge=1, le=366)
    reason: str | None = Field(default=None, max_length=300)


@router.post("/memberships/{membership_id}/extend")
async def extend_membership(
    membership_id: int,
    body: ExtendIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    await _require_gym(actor)
    await _owned_membership(actor, membership_id)
    try:
        m = await db_client.gym_extend_membership(
            actor.organization_id, membership_id, body.days, body.reason, actor.user_id
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return {"membership_id": m.id, "ends_on": m.ends_on}


class CancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


@router.post("/memberships/{membership_id}/cancel")
async def cancel_membership(
    membership_id: int,
    body: CancelIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    await _require_gym(actor)
    await _owned_membership(actor, membership_id)
    try:
        m = await db_client.gym_cancel_membership(
            actor.organization_id, membership_id, body.reason, actor.user_id
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return {"membership_id": m.id, "status": m.status}


async def _owned_membership(actor: CrmActor, membership_id: int):
    m = await db_client.gym_get_membership(actor.organization_id, membership_id)
    if (
        m is None
        or await db_client.get_crm_contact(
            actor.organization_id, m.contact_id, actor.scope
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Membership not found.")
    return m


# ------------------------------------------------------------------------ freeze / hold


class PolicyIn(BaseModel):
    allowance_days: int = Field(ge=0, le=365)
    min_days: int = Field(default=1, ge=1, le=365)
    max_days_per_freeze: int | None = Field(default=None, ge=1, le=365)
    requires_approval: bool = True
    extend_expiry: bool = True


@router.get("/freeze-policy")
async def get_freeze_policy(actor: CrmActor = Depends(crm_actor(*VIEW))):
    await _require_gym(actor)
    return (await _policy(actor)).as_dict()


@router.put("/freeze-policy")
async def set_freeze_policy(
    body: PolicyIn,
    request: Request,
    actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE)),
):
    await _require_gym(actor)
    business = await db_client.get_business_workspace(
        actor.organization_id, actor.business_id
    )
    settings = dict(business.settings or {})
    settings["freeze_policy"] = body.model_dump()
    await db_client.update_business_workspace(
        actor.organization_id, actor.business_id, settings=settings
    )
    await audit.record(
        audit.CRM_SETTINGS_CHANGED,
        user=actor.user,
        target="gym freeze policy",
        details=body.model_dump(),
        request=request,
    )
    return rules.FreezePolicy.from_settings(settings).as_dict()


class FreezeIn(BaseModel):
    starts_on: date
    ends_on: date
    reason: str | None = Field(default=None, max_length=300)
    approve_now: bool = False


@router.get("/memberships/{membership_id}/freezes")
async def membership_freezes(
    membership_id: int, actor: CrmActor = Depends(crm_actor(*VIEW))
):
    await _require_gym(actor)
    await _owned_membership(actor, membership_id)
    freezes = await db_client.gym_list_freezes(
        actor.organization_id, membership_id=membership_id
    )
    return {
        "allowance": await db_client.gym_freeze_summary(
            actor.organization_id, membership_id, await _policy(actor)
        ),
        "freezes": [FreezeOut.model_validate(f) for f, _name, _cid in freezes],
    }


@router.post("/memberships/{membership_id}/freezes", status_code=201)
async def request_freeze(
    membership_id: int,
    body: FreezeIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE)),
):
    await _require_gym(actor)
    await _owned_membership(actor, membership_id)
    policy = await _policy(actor)
    approve = not policy.requires_approval or (
        body.approve_now and actor.can(P.CRM_SETTINGS_MANAGE)
    )
    try:
        freeze = await db_client.gym_request_freeze(
            actor.organization_id,
            membership_id,
            starts_on=body.starts_on,
            ends_on=body.ends_on,
            reason=body.reason,
            user_id=actor.user_id,
            policy=policy,
            today=await _today(actor),
            approve=approve,
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return FreezeOut.model_validate(freeze)


@router.get("/freezes")
async def list_freezes(
    status: Freeze | None = None, actor: CrmActor = Depends(crm_actor(*VIEW))
):
    await _require_gym(actor)
    rows = await db_client.gym_list_freezes(actor.organization_id, status=status)
    visible = []
    for f, name, contact_id in rows:
        if (
            await db_client.get_crm_contact(
                actor.organization_id, contact_id, actor.scope
            )
            is None
        ):
            continue
        visible.append(
            {
                **FreezeOut.model_validate(f).model_dump(),
                "member_name": name,
                "contact_id": contact_id,
            }
        )
    return visible


async def _freeze_action(actor: CrmActor, freeze_id: int, action):
    await _require_gym(actor)
    try:
        return FreezeOut.model_validate(await action)
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)


@router.post("/freezes/{freeze_id}/approve")
async def approve_freeze(
    freeze_id: int, actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE))
):
    return await _freeze_action(
        actor,
        freeze_id,
        db_client.gym_decide_freeze(
            actor.organization_id,
            freeze_id,
            approve=True,
            user_id=actor.user_id,
            policy=await _policy(actor),
        ),
    )


@router.post("/freezes/{freeze_id}/reject")
async def reject_freeze(
    freeze_id: int, actor: CrmActor = Depends(crm_actor(P.CRM_SETTINGS_MANAGE))
):
    return await _freeze_action(
        actor,
        freeze_id,
        db_client.gym_decide_freeze(
            actor.organization_id,
            freeze_id,
            approve=False,
            user_id=actor.user_id,
            policy=await _policy(actor),
        ),
    )


@router.post("/freezes/{freeze_id}/end")
async def end_freeze(
    freeze_id: int, actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_MANAGE))
):
    """The member is back: stops an approved freeze that has started (or cancels one that
    has not), and takes back the extension days that were not used."""
    return await _freeze_action(
        actor,
        freeze_id,
        db_client.gym_end_freeze(
            actor.organization_id,
            freeze_id,
            today=await _today(actor),
            user_id=actor.user_id,
            policy=await _policy(actor),
        ),
    )


# ------------------------------------------------------------------------ payments


class PaymentIn(BaseModel):
    contact_id: int
    membership_id: int | None = None
    kind: Literal["payment", "refund", "adjustment"] = "payment"
    amount: Decimal = Field(max_digits=12, decimal_places=2)
    method: Literal["cash", "upi", "card", "bank", "other"] = "cash"
    paid_on: date | None = None
    reference: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=300)


@router.post("/payments", status_code=201)
async def add_payment(
    body: PaymentIn, actor: CrmActor = Depends(crm_actor(P.CRM_PAYMENTS_VIEW))
):
    await _require_gym(actor)
    if body.kind != "adjustment" and body.amount <= 0:
        raise HTTPException(
            status_code=400, detail="The amount must be more than zero."
        )
    if (
        await db_client.get_crm_contact(
            actor.organization_id, body.contact_id, actor.scope
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Member not found.")
    try:
        payment = await db_client.gym_add_payment(
            actor.organization_id,
            contact_id=body.contact_id,
            membership_id=body.membership_id,
            kind=body.kind,
            amount=body.amount,
            method=body.method,
            paid_on=body.paid_on or await _today(actor),
            reference=body.reference,
            notes=body.notes,
            user_id=actor.user_id,
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return PaymentOut.model_validate(payment)


@router.get("/payments", response_model=list[PaymentOut])
async def list_payments(
    contact_id: int | None = None,
    membership_id: int | None = None,
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    actor: CrmActor = Depends(crm_actor(P.CRM_PAYMENTS_VIEW)),
):
    await _require_gym(actor)
    return await db_client.gym_list_payments(
        actor.organization_id,
        contact_id=contact_id,
        membership_id=membership_id,
        start=start,
        end=end,
    )


@router.get("/outstanding")
async def outstanding(actor: CrmActor = Depends(crm_actor(P.CRM_PAYMENTS_VIEW))):
    await _require_gym(actor)
    rows = await db_client.gym_outstanding(actor.organization_id, actor.scope)
    return [
        {
            "membership_id": r["membership"].id,
            "contact_id": r["membership"].contact_id,
            "name": r["name"],
            "phone": r["phone"],
            "ends_on": r["membership"].ends_on,
            "due": _amt(r["due"]),
        }
        for r in rows
    ]


# ------------------------------------------------------------------------ attendance


@router.post("/attendance/{attendance_id}/check-out")
async def check_out(
    attendance_id: int, actor: CrmActor = Depends(crm_actor(P.CRM_ACTIVITIES_MANAGE))
):
    await _require_gym(actor)
    try:
        row = await db_client.gym_check_out(actor.organization_id, attendance_id)
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return {"id": row.id, "checked_out_at": row.checked_out_at}


@router.get("/attendance/day")
async def attendance_day(
    day: date | None = None, actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW))
):
    await _require_gym(actor)
    when = day or await _today(actor)
    rows = await db_client.gym_attendance_day(actor.organization_id, when, actor.scope)
    return {
        "day": when,
        "visits": [
            {
                "id": a.id,
                "contact_id": a.contact_id,
                "name": name,
                "member_code": code,
                "checked_in_at": a.checked_in_at,
                "checked_out_at": a.checked_out_at,
                "source": a.source,
            }
            for a, name, code in rows
        ],
    }


@router.get("/attendance/summary")
async def attendance_summary(
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW)),
):
    await _require_gym(actor)
    last = end or await _today(actor)
    first = start or last - timedelta(days=13)
    if first > last or (last - first).days > 366:
        raise HTTPException(status_code=400, detail="Choose a period of up to a year.")
    return {
        "from": first,
        "to": last,
        "days": await db_client.gym_attendance_summary(
            actor.organization_id, first, last, actor.scope
        ),
    }


@router.get("/members/{contact_id}/attendance")
async def member_attendance(
    contact_id: int,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    actor: CrmActor = Depends(crm_actor(P.CRM_CONTACTS_VIEW)),
):
    await _require_gym(actor)
    if (
        await db_client.get_crm_contact(actor.organization_id, contact_id, actor.scope)
        is None
    ):
        raise HTTPException(status_code=404, detail="Member not found.")
    today = await _today(actor)
    first = date.fromisoformat(f"{month}-01") if month else today.replace(day=1)
    next_month = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    last = next_month - timedelta(days=1)
    data = await db_client.gym_member_calendar(
        actor.organization_id, contact_id, first, last
    )
    return {"month": first.strftime("%Y-%m"), "days_in_month": last.day, **data}


# ------------------------------------------------------------------------ trainers


@router.get("/trainers")
async def trainers(actor: CrmActor = Depends(crm_actor(*VIEW))):
    await _require_gym(actor)
    rows = await db_client.gym_trainers(actor.organization_id, await _today(actor))
    return [
        {
            "id": r["staff"].id,
            "name": r["staff"].name,
            "job_title": r["staff"].job_title,
            "specialization": r["staff"].specialization,
            "phone": r["staff"].phone,
            "active": r["staff"].active,
            "assigned_members": r["assigned_members"],
            "sessions_today": r["sessions_today"],
            "appointments_today": r["appointments_today"],
            "shifts_today": [
                {"start": a.strftime("%H:%M"), "end": b.strftime("%H:%M")}
                for a, b in r["shifts_today"]
            ],
            "on_leave_today": r["on_leave_today"],
            "available_today": r["available_today"],
        }
        for r in rows
    ]


# ------------------------------------------------------------------------ sessions


class SessionOut(_Out):
    id: int
    kind: str
    title: str
    staff_id: int | None
    starts_at: datetime
    ends_at: datetime
    capacity: int
    status: str
    location: str | None
    notes: str | None


class SessionIn(BaseModel):
    kind: Literal["personal_training", "group_class", "trial"] = "group_class"
    title: str = Field(min_length=1, max_length=160)
    staff_id: int | None = None
    starts_at: datetime
    ends_at: datetime
    capacity: int = Field(default=1, ge=1, le=500)
    location: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=2000)


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    staff_id: int | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    capacity: int | None = Field(default=None, ge=1, le=500)
    location: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=2000)
    status: Literal["scheduled", "completed", "cancelled"] | None = None


@router.get("/sessions")
async def list_sessions(
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    staff_id: int | None = None,
    kind: Literal["personal_training", "group_class", "trial"] | None = None,
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_VIEW, *VIEW)),
):
    await _require_gym(actor)
    tz = await availability.organization_tz(actor.organization_id)
    first = start or datetime.combine(
        await _today(actor), datetime.min.time(), tzinfo=tz
    )
    last = end or first + timedelta(days=7)
    if (last - first).days > 93:
        raise HTTPException(
            status_code=400, detail="Choose a period of up to three months."
        )
    rows = await db_client.gym_list_sessions(
        actor.organization_id, first, last, staff_id=staff_id, kind=kind
    )
    return [
        {
            **SessionOut.model_validate(r["session"]).model_dump(),
            "trainer": r["trainer"],
            "booked": r["booked"],
        }
        for r in rows
    ]


@router.post("/sessions", status_code=201)
async def create_session(
    body: SessionIn, actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_MANAGE))
):
    await _require_gym(actor)
    if body.starts_at >= body.ends_at:
        raise HTTPException(
            status_code=400, detail="A session must end after it starts."
        )
    await _check_trainer(actor, body.staff_id)
    if body.kind == "personal_training" and body.capacity != 1:
        raise HTTPException(
            status_code=400, detail="A personal-training session has one place."
        )
    try:
        row = await db_client.gym_create_session(
            actor.organization_id, user_id=actor.user_id, **body.model_dump()
        )
    except GymConflict as e:
        raise _guard(e)
    return SessionOut.model_validate(row)


@router.patch("/sessions/{session_id}")
async def update_session(
    session_id: int,
    body: SessionPatch,
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_MANAGE)),
):
    await _require_gym(actor)
    changes = body.model_dump(exclude_unset=True)
    if "staff_id" in changes:
        await _check_trainer(actor, changes["staff_id"])
    try:
        row = await db_client.gym_update_session(
            actor.organization_id, session_id, **changes
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return SessionOut.model_validate(row)


class BookingIn(BaseModel):
    contact_id: int


@router.get("/sessions/{session_id}/bookings")
async def session_bookings(
    session_id: int,
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_VIEW, *VIEW)),
):
    await _require_gym(actor)
    if await db_client.gym_get_session(actor.organization_id, session_id) is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    rows = await db_client.gym_session_bookings(actor.organization_id, session_id)
    return [
        {"id": b.id, "contact_id": b.contact_id, "name": name, "status": b.status}
        for b, name in rows
    ]


@router.post("/sessions/{session_id}/bookings", status_code=201)
async def book_session(
    session_id: int,
    body: BookingIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_APPOINTMENTS_MANAGE)),
):
    await _require_gym(actor)
    session = await db_client.gym_get_session(actor.organization_id, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    if (
        await db_client.get_crm_contact(
            actor.organization_id, body.contact_id, actor.scope
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Member not found.")
    if session.kind != "trial":
        # A usable membership on the day of the session; trials are for people who are not members yet.
        tz = await availability.organization_tz(actor.organization_id)
        day = session.starts_at.astimezone(tz).date()
        core = await db_client.gym_member_core(
            actor.organization_id, body.contact_id, day
        )
        states = [
            _state(m, day, on_hold)
            for m, _plan, on_hold in (core or {}).get("memberships", [])
        ]
        if not any(s in ("active", "expiring_soon") for s in states):
            raise HTTPException(
                status_code=409,
                detail="This member has no active membership on the day of the session.",
            )
    try:
        booking = await db_client.gym_book_session(
            actor.organization_id, session_id, body.contact_id, actor.user_id
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return {"id": booking.id, "status": booking.status}


class MarkIn(BaseModel):
    status: Literal["attended", "absent", "cancelled"]


@router.patch("/bookings/{booking_id}")
async def mark_booking(
    booking_id: int,
    body: MarkIn,
    actor: CrmActor = Depends(crm_actor(P.CRM_ACTIVITIES_MANAGE)),
):
    """``absent`` records a missed session. It is an absence, not a freeze: it never
    changes the membership expiry."""
    await _require_gym(actor)
    try:
        booking = await db_client.gym_mark_booking(
            actor.organization_id,
            booking_id,
            body.status,
            actor.user_id,
            await _today(actor),
        )
    except (GymConflict, GymNotFound) as e:
        raise _guard(e)
    return {"id": booking.id, "status": booking.status}


# ------------------------------------------------------------------------ dashboard


@router.get("/overview")
async def overview(
    start: date | None = Query(default=None, alias="from"),
    end: date | None = Query(default=None, alias="to"),
    actor: CrmActor = Depends(crm_actor(*VIEW)),
):
    await _require_gym(actor)
    today = await _today(actor)
    last = end or today
    first = start or today.replace(day=1)
    if first > last:
        raise HTTPException(
            status_code=400, detail="The start date is after the end date."
        )
    if (last - first).days > 366:
        raise HTTPException(status_code=400, detail="Choose a period of up to a year.")
    data = await db_client.gym_overview(
        actor.organization_id,
        actor.scope,
        today=today,
        first=first,
        last=last,
        with_money=actor.can(P.CRM_PAYMENTS_VIEW),
    )
    activities, _total = await db_client.list_crm_activities(
        actor.organization_id, actor.scope, limit=8
    )
    for key in ("collected_in_period", "outstanding_amount"):
        if key in data:
            data[key] = _amt(data[key])
    if "collected_by_month" in data:
        data["collected_by_month"] = [
            {"month": r["month"], "amount": _amt(r["amount"])}
            for r in data["collected_by_month"]
        ]
    data["recent_activity"] = [
        {
            "kind": a.kind,
            "summary": a.summary,
            "created_at": a.created_at,
            "contact_id": a.contact_id,
        }
        for a in activities
    ]
    return data
