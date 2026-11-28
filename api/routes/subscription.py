"""The organization's plan: what it has, what it has used, and changing or cancelling it."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user_with_selected_organization
from api.services.platform import dashboard as dashboard_service
from api.services.platform import plans
from api.services.platform import support as support_service
from api.services.platform.guards import to_http
from api.services.security import audit

router = APIRouter(tags=["subscription"])


class SubscriptionPlanOut(BaseModel):
    code: str
    name: str
    description: str | None = None
    price_minor: int | None = None
    currency: str
    interval: str
    trial_days: int
    limits: dict[str, Any]
    features: list[str]


class SubscriptionEventOut(BaseModel):
    id: int
    kind: str
    from_plan: str | None = None
    to_plan: str | None = None
    amount_minor: int | None = None
    created_at: datetime


class SubscriptionOut(BaseModel):
    # Plan, status, limits and what is used; ``status`` is ``no_plan`` for an organization on none.
    current: dict[str, Any]
    plans: list[SubscriptionPlanOut]
    history: list[SubscriptionEventOut]
    # How plan changes are made: "self_serve" (a provider can charge) or "through_ringent".
    change_mode: Literal["self_serve", "through_ringent"]


def _plan_out(p) -> SubscriptionPlanOut:
    return SubscriptionPlanOut(
        code=p.code,
        name=p.name,
        description=p.description,
        price_minor=p.price_minor,
        currency=p.currency,
        interval=p.interval,
        trial_days=p.trial_days,
        limits=p.limits or {},
        features=list(p.features or []),
    )


@router.get("/organizations/subscription", response_model=SubscriptionOut)
async def get_subscription(
    user: UserModel = Depends(get_user_with_selected_organization),
):
    org = user.selected_organization_id
    all_plans = await db_client.list_plans(active_only=True)
    names = {p.id: p.code for p in await db_client.list_plans()}
    events = await db_client.list_subscription_events(org)
    return SubscriptionOut(
        current=await plans.snapshot(org),
        plans=[_plan_out(p) for p in all_plans],
        history=[
            SubscriptionEventOut(
                id=e.id,
                kind=e.kind,
                from_plan=names.get(e.from_plan_id),
                to_plan=names.get(e.to_plan_id),
                amount_minor=e.amount_minor,
                created_at=e.created_at,
            )
            for e in events
        ],
        change_mode="through_ringent"
        if plans.get_provider().name == "manual"
        else "self_serve",
    )


class PlanChoice(BaseModel):
    plan_code: str = Field(min_length=1, max_length=40)


class CancelRequest(BaseModel):
    immediately: bool = False


async def _run(coro):
    try:
        return await coro
    except plans.PlanError as e:
        raise to_http(e) from e


@router.post("/organizations/subscription/trial")
async def start_trial(
    body: PlanChoice, user: UserModel = Depends(get_user_with_selected_organization)
):
    await _run(
        plans.start_trial(user.selected_organization_id, body.plan_code, user.id)
    )
    await audit.record("billing.trial_started", user=user, target=body.plan_code)
    return await plans.snapshot(user.selected_organization_id)


@router.post("/organizations/subscription/change")
async def change_plan(
    body: PlanChoice, user: UserModel = Depends(get_user_with_selected_organization)
):
    org = user.selected_organization_id
    try:
        await plans.change_plan(org, body.plan_code, user.id)
    except plans.PlanError as e:
        if e.code != "change_through_platform":
            raise to_http(e) from e
        # Ringent makes this change itself: the request reaches the platform as a billing ticket
        # (one open request per plan, however often the button is pressed).
        subject = f"Plan change to {body.plan_code}"
        existing, _ = await db_client.list_tickets(
            organization_id=org, status="open", search=subject, limit=1
        )
        if not existing:
            await support_service.open_ticket(
                org,
                user.id,
                subject=subject,
                body=f"Please move this organization to the {body.plan_code} plan.",
                category="billing",
            )
        return JSONResponse(
            status_code=202, content={"requested": True, "message": e.message}
        )
    await audit.record("billing.plan_changed", user=user, target=body.plan_code)
    return await plans.snapshot(org)


@router.post("/organizations/subscription/cancel")
async def cancel_subscription(
    body: CancelRequest, user: UserModel = Depends(get_user_with_selected_organization)
):
    await _run(
        plans.cancel(
            user.selected_organization_id, user.id, immediately=body.immediately
        )
    )
    await audit.record(
        "billing.subscription_cancelled",
        user=user,
        details={"immediately": body.immediately},
    )
    return await plans.snapshot(user.selected_organization_id)


@router.post("/organizations/subscription/resume")
async def resume_subscription(
    user: UserModel = Depends(get_user_with_selected_organization),
):
    await _run(plans.resume(user.selected_organization_id, user.id))
    await audit.record("billing.subscription_resumed", user=user)
    return await plans.snapshot(user.selected_organization_id)


def _range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    end = end or datetime.now(UTC) + timedelta(seconds=1)
    start = start or end - timedelta(days=30)
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be before end")
    if end - start > timedelta(days=366):
        raise HTTPException(status_code=422, detail="Pick a range of a year or less.")
    return start, end


class UsageRow(BaseModel):
    key: str | int
    kind: str
    quantity: float
    events: int
    provider_cost_minor: float
    estimated_cost_minor: float
    unpriced_events: int


class UsageOut(BaseModel):
    start: datetime
    end: datetime
    group_by: str
    rows: list[UsageRow]


@router.get("/organizations/usage/events", response_model=UsageOut)
async def usage_events(
    start: datetime | None = None,
    end: datetime | None = None,
    group_by: Literal["kind", "provider", "workflow", "day"] = "kind",
    user: UserModel = Depends(get_user_with_selected_organization),
):
    """Metered usage for this organization. Provider-reported and estimated costs are separate columns."""
    start, end = _range(start, end)
    rows = await db_client.usage_totals(
        user.selected_organization_id, start, end, group_by
    )
    return UsageOut(
        start=start, end=end, group_by=group_by, rows=[UsageRow(**r) for r in rows]
    )


@router.get("/organizations/dashboard")
async def business_dashboard(
    start: datetime | None = None,
    end: datetime | None = None,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    start, end = _range(start, end)
    return await dashboard_service.build(user.selected_organization_id, start, end)
