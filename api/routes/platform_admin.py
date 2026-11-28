"""Ringent's own admin area: customers, plans, usage and cost, support, pilots and platform health.

Every route names the platform access it needs (see ``api.services.platform.access``); the
checks run here, never only in the UI. Every change is written to the audit log. Responses carry
no credentials, tokens or call content.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from api import constants
from api.db import db_client
from api.db.models import UserModel
from api.services.configuration.managed import managed_models_available
from api.services.platform import access, pilot, plans
from api.services.platform import support as support_service
from api.services.platform.guards import to_http
from api.services.security import audit

router = APIRouter(prefix="/superuser/platform", tags=["platform-admin"])

READ = access.platform_access("read")
SUPPORT = access.platform_access("support")
ADMIN = access.platform_access("admin")


async def _audit(
    action: str,
    user: UserModel,
    request: Request,
    org: int | None = None,
    target: str | None = None,
    **details: Any,
):
    await audit.record(
        action,
        user=user,
        organization_id=org,
        target=target,
        details=details or None,
        request=request,
    )


# ---- overview and customers ------------------------------------------------------
@router.get("/overview")
async def overview(user: UserModel = READ):
    now = datetime.now(UTC)
    day, week = (
        await db_client.platform_run_counts(now - timedelta(days=1)),
        await db_client.platform_run_counts(now - timedelta(days=7)),
    )
    usage = await db_client.usage_totals(
        None, now - timedelta(days=30), now + timedelta(seconds=1), "kind"
    )
    failed = await db_client.platform_failed_work(limit=1000)
    return {
        "organizations": await db_client.count_organizations_by_status(),
        "subscriptions": await db_client.platform_subscription_counts(),
        "active_agents": await db_client.platform_active_agents(),
        "calls_24h": day,
        "calls_7d": week,
        "usage_30d": {
            "call_minutes": round(
                sum(u["quantity"] for u in usage if u["kind"] == "call_seconds") / 60, 1
            ),
            "estimated_cost_minor": round(
                sum(u["estimated_cost_minor"] for u in usage), 2
            ),
            "provider_cost_minor": round(
                sum(u["provider_cost_minor"] for u in usage), 2
            ),
            "unpriced_events": sum(u["unpriced_events"] for u in usage),
        },
        "failures": {k: len(v) for k, v in failed.items()},
    }


@router.get("/organizations")
async def organizations(
    search: str | None = Query(None, max_length=80),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: UserModel = READ,
):
    rows, total = await db_client.platform_list_organizations(
        search=search, offset=(page - 1) * page_size, limit=page_size
    )
    return {"items": rows, "total": total}


@router.get("/organizations/{organization_id}")
async def organization_detail(organization_id: int, user: UserModel = READ):
    org = await db_client.get_organization_by_id(organization_id)
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {
        "id": org.id,
        "name": org.name,
        "status": org.status,
        "created_at": org.created_at,
        "plan": await plans.snapshot(organization_id),
        "history": [
            {"kind": e.kind, "amount_minor": e.amount_minor, "created_at": e.created_at}
            for e in await db_client.list_subscription_events(organization_id)
        ],
        "pilot": await pilot.organization_summary(organization_id)
        if await db_client.get_pilot(organization_id)
        else None,
    }


# ---- plans and subscriptions ---------------------------------------------------------
class PlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    price_minor: int | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    interval: Literal["month", "year"] = "month"
    trial_days: int = Field(default=0, ge=0, le=90)
    # agents, team_members, call_minutes (hard cap), included_minutes (paid by the plan, not the wallet),
    # storage_mb (numbers), integrations (list of provider names).
    limits: dict[str, Any] = {}
    features: list[str] = []
    is_active: bool = True
    sort_order: int = 0


_NUMERIC_LIMITS = (
    "agents",
    "team_members",
    "call_minutes",
    "included_minutes",
    "storage_mb",
)


def _check_limits(limits: dict[str, Any]) -> None:
    for key, value in limits.items():
        if key in _NUMERIC_LIMITS:
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value < 0
            ):
                raise HTTPException(
                    status_code=422,
                    detail=f"Limit '{key}' must be a number of 0 or more (leave it out for no limit).",
                )
        elif key == "integrations":
            if not isinstance(value, list) or not all(
                isinstance(v, str) for v in value
            ):
                raise HTTPException(
                    status_code=422,
                    detail="Limit 'integrations' must be a list of provider names.",
                )
        else:
            raise HTTPException(status_code=422, detail=f"Unknown limit '{key}'.")


@router.get("/plans")
async def list_plans(user: UserModel = READ):
    return [
        {
            "code": p.code,
            "name": p.name,
            "description": p.description,
            "price_minor": p.price_minor,
            "currency": p.currency,
            "interval": p.interval,
            "trial_days": p.trial_days,
            "limits": p.limits,
            "features": p.features,
            "is_active": p.is_active,
            "sort_order": p.sort_order,
        }
        for p in await db_client.list_plans()
    ]


@router.put("/plans/{code}")
async def save_plan(code: str, body: PlanIn, request: Request, user: UserModel = ADMIN):
    if not code.replace("_", "").replace("-", "").isalnum() or len(code) > 40:
        raise HTTPException(
            status_code=422, detail="Plan code: letters, digits, - and _ only."
        )
    _check_limits(body.limits)
    plan = await db_client.save_plan(code, **body.model_dump())
    await _audit(
        "platform.plan_saved",
        user,
        request,
        target=f"plan:{code}",
        price_minor=body.price_minor,
        limits=body.limits,
    )
    return {"code": plan.code}


class AssignIn(BaseModel):
    plan_code: str


@router.post("/organizations/{organization_id}/subscription")
async def assign_plan(
    organization_id: int, body: AssignIn, request: Request, user: UserModel = ADMIN
):
    """Put an organization on a plan (invoiced or complimentary); no payment is taken here."""
    if await db_client.get_organization_by_id(organization_id) is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    try:
        await plans.change_plan(
            organization_id, body.plan_code, user.id, as_platform=True
        )
    except plans.PlanError as e:
        raise to_http(e) from e
    await _audit(
        "platform.subscription_assigned",
        user,
        request,
        organization_id,
        f"plan:{body.plan_code}",
    )
    return await plans.snapshot(organization_id)


class PaymentIn(BaseModel):
    amount_minor: int | None = Field(default=None, ge=0)


@router.post("/organizations/{organization_id}/subscription/payment")
async def record_payment(
    organization_id: int, body: PaymentIn, request: Request, user: UserModel = ADMIN
):
    """The platform records an invoiced payment that arrived outside Ringent."""
    try:
        await plans.record_payment(organization_id, user.id, body.amount_minor)
    except plans.PlanError as e:
        raise to_http(e) from e
    await _audit(
        "platform.payment_recorded",
        user,
        request,
        organization_id,
        amount_minor=body.amount_minor,
    )
    return await plans.snapshot(organization_id)


@router.post("/organizations/{organization_id}/subscription/cancel")
async def cancel_plan(organization_id: int, request: Request, user: UserModel = ADMIN):
    try:
        await plans.cancel(organization_id, user.id, immediately=True)
    except plans.PlanError as e:
        raise to_http(e) from e
    await _audit("platform.subscription_cancelled", user, request, organization_id)
    return await plans.snapshot(organization_id)


# ---- usage, cost, health ----------------------------------------------------------------
@router.get("/usage")
async def platform_usage(
    start: datetime | None = None,
    end: datetime | None = None,
    group_by: Literal["kind", "provider", "workflow", "day"] = "kind",
    organization_id: int | None = None,
    user: UserModel = READ,
):
    end = end or datetime.now(UTC) + timedelta(seconds=1)
    start = start or end - timedelta(days=30)
    if start >= end or end - start > timedelta(days=366):
        raise HTTPException(status_code=422, detail="Pick a range of up to a year.")
    return {"rows": await db_client.usage_totals(organization_id, start, end, group_by)}


@router.get("/failures")
async def failures(user: UserModel = READ):
    """Webhooks given up on, CRM sync jobs that failed and integrations in error: the error text only."""
    return await db_client.platform_failed_work()


@router.get("/health")
async def provider_health(user: UserModel = READ):
    now = datetime.now(UTC)
    counts = await db_client.platform_run_counts(now - timedelta(hours=24))
    failed = await db_client.platform_failed_work(limit=1000)
    return {
        "checked_at": now,
        "calls_24h": counts,
        "failure_rate_24h": round(counts["failed"] / counts["runs"], 4)
        if counts["runs"]
        else None,
        "webhook_dead_letters": len(failed["webhooks"]),
        "crm_sync_failures": len(failed["crm_sync"]),
        "integrations_in_error": len(failed["integrations"]),
        "managed_models_available": managed_models_available(),
        "subscription_provider": plans.get_provider().name,
        "organization_approval_required": constants.REQUIRE_ORGANIZATION_APPROVAL,
    }


# ---- support -------------------------------------------------------------------------------
@router.get("/support/tickets")
async def all_tickets(
    status: str | None = None,
    priority: str | None = None,
    search: str | None = Query(None, max_length=80),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: UserModel = READ,
):
    rows, total = await db_client.list_tickets(
        organization_id=None,
        status=status,
        priority=priority,
        search=search,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return {
        "total": total,
        "items": [
            {
                "id": t.id,
                "organization_id": t.organization_id,
                "organization": name,
                "subject": t.subject,
                "status": t.status,
                "priority": t.priority,
                "category": t.category,
                "created_at": t.created_at,
                "updated_at": t.updated_at,
            }
            for t, name in rows
        ],
    }


@router.get("/support/tickets/{ticket_id}")
async def ticket_detail(ticket_id: int, user: UserModel = READ):
    ticket = await db_client.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    notes = await db_client.list_ticket_notes(ticket_id, include_internal=True)
    return {
        "id": ticket.id,
        "organization_id": ticket.organization_id,
        "subject": ticket.subject,
        "body": ticket.body,
        "status": ticket.status,
        "priority": ticket.priority,
        "category": ticket.category,
        "context": ticket.context,
        "workflow_run_id": ticket.workflow_run_id,
        "created_at": ticket.created_at,
        "notes": [
            {
                "id": n.id,
                "author_kind": n.author_kind,
                "internal": n.internal,
                "body": n.body,
                "created_at": n.created_at,
            }
            for n in notes
        ],
    }


class TicketUpdate(BaseModel):
    status: (
        Literal["open", "in_progress", "waiting_customer", "resolved", "closed"] | None
    ) = None
    priority: Literal["low", "normal", "high", "urgent"] | None = None


@router.patch("/support/tickets/{ticket_id}")
async def update_ticket(
    ticket_id: int, body: TicketUpdate, request: Request, user: UserModel = SUPPORT
):
    changes: dict[str, Any] = {
        k: v for k, v in body.model_dump().items() if v is not None
    }
    if changes.get("status") in ("resolved", "closed"):
        changes["resolved_at"] = datetime.now(UTC)
    elif changes.get("status"):
        changes["resolved_at"] = None
    ticket = await db_client.update_ticket(ticket_id, **changes)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    await _audit(
        "platform.ticket_updated",
        user,
        request,
        ticket.organization_id,
        f"ticket:{ticket_id}",
        **{k: str(v) for k, v in body.model_dump().items() if v},
    )
    return {"id": ticket.id, "status": ticket.status, "priority": ticket.priority}


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    internal: bool = True


@router.post("/support/tickets/{ticket_id}/notes", status_code=201)
async def add_note(
    ticket_id: int, body: NoteIn, request: Request, user: UserModel = SUPPORT
):
    ticket = await db_client.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    note = await db_client.add_ticket_note(
        ticket_id,
        author_user_id=user.id,
        author_kind="staff",
        internal=body.internal,
        body=support_service.redact(body.body),
    )
    if not body.internal and ticket.status == "open":
        await db_client.update_ticket(ticket_id, status="waiting_customer")
    await _audit(
        "platform.ticket_note_added",
        user,
        request,
        ticket.organization_id,
        f"ticket:{ticket_id}",
        internal=body.internal,
    )
    return {"id": note.id}


# ---- pilots ---------------------------------------------------------------------------------
class PilotIn(BaseModel):
    template: str | None = Field(default=None, max_length=40)
    stage: Literal["invited", "onboarding", "live", "paused", "ended"] = "onboarding"
    notes: str | None = Field(default=None, max_length=5000)


@router.get("/pilots")
async def list_pilots(user: UserModel = READ):
    out = []
    for p, name in await db_client.list_pilots():
        out.append(
            {
                "organization_id": p.organization_id,
                "organization": name,
                "template": p.template,
                "stage": p.stage,
                "started_at": p.started_at,
                **await pilot.organization_summary(p.organization_id),
            }
        )
    return out


@router.put("/pilots/{organization_id}")
async def save_pilot(
    organization_id: int, body: PilotIn, request: Request, user: UserModel = ADMIN
):
    if await db_client.get_organization_by_id(organization_id) is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    values = body.model_dump()
    if body.stage == "ended":
        values["ended_at"] = datetime.now(UTC)
    await db_client.save_pilot(organization_id, **values)
    await _audit(
        "platform.pilot_saved", user, request, organization_id, stage=body.stage
    )
    return {"organization_id": organization_id}


@router.get("/pilots/{organization_id}/gym-checklist")
async def gym_checklist(organization_id: int, user: UserModel = READ):
    if await db_client.get_pilot(organization_id) is None:
        raise HTTPException(status_code=404, detail="Not a pilot organization")
    return await pilot.gym_checklist(organization_id)


@router.get("/pilot-items")
async def pilot_items(
    organization_id: int | None = None, kind: str | None = None, user: UserModel = READ
):
    return [
        {
            "id": i.id,
            "organization_id": i.organization_id,
            "kind": i.kind,
            "title": i.title,
            "body": i.body,
            "severity": i.severity,
            "status": i.status,
            "resolution": i.resolution,
            "created_at": i.created_at,
            "resolved_at": i.resolved_at,
        }
        for i in await db_client.list_pilot_items(organization_id, kind=kind)
    ]


class PilotItemUpdate(BaseModel):
    status: Literal["open", "in_progress", "resolved", "wont_fix"]
    resolution: str | None = Field(default=None, max_length=5000)


@router.patch("/pilot-items/{item_id}")
async def update_pilot_item(
    item_id: int, body: PilotItemUpdate, request: Request, user: UserModel = SUPPORT
):
    done = body.status in ("resolved", "wont_fix")
    item = await db_client.update_pilot_item(
        item_id,
        status=body.status,
        resolution=support_service.redact(body.resolution or "") or None,
        resolved_at=datetime.now(UTC) if done else None,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    await _audit(
        "platform.pilot_item_updated",
        user,
        request,
        item.organization_id,
        f"pilot_item:{item_id}",
        status=body.status,
    )
    return {"id": item.id, "status": item.status}


@router.get("/pilots/export.csv")
async def export_pilots(
    request: Request, days: int = Query(30, ge=1, le=366), user: UserModel = ADMIN
):
    rows = [
        {
            "organization": name,
            "stage": p.stage,
            "template": p.template or "",
            **await pilot.organization_summary(p.organization_id, days),
        }
        for p, name in await db_client.list_pilots()
    ]
    await _audit(
        "platform.pilot_exported", user, request, days=days, organizations=len(rows)
    )
    return Response(
        pilot.to_csv(rows),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=pilot-summary.csv"},
    )
