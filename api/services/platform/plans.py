"""Plans, subscriptions and the limits they set.

An organization with no subscription is on no plan: only its wallet and approval status
apply, which is how every organization behaved before plans existed. Once it has one, the
plan's ``limits`` are enforced here, on the server, at the places that create things or start
calls, so a direct API request meets the same rules as the UI.

Included minutes (``limits.included_minutes``) are a per-period allowance of the organization's plan: they are
used before the wallet is charged, they are counted from what has been *settled* in the ledger (see
``billing_client.apply_call_debit``), and they start again from zero when a new period begins. Unused minutes
do NOT roll over: nothing carries from one period to the next (owner decision pending; this is the behaviour
today). Changing plan starts a new period, which also starts a fresh allowance.

Charging is behind ``SubscriptionProvider``. ``manual`` (the default) charges nothing: the
platform records payments itself. ``test`` always succeeds and exists for local checks. A card
provider (Razorpay Subscriptions) is not wired; see PRODUCTION_CHECKLIST.md.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from loguru import logger

from api.services import clock
from api.db import db_client

TRIALING, ACTIVE, PAST_DUE, CANCELLED, EXPIRED = (
    "trialing",
    "active",
    "past_due",
    "cancelled",
    "expired",
)
# Days a missed payment or a late renewal job still keeps the organization working.
GRACE_DAYS = int(os.getenv("SUBSCRIPTION_GRACE_DAYS", "3"))
PERIOD_DAYS = {"month": 30, "year": 365}


class PlanError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 402):
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


# ---- charging ---------------------------------------------------------------
@dataclass
class PaymentResult:
    ok: bool
    ref: str | None = None
    message: str = ""


class SubscriptionProvider(Protocol):
    name: str

    async def charge(self, organization_id: int, plan: Any) -> PaymentResult: ...

    async def cancel(self, ref: str | None) -> None: ...


class ManualProvider:
    """Nothing is charged here. A free plan is fine; a paid one waits for the platform to record the payment."""

    name = "manual"

    async def charge(self, organization_id: int, plan: Any) -> PaymentResult:
        if not plan.price_minor:
            return PaymentResult(True, None, "free plan")
        return PaymentResult(False, None, "awaiting payment recorded by the platform")

    async def cancel(self, ref: str | None) -> None:
        return None


class TestProvider:
    """Succeeds every time and moves no money. Not a payment: for local and automated checks."""

    name = "test"

    async def charge(self, organization_id: int, plan: Any) -> PaymentResult:
        return PaymentResult(True, f"test_{organization_id}_{plan.code}", "test mode")

    async def cancel(self, ref: str | None) -> None:
        return None


def get_provider(name: str | None = None) -> SubscriptionProvider:
    name = name or os.getenv("SUBSCRIPTION_PROVIDER", "manual")
    if name == "test":
        logger.warning("Subscription test provider in use: no real payment is taken")
        return TestProvider()
    if name == "manual":
        return ManualProvider()
    raise PlanError(
        "provider_unavailable", f"Subscription provider '{name}' is not set up", 503
    )


# ---- state ------------------------------------------------------------------
def _now() -> datetime:
    # The business clock: the real time, or a test's virtual time (api/services/clock.py).
    return clock.now()


def in_force(sub: Any, now: datetime | None = None) -> bool:
    """Whether the subscription lets the organization work right now (checked on the clock, not only
    by the renewal job, so a late job never leaves a lapsed plan working)."""
    now = now or _now()
    grace = timedelta(days=GRACE_DAYS)
    if sub.status == TRIALING:
        return sub.trial_ends_at is not None and now < sub.trial_ends_at
    if sub.status in (ACTIVE, PAST_DUE):
        end = sub.current_period_end
        return end is None or now < end + grace
    return False


async def entitlement(organization_id: int) -> tuple[Any, Any] | None:
    """(subscription, plan), or None when the organization is on no plan."""
    return await db_client.get_subscription(organization_id)


def _limit(plan: Any, key: str) -> Any:
    return (plan.limits or {}).get(key)


def period_bounds(sub: Any, now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or _now()
    start = sub.current_period_start or sub.created_at
    end = sub.current_period_end or sub.trial_ends_at or now + timedelta(days=1)
    return start, max(end, now)


async def snapshot(organization_id: int) -> dict[str, Any]:
    """Limits next to what is used, for the subscription page and the dashboard."""
    ent = await entitlement(organization_id)
    used = {
        "agents": await db_client.count_active_agents(organization_id),
        "team_members": await db_client.count_team_members(organization_id),
        "storage_mb": round(
            await db_client.knowledge_storage_bytes(organization_id) / 1_048_576, 2
        ),
        "call_minutes": 0.0,
        "included_minutes": 0.0,
    }
    if ent is None:
        return {
            "plan": None,
            "status": "no_plan",
            "in_force": True,
            "limits": {},
            "used": used,
        }
    sub, plan = ent
    start, _ = period_bounds(sub)
    used["call_minutes"] = round(
        await db_client.call_seconds_between(organization_id, start, _now()) / 60, 2
    )
    used["included_minutes"] = round(
        await included_seconds_used(organization_id) / 60, 2
    )
    return {
        "plan": {
            "code": plan.code,
            "name": plan.name,
            "price_minor": plan.price_minor,
            "currency": plan.currency,
            "interval": plan.interval,
        },
        "status": sub.status,
        "in_force": in_force(sub),
        "trial_ends_at": sub.trial_ends_at,
        "current_period_end": sub.current_period_end,
        "cancel_at_period_end": sub.cancel_at_period_end,
        "provider": sub.provider,
        "limits": plan.limits or {},
        "used": used,
    }


# ---- enforcement ------------------------------------------------------------
async def _require(organization_id: int) -> tuple[Any, Any] | None:
    ent = await entitlement(organization_id)
    if ent is None:
        return None
    sub, plan = ent
    if not in_force(sub):
        raise PlanError(
            "subscription_inactive",
            "Your subscription is not active. Renew or change your plan to continue.",
        )
    return sub, plan


async def assert_can_add_agent(organization_id: int) -> None:
    ent = await _require(organization_id)
    limit = _limit(ent[1], "agents") if ent else None
    if (
        limit is not None
        and await db_client.count_active_agents(organization_id) >= limit
    ):
        raise PlanError(
            "plan_limit_agents",
            f"Your plan allows {limit} agent(s). Upgrade to add more.",
        )


async def assert_can_add_member(organization_id: int, adding: int = 1) -> None:
    ent = await _require(organization_id)
    limit = _limit(ent[1], "team_members") if ent else None
    if (
        limit is not None
        and await db_client.count_team_members(organization_id) + adding > limit
    ):
        raise PlanError(
            "plan_limit_team",
            f"Your plan allows {limit} team member(s). Upgrade to invite more.",
        )


async def assert_integration_allowed(organization_id: int, provider: str) -> None:
    ent = await _require(organization_id)
    allowed = _limit(ent[1], "integrations") if ent else None
    if allowed is not None and provider not in allowed:
        raise PlanError(
            "plan_limit_integration",
            f"Your plan does not include the {provider} integration.",
            403,
        )


async def assert_can_store(organization_id: int, extra_bytes: int) -> None:
    ent = await _require(organization_id)
    limit = _limit(ent[1], "storage_mb") if ent else None
    if limit is not None:
        used = await db_client.knowledge_storage_bytes(organization_id)
        if used + extra_bytes > limit * 1_048_576:
            raise PlanError(
                "plan_limit_storage",
                f"Your plan allows {limit} MB of documents. Upgrade for more.",
            )


async def calls_blocked_reason(organization_id: int) -> tuple[str, str] | None:
    """(error_code, message) when the plan stops a call from starting, else None."""
    try:
        ent = await _require(organization_id)
    except PlanError as e:
        return e.code, e.message
    limit = _limit(ent[1], "call_minutes") if ent else None
    if limit is not None:
        start, _ = period_bounds(ent[0])
        used = await db_client.call_seconds_between(organization_id, start, _now()) / 60
        if used >= limit:
            return (
                "plan_limit_minutes",
                f"Your plan's {limit} call minutes for this period are used. Upgrade to continue.",
            )
    return None


async def included_allowance(organization_id: int) -> tuple[int, datetime] | None:
    """(included milliseconds, start of the period they belong to), or None when no plan in force includes minutes."""
    ent = await entitlement(organization_id)
    if ent is None or not in_force(ent[0]):
        return None
    included = _limit(ent[1], "included_minutes")
    if not included:
        return None
    return int(included * 60_000), period_bounds(ent[0])[0]


async def included_seconds_used(organization_id: int) -> float:
    """Included-plan seconds already settled this period (0 without an allowance)."""
    allowance = await included_allowance(organization_id)
    if allowance is None:
        return 0.0
    return await db_client.plan_seconds_used(organization_id, allowance[1])


# ---- lifecycle --------------------------------------------------------------
async def _event(org: int, kind: str, **values: Any) -> None:
    await db_client.add_subscription_event(org, kind, **values)


async def _plan(code: str) -> Any:
    plan = await db_client.get_plan_by_code(code)
    if plan is None or not plan.is_active:
        raise PlanError("plan_not_found", "That plan is not available.", 404)
    return plan


async def assert_fits(organization_id: int, plan: Any) -> None:
    """A downgrade must not strand what the organization already has."""
    used = (await snapshot(organization_id))["used"]
    over = [
        f"{key.replace('_', ' ')} ({used[key]} used, limit {limit})"
        for key, limit in (plan.limits or {}).items()
        if key in used
        and key != "included_minutes"
        and limit is not None
        and used[key] > limit
    ]
    if over:
        raise PlanError(
            "plan_does_not_fit", "Reduce these first: " + ", ".join(over), 409
        )


def _new_period(plan: Any, start: datetime) -> tuple[datetime, datetime]:
    return start, start + timedelta(days=PERIOD_DAYS.get(plan.interval, 30))


async def start_trial(
    organization_id: int, plan_code: str, actor_user_id: int | None
) -> Any:
    plan = await _plan(plan_code)
    if not plan.trial_days:
        raise PlanError("no_trial", "That plan has no trial.", 409)
    if await entitlement(organization_id) is not None:
        raise PlanError(
            "already_subscribed", "This organization already has a subscription.", 409
        )
    now = _now()
    sub = await db_client.save_subscription(
        organization_id,
        plan_id=plan.id,
        status=TRIALING,
        trial_ends_at=now + timedelta(days=plan.trial_days),
        current_period_start=now,
        current_period_end=None,
        provider=get_provider().name,
    )
    await _event(
        organization_id,
        "trial_started",
        to_plan_id=plan.id,
        actor_user_id=actor_user_id,
    )
    return sub


async def change_plan(
    organization_id: int,
    plan_code: str,
    actor_user_id: int | None,
    *,
    as_platform: bool = False,
) -> Any:
    """Move to another plan now. The customer path needs a provider that can charge; the
    platform path (``as_platform``) records an invoiced or complimentary plan."""
    plan = await _plan(plan_code)
    provider = get_provider()
    if not as_platform and provider.name == "manual" and plan.price_minor:
        raise PlanError(
            "change_through_platform",
            "Plan changes are handled by Ringent for now. Send a billing request and we will switch your plan.",
            409,
        )
    ent = await entitlement(organization_id)
    await assert_fits(organization_id, plan)
    now = _now()
    paid = await provider.charge(organization_id, plan)
    if not paid.ok and not as_platform:
        raise PlanError("payment_failed", paid.message or "Payment failed.", 402)
    start, end = _new_period(plan, now)
    sub = await db_client.save_subscription(
        organization_id,
        plan_id=plan.id,
        status=ACTIVE,
        trial_ends_at=None,
        current_period_start=start,
        current_period_end=end,
        cancel_at_period_end=False,
        cancelled_at=None,
        provider=provider.name,
        provider_ref=paid.ref,
    )
    await _event(
        organization_id,
        "plan_changed",
        from_plan_id=ent[1].id if ent else None,
        to_plan_id=plan.id,
        actor_user_id=actor_user_id,
        amount_minor=plan.price_minor if paid.ok else None,
        details={
            "by": "platform" if as_platform else "customer",
            "provider": provider.name,
        },
    )
    return sub


async def cancel(
    organization_id: int, actor_user_id: int | None, *, immediately: bool = False
) -> Any:
    ent = await entitlement(organization_id)
    if ent is None:
        raise PlanError("no_subscription", "There is no subscription to cancel.", 404)
    sub, plan = ent
    if sub.status in (CANCELLED, EXPIRED):
        raise PlanError(
            "already_cancelled", "The subscription is already cancelled.", 409
        )
    await get_provider(sub.provider).cancel(sub.provider_ref)
    if immediately:
        saved = await db_client.save_subscription(
            organization_id,
            status=CANCELLED,
            cancelled_at=_now(),
            cancel_at_period_end=False,
        )
        await _event(
            organization_id,
            "cancelled",
            from_plan_id=plan.id,
            actor_user_id=actor_user_id,
        )
        return saved
    saved = await db_client.save_subscription(
        organization_id, cancel_at_period_end=True
    )
    await _event(
        organization_id,
        "cancel_scheduled",
        from_plan_id=plan.id,
        actor_user_id=actor_user_id,
    )
    return saved


async def resume(organization_id: int, actor_user_id: int | None) -> Any:
    ent = await entitlement(organization_id)
    if ent is None or not ent[0].cancel_at_period_end or not in_force(ent[0]):
        raise PlanError(
            "cannot_resume", "There is no scheduled cancellation to undo.", 409
        )
    saved = await db_client.save_subscription(
        organization_id, cancel_at_period_end=False
    )
    await _event(
        organization_id, "resumed", to_plan_id=ent[1].id, actor_user_id=actor_user_id
    )
    return saved


async def record_payment(
    organization_id: int, actor_user_id: int | None, amount_minor: int | None
) -> Any:
    """The platform records that an invoiced payment arrived: the period starts again."""
    ent = await entitlement(organization_id)
    if ent is None:
        raise PlanError(
            "no_subscription", "This organization has no subscription.", 404
        )
    sub, plan = ent
    start, end = _new_period(plan, _now())
    saved = await db_client.save_subscription(
        organization_id,
        status=ACTIVE,
        current_period_start=start,
        current_period_end=end,
        trial_ends_at=None,
        cancelled_at=None,
    )
    await _event(
        organization_id,
        "renewed",
        to_plan_id=plan.id,
        actor_user_id=actor_user_id,
        amount_minor=amount_minor,
        details={"by": "platform"},
    )
    return saved


async def process_due_subscriptions(now: datetime | None = None) -> dict[str, int]:
    """The renewal sweep: ends trials, cancels what was scheduled, renews or marks past due.
    Safe to run twice: a subscription it has handled is no longer due."""
    now = now or _now()
    counts = {"expired": 0, "cancelled": 0, "renewed": 0, "past_due": 0}
    for sub in await db_client.list_subscriptions_due(now):
        org = sub.organization_id
        plan = await db_client.get_plan(sub.plan_id)
        if plan is None:
            continue
        if sub.status == TRIALING:
            paid = await get_provider(sub.provider).charge(org, plan)
            if paid.ok:
                start, end = _new_period(plan, now)
                await db_client.save_subscription(
                    org,
                    status=ACTIVE,
                    trial_ends_at=None,
                    current_period_start=start,
                    current_period_end=end,
                    provider_ref=paid.ref,
                )
                await _event(
                    org,
                    "renewed",
                    to_plan_id=plan.id,
                    amount_minor=plan.price_minor,
                    details={"after": "trial"},
                )
                counts["renewed"] += 1
            else:
                await db_client.save_subscription(org, status=EXPIRED)
                await _event(org, "expired", from_plan_id=plan.id)
                counts["expired"] += 1
        elif sub.cancel_at_period_end:
            await db_client.save_subscription(
                org, status=CANCELLED, cancelled_at=now, cancel_at_period_end=False
            )
            await _event(
                org, "cancelled", from_plan_id=plan.id, details={"at": "period_end"}
            )
            counts["cancelled"] += 1
        else:
            paid = await get_provider(sub.provider).charge(org, plan)
            if paid.ok:
                start, end = _new_period(plan, sub.current_period_end or now)
                await db_client.save_subscription(
                    org,
                    status=ACTIVE,
                    current_period_start=start,
                    current_period_end=end,
                    provider_ref=paid.ref,
                )
                await _event(
                    org, "renewed", to_plan_id=plan.id, amount_minor=plan.price_minor
                )
                counts["renewed"] += 1
            elif sub.status != PAST_DUE:
                await db_client.save_subscription(org, status=PAST_DUE)
                await _event(
                    org,
                    "payment_failed",
                    to_plan_id=plan.id,
                    details={"message": paid.message},
                )
                counts["past_due"] += 1
            elif not in_force(sub, now):
                await db_client.save_subscription(org, status=EXPIRED)
                await _event(org, "expired", from_plan_id=plan.id)
                counts["expired"] += 1
    return counts
