"""Gym membership rules as plain functions (no database), so every date and day count can
be tested exhaustively.

Dates are inclusive on both ends: a 30-day plan starting on the 1st ends on the 30th.
A *freeze* pauses the membership clock and, by policy, pushes the expiry out by the days
frozen. An *absence* is a missed session and never changes the expiry; do not mix them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

PLAN_TYPE_DAYS = {"monthly": 30, "quarterly": 90, "half_yearly": 180, "annual": 365}
EXPIRING_SOON_DAYS = 7


class RuleError(ValueError):
    """A request that breaks a gym rule; the message is safe to show the user."""


@dataclass(frozen=True)
class FreezePolicy:
    """The gym's own freeze policy (stored in the business settings)."""

    allowance_days: int = 15  # per membership, unless the plan sets its own
    min_days: int = 1
    max_days_per_freeze: int | None = None
    requires_approval: bool = True
    extend_expiry: bool = True

    @classmethod
    def from_settings(cls, settings: dict | None) -> "FreezePolicy":
        raw = (settings or {}).get("freeze_policy") or {}
        base = cls()
        return cls(
            allowance_days=int(raw.get("allowance_days", base.allowance_days)),
            min_days=int(raw.get("min_days", base.min_days)),
            max_days_per_freeze=raw.get("max_days_per_freeze"),
            requires_approval=bool(
                raw.get("requires_approval", base.requires_approval)
            ),
            extend_expiry=bool(raw.get("extend_expiry", base.extend_expiry)),
        )

    def as_dict(self) -> dict:
        return {
            "allowance_days": self.allowance_days,
            "min_days": self.min_days,
            "max_days_per_freeze": self.max_days_per_freeze,
            "requires_approval": self.requires_approval,
            "extend_expiry": self.extend_expiry,
        }


def plan_end_date(starts_on: date, duration_days: int) -> date:
    if duration_days < 1:
        raise RuleError("A plan must last at least one day.")
    return starts_on + timedelta(days=duration_days - 1)


def inclusive_days(starts_on: date, ends_on: date) -> int:
    return (ends_on - starts_on).days + 1


def freeze_allowance(plan_days: int | None, policy: FreezePolicy) -> int:
    """Freeze days a membership may use in total: the plan's own number if it has one."""
    return plan_days if plan_days is not None else policy.allowance_days


def validate_freeze(
    *,
    membership_starts_on: date,
    membership_ends_on: date,
    freeze_starts_on: date,
    freeze_ends_on: date,
    used_days: int,
    allowance_days: int,
    today: date,
    policy: FreezePolicy,
) -> int:
    """Return the days of the freeze, or raise RuleError. ``used_days`` counts requested
    and approved freezes already on the membership; the database separately refuses an
    overlap."""
    if freeze_ends_on < freeze_starts_on:
        raise RuleError("The freeze must end on or after the day it starts.")
    if freeze_starts_on < today:
        raise RuleError("A freeze cannot start in the past.")
    if freeze_starts_on < membership_starts_on or freeze_ends_on > membership_ends_on:
        raise RuleError("The freeze must fall inside the membership period.")
    days = inclusive_days(freeze_starts_on, freeze_ends_on)
    if days < policy.min_days:
        raise RuleError(f"A freeze must be at least {policy.min_days} day(s).")
    if policy.max_days_per_freeze is not None and days > policy.max_days_per_freeze:
        raise RuleError(f"One freeze can be at most {policy.max_days_per_freeze} days.")
    remaining = allowance_days - used_days
    if days > remaining:
        raise RuleError(
            f"Only {max(remaining, 0)} freeze day(s) are left on this membership "
            f"(allowance {allowance_days}, used {used_days})."
        )
    return days


def expiry_after_freeze(
    ends_on: date, days: int, policy: FreezePolicy
) -> tuple[date, int]:
    """The new expiry and the days it was extended by."""
    if not policy.extend_expiry:
        return ends_on, 0
    return ends_on + timedelta(days=days), days


def expiry_after_early_end(
    ends_on: date,
    extended_days: int,
    planned_days: int,
    actual_days: int,
    policy: FreezePolicy,
) -> tuple[date, int]:
    """A freeze ended early: take back the days that were not used."""
    if not policy.extend_expiry or extended_days == 0:
        return ends_on, extended_days
    kept = min(actual_days, extended_days)
    return ends_on - timedelta(days=extended_days - kept), kept


def membership_state(
    *,
    status: str,
    starts_on: date,
    ends_on: date,
    today: date,
    on_hold: bool,
    expiring_days: int = EXPIRING_SOON_DAYS,
) -> str:
    """cancelled | on_hold | upcoming | expired | expiring_soon | active."""
    if status == "cancelled":
        return "cancelled"
    if on_hold or status == "frozen":
        return "on_hold"
    if starts_on > today:
        return "upcoming"
    if ends_on < today:
        return "expired"
    if (ends_on - today).days <= expiring_days:
        return "expiring_soon"
    return "active"


def payment_status(price: float | None, discount: float, paid: float) -> str:
    """unpaid | partial | paid (paid covers price minus discount; refunds are already netted)."""
    due = max((price or 0) - (discount or 0), 0)
    if due == 0:
        return "paid" if (price is not None) else "unpaid"
    if paid <= 0:
        return "unpaid"
    return "paid" if paid >= due else "partial"
