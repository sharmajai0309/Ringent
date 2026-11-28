"""Gym operations that must be one transaction: membership lifecycle, freezes, payments,
sessions and bookings, attendance, and the figures the gym dashboard shows.

Everything runs inside the current business (api/db/business_scope.py filters and stamps),
and money here is what a member pays the gym, never the organization's Ringent billing.
Days are decided by the caller (``today``), so the gym's own time zone is the route's choice.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.exc import IntegrityError

from api.db.base_client import BaseDBClient
from api.db.business_context import current_business_id
from api.db.crm_client import RecordScope, _contact_scope
from api.db.crm_models import (
    CrmContactModel,
    GymMembershipModel,
    GymPlanModel,
)
from api.db.gym_models import (
    GymMemberProfileModel,
    GymMembershipEventModel,
    GymMembershipFreezeModel,
    GymPaymentModel,
)
from api.services.gym import rules


class GymConflict(Exception):
    """A request the current data refuses (overlap, full session, double check-in...)."""


class GymNotFound(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _money(value) -> Decimal:
    return Decimal(str(value or 0))


def _bid() -> int:
    business_id = current_business_id()
    if business_id is None:
        raise RuntimeError("gym operations need a business")
    return business_id


def state_clause(state: str, today: date, expiring_days: int, on_hold):
    """SQL for a membership state, the same decision as ``rules.membership_state``."""
    M = GymMembershipModel
    live = M.status != "cancelled"
    if state == "cancelled":
        return M.status == "cancelled"
    if state == "on_hold":
        return and_(live, or_(M.status == "frozen", on_hold))
    base = and_(live, M.status != "frozen", ~on_hold)
    if state == "upcoming":
        return and_(base, M.starts_on > today)
    if state == "expired":
        return and_(base, M.starts_on <= today, M.ends_on < today)
    if state == "expiring_soon":
        return and_(
            base,
            M.starts_on <= today,
            M.ends_on >= today,
            M.ends_on <= today + timedelta(days=expiring_days),
        )
    if state == "active":
        return and_(
            base,
            M.starts_on <= today,
            M.ends_on > today + timedelta(days=expiring_days),
        )
    raise ValueError(state)


def on_hold_today(today: date):
    F = GymMembershipFreezeModel
    return exists().where(
        F.membership_id == GymMembershipModel.id,
        F.status == "approved",
        F.starts_on <= today,
        F.ends_on >= today,
    )


class GymClient(BaseDBClient):
    # ------------------------------------------------------------------ profiles

    async def _next_member_code(self, session, business_id: int) -> str:
        await session.execute(select(func.pg_advisory_xact_lock(business_id)))
        highest = (
            await session.execute(
                select(
                    func.max(func.substr(GymMemberProfileModel.member_code, 2))
                ).where(
                    GymMemberProfileModel.business_id == business_id,
                    GymMemberProfileModel.member_code.op("~")(r"^M[0-9]+$"),
                )
            )
        ).scalar_one_or_none()
        number = int(highest or 0) + 1
        return f"M{number:04d}"

    async def gym_ensure_profile(
        self, organization_id: int, contact_id: int, **fields: Any
    ) -> GymMemberProfileModel:
        """The member's profile; created with the next member code if it is missing.
        Given fields are applied to an existing profile too."""
        async with self.async_session() as session:
            profile = (
                await session.execute(
                    select(GymMemberProfileModel).where(
                        GymMemberProfileModel.contact_id == contact_id
                    )
                )
            ).scalar_one_or_none()
            if profile is None:
                profile = GymMemberProfileModel(
                    organization_id=organization_id,
                    contact_id=contact_id,
                    member_code=await self._next_member_code(session, _bid()),
                )
                session.add(profile)
            for key, value in fields.items():
                setattr(profile, key, value)
            await session.commit()
            await session.refresh(profile)
            return profile

    # ------------------------------------------------------------------ memberships

    async def gym_event(
        self,
        session,
        organization_id: int,
        membership_id: int,
        kind: str,
        summary: str,
        user_id: int | None,
        details: dict | None = None,
    ) -> None:
        session.add(
            GymMembershipEventModel(
                organization_id=organization_id,
                membership_id=membership_id,
                kind=kind,
                summary=summary[:300],
                details=details,
                actor_user_id=user_id,
            )
        )

    async def gym_create_membership(
        self,
        organization_id: int,
        *,
        contact_id: int,
        plan_id: int | None,
        starts_on: date,
        ends_on: date,
        price,
        discount=0,
        payment_status: str = "unpaid",
        notes: str | None = None,
        user_id: int | None = None,
        renewed_from_id: int | None = None,
        assigned_staff_id: int | None = None,
    ) -> GymMembershipModel:
        async with self.async_session() as session:
            membership = GymMembershipModel(
                organization_id=organization_id,
                contact_id=contact_id,
                plan_id=plan_id,
                starts_on=starts_on,
                ends_on=ends_on,
                original_ends_on=ends_on,
                price=price,
                discount=discount or 0,
                payment_status=payment_status,
                notes=notes,
                created_by_user_id=user_id,
                renewed_from_id=renewed_from_id,
                assigned_staff_id=assigned_staff_id,
            )
            session.add(membership)
            try:
                await session.flush()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict(
                    "Plan, trainer or member does not belong here."
                ) from e
            kind = "renewed" if renewed_from_id else "created"
            await self.gym_event(
                session,
                organization_id,
                membership.id,
                kind,
                f"Membership {kind}: {starts_on} to {ends_on}",
                user_id,
                {
                    "starts_on": str(starts_on),
                    "ends_on": str(ends_on),
                    "plan_id": plan_id,
                },
            )
            has_profile = (
                await session.execute(
                    select(GymMemberProfileModel.id).where(
                        GymMemberProfileModel.contact_id == contact_id
                    )
                )
            ).first()
            if has_profile is None:
                session.add(
                    GymMemberProfileModel(
                        organization_id=organization_id,
                        contact_id=contact_id,
                        member_code=await self._next_member_code(session, _bid()),
                        joined_on=starts_on,
                    )
                )
            await session.commit()
            await session.refresh(membership)
            return membership

    async def gym_get_membership(
        self, organization_id: int, membership_id: int
    ) -> GymMembershipModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(GymMembershipModel).where(
                        GymMembershipModel.id == membership_id,
                        GymMembershipModel.organization_id == organization_id,
                    )
                )
            ).scalar_one_or_none()

    async def gym_extend_membership(
        self,
        organization_id: int,
        membership_id: int,
        days: int,
        reason: str | None,
        user_id: int | None,
    ) -> GymMembershipModel:
        async with self.async_session() as session:
            m = await self._lock_membership(session, organization_id, membership_id)
            if m.status == "cancelled":
                raise GymConflict("A cancelled membership cannot be extended.")
            before = m.ends_on
            m.ends_on = before + timedelta(days=days)
            await self.gym_event(
                session,
                organization_id,
                m.id,
                "extended",
                f"Extended by {days} day(s): {before} to {m.ends_on}",
                user_id,
                {
                    "days": days,
                    "reason": reason,
                    "from": str(before),
                    "to": str(m.ends_on),
                },
            )
            await session.commit()
            await session.refresh(m)
            return m

    async def gym_cancel_membership(
        self,
        organization_id: int,
        membership_id: int,
        reason: str | None,
        user_id: int | None,
    ) -> GymMembershipModel:
        async with self.async_session() as session:
            m = await self._lock_membership(session, organization_id, membership_id)
            if m.status == "cancelled":
                raise GymConflict("This membership is already cancelled.")
            m.status = "cancelled"
            m.cancelled_at = _now()
            m.cancel_reason = (reason or "")[:300] or None
            freezes = (
                await session.execute(
                    select(GymMembershipFreezeModel).where(
                        GymMembershipFreezeModel.membership_id == m.id,
                        GymMembershipFreezeModel.status.in_(("requested", "approved")),
                    )
                )
            ).scalars()
            for f in freezes:
                f.status = "cancelled"
            await self.gym_event(
                session,
                organization_id,
                m.id,
                "cancelled",
                "Membership cancelled",
                user_id,
                {"reason": reason},
            )
            await session.commit()
            await session.refresh(m)
            return m

    async def _lock_membership(self, session, organization_id: int, membership_id: int):
        m = (
            await session.execute(
                select(GymMembershipModel)
                .where(
                    GymMembershipModel.id == membership_id,
                    GymMembershipModel.organization_id == organization_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if m is None:
            raise GymNotFound("Membership not found.")
        return m

    async def gym_membership_detail(
        self, organization_id: int, membership_id: int
    ) -> dict:
        async with self.async_session() as session:
            m = (
                await session.execute(
                    select(GymMembershipModel).where(
                        GymMembershipModel.id == membership_id,
                        GymMembershipModel.organization_id == organization_id,
                    )
                )
            ).scalar_one_or_none()
            if m is None:
                raise GymNotFound("Membership not found.")
            plan = await session.get(GymPlanModel, m.plan_id) if m.plan_id else None
            events = (
                (
                    await session.execute(
                        select(GymMembershipEventModel)
                        .where(GymMembershipEventModel.membership_id == m.id)
                        .order_by(GymMembershipEventModel.id.desc())
                    )
                )
                .scalars()
                .all()
            )
            freezes = (
                (
                    await session.execute(
                        select(GymMembershipFreezeModel)
                        .where(GymMembershipFreezeModel.membership_id == m.id)
                        .order_by(GymMembershipFreezeModel.starts_on.desc())
                    )
                )
                .scalars()
                .all()
            )
            paid = await self._net_paid(session, m.id)
            return {
                "membership": m,
                "plan": plan,
                "events": list(events),
                "freezes": list(freezes),
                "paid": paid,
            }

    async def _net_paid(self, session, membership_id: int) -> Decimal:
        P = GymPaymentModel
        total = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(case((P.kind == "refund", -P.amount), else_=P.amount)),
                        0,
                    )
                ).where(P.membership_id == membership_id)
            )
        ).scalar_one()
        return _money(total)

    # ------------------------------------------------------------------ freezes

    async def gym_freeze_usage(
        self, session, membership_id: int, exclude_id: int | None = None
    ) -> int:
        """Days used by requested and approved freezes (an ended freeze counts the days
        it really ran, which is what its stored ``days`` was set to when it ended)."""
        F = GymMembershipFreezeModel
        query = select(func.coalesce(func.sum(F.days), 0)).where(
            F.membership_id == membership_id,
            F.status.in_(("requested", "approved", "ended")),
        )
        if exclude_id is not None:
            query = query.where(F.id != exclude_id)
        return int((await session.execute(query)).scalar_one())

    async def gym_freeze_summary(
        self, organization_id: int, membership_id: int, policy: rules.FreezePolicy
    ) -> dict:
        async with self.async_session() as session:
            m = await self._lock_membership_readonly(
                session, organization_id, membership_id
            )
            plan = await session.get(GymPlanModel, m.plan_id) if m.plan_id else None
            allowance = rules.freeze_allowance(
                plan.freeze_days_allowed if plan else None, policy
            )
            used = await self.gym_freeze_usage(session, m.id)
            return {
                "allowance_days": allowance,
                "used_days": used,
                "remaining_days": max(allowance - used, 0),
            }

    async def _lock_membership_readonly(
        self, session, organization_id: int, membership_id: int
    ):
        m = (
            await session.execute(
                select(GymMembershipModel).where(
                    GymMembershipModel.id == membership_id,
                    GymMembershipModel.organization_id == organization_id,
                )
            )
        ).scalar_one_or_none()
        if m is None:
            raise GymNotFound("Membership not found.")
        return m

    async def gym_request_freeze(
        self,
        organization_id: int,
        membership_id: int,
        *,
        starts_on: date,
        ends_on: date,
        reason: str | None,
        user_id: int | None,
        policy: rules.FreezePolicy,
        today: date,
        approve: bool,
    ) -> GymMembershipFreezeModel:
        async with self.async_session() as session:
            m = await self._lock_membership(session, organization_id, membership_id)
            if m.status == "cancelled":
                raise GymConflict("A cancelled membership cannot be frozen.")
            plan = await session.get(GymPlanModel, m.plan_id) if m.plan_id else None
            allowance = rules.freeze_allowance(
                plan.freeze_days_allowed if plan else None, policy
            )
            used = await self.gym_freeze_usage(session, m.id)
            try:
                days = rules.validate_freeze(
                    membership_starts_on=m.starts_on,
                    membership_ends_on=m.ends_on,
                    freeze_starts_on=starts_on,
                    freeze_ends_on=ends_on,
                    used_days=used,
                    allowance_days=allowance,
                    today=today,
                    policy=policy,
                )
            except rules.RuleError as e:
                raise GymConflict(str(e)) from e
            freeze = GymMembershipFreezeModel(
                organization_id=organization_id,
                membership_id=m.id,
                starts_on=starts_on,
                ends_on=ends_on,
                days=days,
                reason=(reason or "")[:300] or None,
                status="requested",
                requested_by_user_id=user_id,
            )
            session.add(freeze)
            try:
                await session.flush()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict(
                    "This overlaps another freeze of the same membership."
                ) from e
            await self.gym_event(
                session,
                organization_id,
                m.id,
                "freeze_requested",
                f"Freeze requested: {starts_on} to {ends_on} ({days} day(s))",
                user_id,
                {"freeze_id": freeze.id, "reason": reason},
            )
            if approve:
                self._approve(m, freeze, policy, user_id)
                await self.gym_event(
                    session,
                    organization_id,
                    m.id,
                    "frozen",
                    f"Freeze approved: expiry now {m.ends_on}",
                    user_id,
                    {"freeze_id": freeze.id},
                )
            await session.commit()
            await session.refresh(freeze)
            return freeze

    def _approve(self, m, freeze, policy: rules.FreezePolicy, user_id) -> None:
        new_end, extended = rules.expiry_after_freeze(m.ends_on, freeze.days, policy)
        m.ends_on = new_end
        freeze.extended_days = extended
        freeze.status = "approved"
        freeze.decided_by_user_id = user_id
        freeze.decided_at = _now()

    async def _lock_freeze(self, session, organization_id: int, freeze_id: int):
        freeze = (
            await session.execute(
                select(GymMembershipFreezeModel)
                .where(
                    GymMembershipFreezeModel.id == freeze_id,
                    GymMembershipFreezeModel.organization_id == organization_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if freeze is None:
            raise GymNotFound("Freeze not found.")
        return freeze

    async def gym_decide_freeze(
        self,
        organization_id: int,
        freeze_id: int,
        *,
        approve: bool,
        user_id: int | None,
        policy: rules.FreezePolicy,
    ) -> GymMembershipFreezeModel:
        async with self.async_session() as session:
            freeze = await self._lock_freeze(session, organization_id, freeze_id)
            if freeze.status != "requested":
                raise GymConflict("This freeze has already been decided.")
            m = await self._lock_membership(
                session, organization_id, freeze.membership_id
            )
            if not approve:
                freeze.status = "rejected"
                freeze.decided_by_user_id = user_id
                freeze.decided_at = _now()
                await self.gym_event(
                    session,
                    organization_id,
                    m.id,
                    "freeze_rejected",
                    f"Freeze rejected: {freeze.starts_on} to {freeze.ends_on}",
                    user_id,
                    {"freeze_id": freeze.id},
                )
            else:
                if m.status == "cancelled":
                    raise GymConflict("A cancelled membership cannot be frozen.")
                plan = await session.get(GymPlanModel, m.plan_id) if m.plan_id else None
                allowance = rules.freeze_allowance(
                    plan.freeze_days_allowed if plan else None, policy
                )
                used = await self.gym_freeze_usage(session, m.id, exclude_id=freeze.id)
                if used + freeze.days > allowance:
                    raise GymConflict(
                        f"Only {max(allowance - used, 0)} freeze day(s) are left on this membership."
                    )
                self._approve(m, freeze, policy, user_id)
                await self.gym_event(
                    session,
                    organization_id,
                    m.id,
                    "frozen",
                    f"Freeze approved: expiry now {m.ends_on}",
                    user_id,
                    {"freeze_id": freeze.id},
                )
            await session.commit()
            await session.refresh(freeze)
            return freeze

    async def gym_end_freeze(
        self,
        organization_id: int,
        freeze_id: int,
        *,
        today: date,
        user_id: int | None,
        policy: rules.FreezePolicy,
    ) -> GymMembershipFreezeModel:
        """The member is back: an approved freeze that has started stops yesterday, and the
        days that were not used come off the extended expiry. A freeze that has not started
        yet, or is only requested, is cancelled instead."""
        async with self.async_session() as session:
            freeze = await self._lock_freeze(session, organization_id, freeze_id)
            m = await self._lock_membership(
                session, organization_id, freeze.membership_id
            )
            if freeze.status == "requested" or (
                freeze.status == "approved" and freeze.starts_on >= today
            ):
                if freeze.status == "approved":
                    m.ends_on = m.ends_on - timedelta(days=freeze.extended_days)
                freeze.status = "cancelled"
                freeze.extended_days = 0
                await self.gym_event(
                    session,
                    organization_id,
                    m.id,
                    "freeze_cancelled",
                    f"Freeze cancelled: expiry {m.ends_on}",
                    user_id,
                    {"freeze_id": freeze.id},
                )
            elif freeze.status == "approved":
                actual = min(max((today - freeze.starts_on).days, 1), freeze.days)
                new_end, kept = rules.expiry_after_early_end(
                    m.ends_on, freeze.extended_days, freeze.days, actual, policy
                )
                m.ends_on = new_end
                freeze.days = actual
                freeze.ends_on = freeze.starts_on + timedelta(days=actual - 1)
                freeze.extended_days = kept
                freeze.status = "ended"
                await self.gym_event(
                    session,
                    organization_id,
                    m.id,
                    "unfrozen",
                    f"Freeze ended after {actual} day(s): expiry now {m.ends_on}",
                    user_id,
                    {"freeze_id": freeze.id},
                )
            else:
                raise GymConflict("This freeze is not active.")
            await session.commit()
            await session.refresh(freeze)
            return freeze

    async def gym_list_freezes(
        self,
        organization_id: int,
        *,
        status: str | None = None,
        membership_id: int | None = None,
    ) -> list[tuple[GymMembershipFreezeModel, str | None, int]]:
        """Freezes with the member's name and contact id, newest first."""
        F = GymMembershipFreezeModel
        query = (
            select(F, CrmContactModel.name, CrmContactModel.id)
            .join(GymMembershipModel, GymMembershipModel.id == F.membership_id)
            .join(CrmContactModel, CrmContactModel.id == GymMembershipModel.contact_id)
            .where(F.organization_id == organization_id)
            .order_by(F.starts_on.desc(), F.id.desc())
            .limit(500)
        )
        if status:
            query = query.where(F.status == status)
        if membership_id:
            query = query.where(F.membership_id == membership_id)
        async with self.async_session() as session:
            return [
                (f, name, cid) for f, name, cid in (await session.execute(query)).all()
            ]

    # ------------------------------------------------------------------ payments

    async def gym_add_payment(
        self,
        organization_id: int,
        *,
        contact_id: int,
        membership_id: int | None,
        kind: str,
        amount,
        method: str,
        paid_on: date,
        reference: str | None,
        notes: str | None,
        user_id: int | None,
    ) -> GymPaymentModel:
        async with self.async_session() as session:
            m = None
            if membership_id is not None:
                m = await self._lock_membership(session, organization_id, membership_id)
                if m.contact_id != contact_id:
                    raise GymConflict("This membership belongs to another member.")
            if kind == "refund":
                if m is None:
                    raise GymConflict(
                        "A refund must name the membership it comes from."
                    )
                if _money(amount) > await self._net_paid(session, m.id):
                    raise GymConflict("A refund cannot be more than what was paid.")
            payment = GymPaymentModel(
                organization_id=organization_id,
                contact_id=contact_id,
                membership_id=membership_id,
                kind=kind,
                amount=amount,
                method=method,
                paid_on=paid_on,
                reference=reference,
                notes=notes,
                recorded_by_user_id=user_id,
            )
            session.add(payment)
            try:
                await session.flush()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict("Member or membership does not belong here.") from e
            if m is not None:
                paid = await self._net_paid(session, m.id)
                m.payment_status = rules.payment_status(
                    float(m.price) if m.price is not None else None,
                    float(m.discount or 0),
                    float(paid),
                )
                await self.gym_event(
                    session,
                    organization_id,
                    m.id,
                    "payment",
                    f"{kind.title()} of {amount} by {method}",
                    user_id,
                    {"payment_id": payment.id, "kind": kind, "amount": str(amount)},
                )
            await session.commit()
            await session.refresh(payment)
            return payment

    async def gym_list_payments(
        self,
        organization_id: int,
        *,
        contact_id: int | None = None,
        membership_id: int | None = None,
        start: date | None = None,
        end: date | None = None,
        limit: int = 200,
    ) -> list[GymPaymentModel]:
        P = GymPaymentModel
        conditions = [P.organization_id == organization_id]
        if contact_id:
            conditions.append(P.contact_id == contact_id)
        if membership_id:
            conditions.append(P.membership_id == membership_id)
        if start:
            conditions.append(P.paid_on >= start)
        if end:
            conditions.append(P.paid_on <= end)
        async with self.async_session() as session:
            return list(
                (
                    await session.execute(
                        select(P)
                        .where(*conditions)
                        .order_by(P.paid_on.desc(), P.id.desc())
                        .limit(limit)
                    )
                ).scalars()
            )

    async def gym_outstanding(
        self, organization_id: int, scope: RecordScope
    ) -> list[dict]:
        """Memberships that still owe money: price minus discount minus what was paid."""
        P, M = GymPaymentModel, GymMembershipModel
        paid = (
            select(
                P.membership_id.label("mid"),
                func.coalesce(
                    func.sum(case((P.kind == "refund", -P.amount), else_=P.amount)), 0
                ).label("paid"),
            )
            .where(P.membership_id.is_not(None))
            .group_by(P.membership_id)
            .subquery()
        )
        due = (
            func.coalesce(M.price, 0) - func.coalesce(M.discount, 0)
        ) - func.coalesce(paid.c.paid, 0)
        query = (
            select(M, CrmContactModel.name, CrmContactModel.phone, due.label("due"))
            .join(CrmContactModel, CrmContactModel.id == M.contact_id)
            .outerjoin(paid, paid.c.mid == M.id)
            .where(
                M.organization_id == organization_id,
                M.status != "cancelled",
                due > 0,
                CrmContactModel.deleted_at.is_(None),
            )
            .order_by(due.desc())
            .limit(500)
        )
        if scope.assigned_only:
            query = query.where(_contact_scope(scope))
        async with self.async_session() as session:
            return [
                {"membership": m, "name": name, "phone": phone, "due": _money(d)}
                for m, name, phone, d in (await session.execute(query)).all()
            ]
