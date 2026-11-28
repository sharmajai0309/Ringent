"""Gym reads and daily operations: member lists and profiles, attendance, trainers,
sessions with bookings, and the dashboard (figures come from the rows, never invented).

Part of the gym data layer with gym_client.py; every query runs inside the current
business (api/db/business_scope.py).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, distinct, func, or_, select
from sqlalchemy.exc import IntegrityError

from api.services import clock
from api.db.base_client import BaseDBClient
from api.db.crm_client import BUSINESS_TZ, RecordScope, _contact_scope
from api.db.crm_models import (
    CrmAppointmentModel,
    CrmContactModel,
    CrmStaffModel,
    CrmStaffShiftModel,
    CrmStaffTimeOffModel,
    CrmTaskModel,
    GymAttendanceModel,
    GymMembershipModel,
    GymPlanModel,
)
from api.db.gym_client import (
    GymConflict,
    GymNotFound,
    _money,
)
from api.db.gym_models import (
    GymMemberProfileModel,
    GymMembershipFreezeModel,
    GymPaymentModel,
    GymSessionBookingModel,
    GymSessionModel,
)
from api.services.gym import rules

MEMBER_SORTS = {
    "name": CrmContactModel.name,
    "joined": GymMemberProfileModel.joined_on,
    "expiry": GymMembershipModel.ends_on,
    "code": GymMemberProfileModel.member_code,
}


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=BUSINESS_TZ)
    return start, start + timedelta(days=1)


class GymOpsClient(BaseDBClient):
    # ------------------------------------------------------------------ members

    def _current_membership(self):
        """One row per member: the latest membership that is not cancelled, else the latest."""
        M = GymMembershipModel
        return (
            select(M)
            .distinct(M.contact_id)
            .order_by(
                M.contact_id, (M.status == "cancelled"), M.ends_on.desc(), M.id.desc()
            )
            .subquery()
        )

    async def gym_list_members(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        today: date,
        q: str | None = None,
        state: str | None = None,
        trainer_id: int | None = None,
        sort: str = "name",
        descending: bool = False,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        cur = self._current_membership()
        P, C = GymMemberProfileModel, CrmContactModel
        hold = (
            select(GymMembershipFreezeModel.id)
            .where(
                GymMembershipFreezeModel.membership_id == cur.c.id,
                GymMembershipFreezeModel.status == "approved",
                GymMembershipFreezeModel.starts_on <= today,
                GymMembershipFreezeModel.ends_on >= today,
            )
            .exists()
        )
        conditions = [
            C.organization_id == organization_id,
            C.deleted_at.is_(None),
            or_(P.id.is_not(None), cur.c.id.is_not(None)),
        ]
        if scope.assigned_only:
            conditions.append(_contact_scope(scope))
        if q:
            like = f"%{q.strip()}%"
            conditions.append(
                or_(
                    C.name.ilike(like),
                    C.phone.ilike(like),
                    C.phone_normalized.ilike(like),
                    P.member_code.ilike(like),
                    C.email.ilike(like),
                )
            )
        if trainer_id:
            conditions.append(P.assigned_trainer_id == trainer_id)
        if state:
            if state == "no_membership":
                conditions.append(cur.c.id.is_(None))
            else:
                live = cur.c.status != "cancelled"
                held = or_(cur.c.status == "frozen", hold)
                expiring = rules.EXPIRING_SOON_DAYS
                clause = {
                    "cancelled": cur.c.status == "cancelled",
                    "on_hold": and_(live, held),
                    "upcoming": and_(live, ~held, cur.c.starts_on > today),
                    "expired": and_(
                        live, ~held, cur.c.starts_on <= today, cur.c.ends_on < today
                    ),
                    "expiring_soon": and_(
                        live,
                        ~held,
                        cur.c.starts_on <= today,
                        cur.c.ends_on >= today,
                        cur.c.ends_on <= today + timedelta(days=expiring),
                    ),
                    "active": and_(
                        live,
                        ~held,
                        cur.c.starts_on <= today,
                        cur.c.ends_on > today + timedelta(days=expiring),
                    ),
                }.get(state)
                if clause is None:
                    raise GymConflict("Unknown membership state.")
                conditions.append(clause)
        base = (
            select(
                C.id.label("contact_id"),
                C.name,
                C.phone,
                C.email,
                C.lifecycle,
                C.assigned_user_id,
                P.id.label("profile_id"),
                P.member_code,
                P.joined_on,
                P.assigned_trainer_id,
                CrmStaffModel.name.label("trainer_name"),
                cur.c.id.label("membership_id"),
                cur.c.plan_id,
                GymPlanModel.name.label("plan_name"),
                cur.c.starts_on,
                cur.c.ends_on,
                cur.c.status.label("membership_status"),
                cur.c.payment_status,
                cur.c.price,
                cur.c.discount,
                hold.label("on_hold"),
            )
            .select_from(C)
            .outerjoin(P, P.contact_id == C.id)
            .outerjoin(cur, cur.c.contact_id == C.id)
            .outerjoin(GymPlanModel, GymPlanModel.id == cur.c.plan_id)
            .outerjoin(CrmStaffModel, CrmStaffModel.id == P.assigned_trainer_id)
            .where(*conditions)
        )
        sort_col = {
            "name": C.name,
            "joined": P.joined_on,
            "expiry": cur.c.ends_on,
            "code": P.member_code,
        }.get(sort, C.name)
        order = (
            sort_col.desc().nulls_last() if descending else sort_col.asc().nulls_last()
        )
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(C)
                    .outerjoin(P, P.contact_id == C.id)
                    .outerjoin(cur, cur.c.contact_id == C.id)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = [
                dict(r._mapping)
                for r in (
                    await session.execute(
                        base.order_by(order, C.id).limit(limit).offset(offset)
                    )
                ).all()
            ]
        return rows, total

    async def gym_member_core(
        self, organization_id: int, contact_id: int, today: date
    ) -> dict | None:
        """Everything the member page needs from the database in one place."""
        P, C, M = GymMemberProfileModel, CrmContactModel, GymMembershipModel
        async with self.async_session() as session:
            contact = (
                await session.execute(
                    select(C).where(
                        C.id == contact_id,
                        C.organization_id == organization_id,
                        C.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if contact is None:
                return None
            profile = (
                await session.execute(select(P).where(P.contact_id == contact_id))
            ).scalar_one_or_none()
            trainer = (
                await session.get(CrmStaffModel, profile.assigned_trainer_id)
                if profile and profile.assigned_trainer_id
                else None
            )
            memberships = (
                await session.execute(
                    select(M, GymPlanModel.name)
                    .outerjoin(GymPlanModel, GymPlanModel.id == M.plan_id)
                    .where(M.contact_id == contact_id)
                    .order_by(M.starts_on.desc(), M.id.desc())
                )
            ).all()
            held = {
                mid
                for (mid,) in (
                    await session.execute(
                        select(GymMembershipFreezeModel.membership_id).where(
                            GymMembershipFreezeModel.membership_id.in_(
                                [m.id for m, _ in memberships] or [0]
                            ),
                            GymMembershipFreezeModel.status == "approved",
                            GymMembershipFreezeModel.starts_on <= today,
                            GymMembershipFreezeModel.ends_on >= today,
                        )
                    )
                )
            }
            start, _ = _day_bounds(today - timedelta(days=30))
            visits_30 = (
                await session.execute(
                    select(
                        func.count(
                            distinct(
                                func.date(
                                    func.timezone(
                                        "Asia/Kolkata", GymAttendanceModel.checked_in_at
                                    )
                                )
                            )
                        )
                    ).where(
                        GymAttendanceModel.contact_id == contact_id,
                        GymAttendanceModel.checked_in_at >= start,
                    )
                )
            ).scalar_one()
            visits_total, last_visit = (
                await session.execute(
                    select(
                        func.count(), func.max(GymAttendanceModel.checked_in_at)
                    ).where(GymAttendanceModel.contact_id == contact_id)
                )
            ).one()
            absences = (
                await session.execute(
                    select(func.count()).where(
                        GymSessionBookingModel.contact_id == contact_id,
                        GymSessionBookingModel.status == "absent",
                    )
                )
            ).scalar_one()
            payments = (
                (
                    await session.execute(
                        select(GymPaymentModel)
                        .where(GymPaymentModel.contact_id == contact_id)
                        .order_by(
                            GymPaymentModel.paid_on.desc(), GymPaymentModel.id.desc()
                        )
                        .limit(100)
                    )
                )
                .scalars()
                .all()
            )
            appointments = (
                (
                    await session.execute(
                        select(CrmAppointmentModel)
                        .where(CrmAppointmentModel.contact_id == contact_id)
                        .order_by(CrmAppointmentModel.starts_at.desc())
                        .limit(20)
                    )
                )
                .scalars()
                .all()
            )
            tasks = (
                (
                    await session.execute(
                        select(CrmTaskModel)
                        .where(CrmTaskModel.contact_id == contact_id)
                        .order_by(
                            CrmTaskModel.status, CrmTaskModel.due_at.asc().nulls_last()
                        )
                        .limit(20)
                    )
                )
                .scalars()
                .all()
            )
            return {
                "contact": contact,
                "profile": profile,
                "trainer": trainer,
                "memberships": [
                    (m, plan_name, m.id in held) for m, plan_name in memberships
                ],
                "visits_30d": visits_30,
                "visits_total": visits_total,
                "last_visit": last_visit,
                "absences": absences,
                "payments": list(payments),
                "appointments": list(appointments),
                "tasks": list(tasks),
            }

    async def gym_bulk_assign_trainer(
        self,
        organization_id: int,
        contact_ids: list[int],
        trainer_id: int | None,
        scope: RecordScope,
    ) -> int:
        """Set the trainer of many members; members outside the caller's scope are skipped."""
        from api.db.gym_client import GymClient  # noqa: F401  (documentation of the pair)

        async with self.async_session() as session:
            allowed = (
                (
                    await session.execute(
                        select(CrmContactModel.id).where(
                            CrmContactModel.organization_id == organization_id,
                            CrmContactModel.id.in_(contact_ids),
                            CrmContactModel.deleted_at.is_(None),
                            *([_contact_scope(scope)] if scope.assigned_only else []),
                        )
                    )
                )
                .scalars()
                .all()
            )
            changed = 0
            for cid in allowed:
                profile = (
                    await session.execute(
                        select(GymMemberProfileModel).where(
                            GymMemberProfileModel.contact_id == cid
                        )
                    )
                ).scalar_one_or_none()
                if profile is None:
                    continue  # only members with a profile can have a trainer
                profile.assigned_trainer_id = trainer_id
                changed += 1
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict(
                    "That trainer does not belong to this business."
                ) from e
            return changed

    # ------------------------------------------------------------------ attendance

    async def gym_check_in(
        self,
        organization_id: int,
        contact_id: int,
        *,
        today: date,
        staff_id: int | None,
        user_id: int | None,
        source: str = "desk",
        session_id: int | None = None,
    ) -> GymAttendanceModel:
        start, end = _day_bounds(today)
        async with self.async_session() as session:
            open_visit = (
                await session.execute(
                    select(GymAttendanceModel.id).where(
                        GymAttendanceModel.contact_id == contact_id,
                        GymAttendanceModel.checked_in_at >= start,
                        GymAttendanceModel.checked_in_at < end,
                        GymAttendanceModel.checked_out_at.is_(None),
                    )
                )
            ).first()
            if open_visit is not None and session_id is None:
                raise GymConflict(
                    "This member is already checked in today. Check them out first."
                )
            row = GymAttendanceModel(
                organization_id=organization_id,
                contact_id=contact_id,
                staff_id=staff_id,
                recorded_by_user_id=user_id,
                source=source,
                session_id=session_id,
                # virtual time only in tests; otherwise the column default (real now) applies
                **({"checked_in_at": clock.now()} if clock.is_virtual() else {}),
            )
            session.add(row)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict("Member or trainer does not belong here.") from e
            await session.refresh(row)
            return row

    async def gym_check_out(
        self, organization_id: int, attendance_id: int
    ) -> GymAttendanceModel:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(GymAttendanceModel)
                    .where(
                        GymAttendanceModel.id == attendance_id,
                        GymAttendanceModel.organization_id == organization_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                raise GymNotFound("Check-in not found.")
            if row.checked_out_at is not None:
                raise GymConflict("Already checked out.")
            row.checked_out_at = clock.now()
            await session.commit()
            await session.refresh(row)
            return row

    async def gym_attendance_day(
        self, organization_id: int, day: date, scope: RecordScope
    ) -> list[tuple[GymAttendanceModel, str | None, str | None]]:
        start, end = _day_bounds(day)
        query = (
            select(
                GymAttendanceModel,
                CrmContactModel.name,
                GymMemberProfileModel.member_code,
            )
            .join(CrmContactModel, CrmContactModel.id == GymAttendanceModel.contact_id)
            .outerjoin(
                GymMemberProfileModel,
                GymMemberProfileModel.contact_id == CrmContactModel.id,
            )
            .where(
                GymAttendanceModel.organization_id == organization_id,
                GymAttendanceModel.checked_in_at >= start,
                GymAttendanceModel.checked_in_at < end,
            )
            .order_by(GymAttendanceModel.checked_in_at.desc())
            .limit(500)
        )
        if scope.assigned_only:
            query = query.where(_contact_scope(scope))
        async with self.async_session() as session:
            return [(a, n, c) for a, n, c in (await session.execute(query)).all()]

    async def gym_attendance_summary(
        self, organization_id: int, first: date, last: date, scope: RecordScope
    ) -> list[dict]:
        """Check-ins and distinct members per day, for the days that have any."""
        start, _ = _day_bounds(first)
        _, end = _day_bounds(last)
        day = func.date(func.timezone("Asia/Kolkata", GymAttendanceModel.checked_in_at))
        query = (
            select(
                day.label("day"),
                func.count().label("visits"),
                func.count(distinct(GymAttendanceModel.contact_id)).label("members"),
            )
            .join(CrmContactModel, CrmContactModel.id == GymAttendanceModel.contact_id)
            .where(
                GymAttendanceModel.organization_id == organization_id,
                GymAttendanceModel.checked_in_at >= start,
                GymAttendanceModel.checked_in_at < end,
            )
            .group_by(day)
            .order_by(day)
        )
        if scope.assigned_only:
            query = query.where(_contact_scope(scope))
        async with self.async_session() as session:
            return [
                {"day": d, "visits": v, "members": m}
                for d, v, m in (await session.execute(query)).all()
            ]

    async def gym_member_calendar(
        self, organization_id: int, contact_id: int, month_start: date, month_end: date
    ) -> dict:
        start, _ = _day_bounds(month_start)
        _, end = _day_bounds(month_end)
        day = func.date(func.timezone("Asia/Kolkata", GymAttendanceModel.checked_in_at))
        async with self.async_session() as session:
            days = [
                d
                for (d,) in await session.execute(
                    select(distinct(day))
                    .where(
                        GymAttendanceModel.organization_id == organization_id,
                        GymAttendanceModel.contact_id == contact_id,
                        GymAttendanceModel.checked_in_at >= start,
                        GymAttendanceModel.checked_in_at < end,
                    )
                    .order_by(day)
                )
            ]
            absent = [
                s
                for (s,) in await session.execute(
                    select(GymSessionModel.starts_at)
                    .join(
                        GymSessionBookingModel,
                        GymSessionBookingModel.session_id == GymSessionModel.id,
                    )
                    .where(
                        GymSessionBookingModel.contact_id == contact_id,
                        GymSessionBookingModel.status == "absent",
                        GymSessionModel.starts_at >= start,
                        GymSessionModel.starts_at < end,
                    )
                )
            ]
            return {"attended_days": days, "absent_sessions": absent}

    # ------------------------------------------------------------------ trainers

    async def gym_trainers(self, organization_id: int, today: date) -> list[dict]:
        S = CrmStaffModel
        start, end = _day_bounds(today)
        weekday = today.weekday()
        async with self.async_session() as session:
            staff = (
                (
                    await session.execute(
                        select(S)
                        .where(S.organization_id == organization_id)
                        .order_by(S.active.desc(), S.name)
                    )
                )
                .scalars()
                .all()
            )
            out = []
            for s in staff:
                members = (
                    await session.execute(
                        select(func.count()).where(
                            GymMemberProfileModel.assigned_trainer_id == s.id
                        )
                    )
                ).scalar_one()
                sessions_today = (
                    await session.execute(
                        select(func.count()).where(
                            GymSessionModel.staff_id == s.id,
                            GymSessionModel.status == "scheduled",
                            GymSessionModel.starts_at >= start,
                            GymSessionModel.starts_at < end,
                        )
                    )
                ).scalar_one()
                booked_today = (
                    await session.execute(
                        select(func.count()).where(
                            CrmAppointmentModel.staff_id == s.id,
                            CrmAppointmentModel.status == "booked",
                            CrmAppointmentModel.starts_at >= start,
                            CrmAppointmentModel.starts_at < end,
                        )
                    )
                ).scalar_one()
                shifts = (
                    await session.execute(
                        select(
                            CrmStaffShiftModel.start_time, CrmStaffShiftModel.end_time
                        )
                        .where(
                            CrmStaffShiftModel.staff_id == s.id,
                            CrmStaffShiftModel.weekday == weekday,
                        )
                        .order_by(CrmStaffShiftModel.start_time)
                    )
                ).all()
                on_leave = (
                    await session.execute(
                        select(func.count()).where(
                            CrmStaffTimeOffModel.staff_id == s.id,
                            CrmStaffTimeOffModel.starts_at < end,
                            CrmStaffTimeOffModel.ends_at > start,
                        )
                    )
                ).scalar_one()
                out.append(
                    {
                        "staff": s,
                        "assigned_members": members,
                        "sessions_today": sessions_today,
                        "appointments_today": booked_today,
                        "shifts_today": [(a, b) for a, b in shifts],
                        "on_leave_today": on_leave > 0,
                        "available_today": bool(s.active and shifts and on_leave == 0),
                    }
                )
            return out

    # ------------------------------------------------------------------ sessions

    async def gym_create_session(
        self, organization_id: int, *, user_id: int | None, **values
    ) -> GymSessionModel:
        async with self.async_session() as session:
            staff_id = values.get("staff_id")
            if staff_id is not None:
                clash = (
                    await session.execute(
                        select(CrmAppointmentModel.id).where(
                            CrmAppointmentModel.staff_id == staff_id,
                            CrmAppointmentModel.status == "booked",
                            CrmAppointmentModel.starts_at < values["ends_at"],
                            CrmAppointmentModel.ends_at > values["starts_at"],
                        )
                    )
                ).first()
                if clash is not None:
                    raise GymConflict("The trainer has an appointment at that time.")
                off = (
                    await session.execute(
                        select(CrmStaffTimeOffModel.id).where(
                            CrmStaffTimeOffModel.staff_id == staff_id,
                            CrmStaffTimeOffModel.starts_at < values["ends_at"],
                            CrmStaffTimeOffModel.ends_at > values["starts_at"],
                        )
                    )
                ).first()
                if off is not None:
                    raise GymConflict("The trainer is on leave at that time.")
            row = GymSessionModel(
                organization_id=organization_id, created_by_user_id=user_id, **values
            )
            session.add(row)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                text = str(getattr(e.orig, "constraint_name", "") or e.orig)
                if "overlap" in text:
                    raise GymConflict(
                        "The trainer already runs another session at that time."
                    ) from e
                raise GymConflict(
                    "The trainer does not belong to this business."
                ) from e
            await session.refresh(row)
            return row

    async def gym_get_session(
        self, organization_id: int, session_id: int
    ) -> GymSessionModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(GymSessionModel).where(
                        GymSessionModel.id == session_id,
                        GymSessionModel.organization_id == organization_id,
                    )
                )
            ).scalar_one_or_none()

    async def gym_update_session(
        self, organization_id: int, session_id: int, **changes
    ) -> GymSessionModel:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(GymSessionModel)
                    .where(
                        GymSessionModel.id == session_id,
                        GymSessionModel.organization_id == organization_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                raise GymNotFound("Session not found.")
            if row.status != "scheduled" and set(changes) - {"notes"}:
                raise GymConflict("Only a scheduled session can be changed.")
            for key, value in changes.items():
                setattr(row, key, value)
            if row.starts_at >= row.ends_at:
                raise GymConflict("A session must end after it starts.")
            if "capacity" in changes:
                booked = (
                    await session.execute(
                        select(func.count()).where(
                            GymSessionBookingModel.session_id == row.id,
                            GymSessionBookingModel.status.in_(("booked", "attended")),
                        )
                    )
                ).scalar_one()
                if row.capacity < booked:
                    raise GymConflict(
                        f"{booked} members are already booked; capacity cannot go below that."
                    )
            if changes.get("status") == "cancelled":
                bookings = (
                    await session.execute(
                        select(GymSessionBookingModel).where(
                            GymSessionBookingModel.session_id == row.id,
                            GymSessionBookingModel.status == "booked",
                        )
                    )
                ).scalars()
                for b in bookings:
                    b.status = "cancelled"
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict(
                    "The trainer already runs another session at that time."
                ) from e
            await session.refresh(row)
            return row

    async def gym_list_sessions(
        self,
        organization_id: int,
        start: datetime,
        end: datetime,
        *,
        staff_id: int | None = None,
        kind: str | None = None,
    ) -> list[dict]:
        S, B = GymSessionModel, GymSessionBookingModel
        booked = (
            select(B.session_id.label("sid"), func.count().label("n"))
            .where(B.status.in_(("booked", "attended")))
            .group_by(B.session_id)
            .subquery()
        )
        query = (
            select(S, CrmStaffModel.name, func.coalesce(booked.c.n, 0))
            .outerjoin(CrmStaffModel, CrmStaffModel.id == S.staff_id)
            .outerjoin(booked, booked.c.sid == S.id)
            .where(
                S.organization_id == organization_id,
                S.starts_at >= start,
                S.starts_at < end,
            )
            .order_by(S.starts_at)
            .limit(500)
        )
        if staff_id:
            query = query.where(S.staff_id == staff_id)
        if kind:
            query = query.where(S.kind == kind)
        async with self.async_session() as session:
            return [
                {"session": s, "trainer": name, "booked": n}
                for s, name, n in (await session.execute(query)).all()
            ]

    async def gym_session_bookings(
        self, organization_id: int, session_id: int
    ) -> list[tuple[GymSessionBookingModel, str | None]]:
        B = GymSessionBookingModel
        async with self.async_session() as session:
            return [
                (b, name)
                for b, name in (
                    await session.execute(
                        select(B, CrmContactModel.name)
                        .join(CrmContactModel, CrmContactModel.id == B.contact_id)
                        .where(
                            B.session_id == session_id,
                            B.organization_id == organization_id,
                        )
                        .order_by(B.id)
                    )
                ).all()
            ]

    async def gym_book_session(
        self,
        organization_id: int,
        session_id: int,
        contact_id: int,
        user_id: int | None,
    ) -> GymSessionBookingModel:
        """One transaction: lock the session, refuse a full or closed one, refuse a repeat."""
        async with self.async_session() as session:
            s = (
                await session.execute(
                    select(GymSessionModel)
                    .where(
                        GymSessionModel.id == session_id,
                        GymSessionModel.organization_id == organization_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if s is None:
                raise GymNotFound("Session not found.")
            if s.status != "scheduled":
                raise GymConflict("This session is not open for booking.")
            B = GymSessionBookingModel
            existing = (
                await session.execute(
                    select(B).where(B.session_id == s.id, B.contact_id == contact_id)
                )
            ).scalar_one_or_none()
            taken = (
                await session.execute(
                    select(func.count()).where(
                        B.session_id == s.id, B.status.in_(("booked", "attended"))
                    )
                )
            ).scalar_one()
            if existing is not None and existing.status in ("booked", "attended"):
                raise GymConflict("This member is already booked.")
            if taken >= s.capacity:
                raise GymConflict("This session is full.")
            if existing is not None:  # a cancelled or absent booking is reopened
                existing.status, existing.marked_at, existing.booked_by_user_id = (
                    "booked",
                    None,
                    user_id,
                )
                booking = existing
            else:
                booking = B(
                    organization_id=organization_id,
                    session_id=s.id,
                    contact_id=contact_id,
                    booked_by_user_id=user_id,
                )
                session.add(booking)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise GymConflict("Member does not belong to this business.") from e
            await session.refresh(booking)
            return booking

    async def gym_mark_booking(
        self,
        organization_id: int,
        booking_id: int,
        status: str,
        user_id: int | None,
        today: date,
    ) -> GymSessionBookingModel:
        async with self.async_session() as session:
            B = GymSessionBookingModel
            b = (
                await session.execute(
                    select(B)
                    .where(B.id == booking_id, B.organization_id == organization_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if b is None:
                raise GymNotFound("Booking not found.")
            was = b.status
            if was == status:
                return b
            b.status = status
            b.marked_at = clock.now()
            if status == "attended":
                s = await session.get(GymSessionModel, b.session_id)
                session.add(
                    GymAttendanceModel(
                        organization_id=organization_id,
                        contact_id=b.contact_id,
                        staff_id=s.staff_id if s else None,
                        recorded_by_user_id=user_id,
                        source="desk",
                        session_id=b.session_id,
                    )
                )
            await session.commit()
            await session.refresh(b)
            return b

    # ------------------------------------------------------------------ dashboard

    async def gym_overview(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        today: date,
        first: date,
        last: date,
        with_money: bool,
    ) -> dict:
        """Every figure is counted from the rows. ``first``..``last`` is the period for
        "new" and revenue figures; the rest are as of ``today``."""
        C, M, P = CrmContactModel, GymMembershipModel, GymMemberProfileModel
        t_start, t_end = _day_bounds(today)
        p_start, _ = _day_bounds(first)
        _, p_end = _day_bounds(last)
        cur = self._current_membership()
        hold = (
            select(GymMembershipFreezeModel.id)
            .where(
                GymMembershipFreezeModel.membership_id == cur.c.id,
                GymMembershipFreezeModel.status == "approved",
                GymMembershipFreezeModel.starts_on <= today,
                GymMembershipFreezeModel.ends_on >= today,
            )
            .exists()
        )
        contact_ok = [C.organization_id == organization_id, C.deleted_at.is_(None)]
        if scope.assigned_only:
            contact_ok.append(_contact_scope(scope))
        scoped_ids = select(C.id).where(*contact_ok)
        expiring = rules.EXPIRING_SOON_DAYS
        live = cur.c.status != "cancelled"
        held = or_(cur.c.status == "frozen", hold)
        async with self.async_session() as session:

            async def count(query) -> int:
                return int((await session.execute(query)).scalar_one())

            def members_where(*extra):
                return (
                    select(func.count())
                    .select_from(cur)
                    .join(C, C.id == cur.c.contact_id)
                    .where(*contact_ok, *extra)
                )

            active = await count(
                members_where(
                    live, ~held, cur.c.starts_on <= today, cur.c.ends_on >= today
                )
            )
            expiring_n = await count(
                members_where(
                    live,
                    ~held,
                    cur.c.starts_on <= today,
                    cur.c.ends_on >= today,
                    cur.c.ends_on <= today + timedelta(days=expiring),
                )
            )
            expired = await count(
                members_where(
                    live, ~held, cur.c.starts_on <= today, cur.c.ends_on < today
                )
            )
            on_hold = await count(members_where(live, held))
            upcoming = await count(members_where(live, ~held, cur.c.starts_on > today))
            new_members = await count(
                select(func.count())
                .select_from(P)
                .join(C, C.id == P.contact_id)
                .where(*contact_ok, P.joined_on >= first, P.joined_on <= last)
            )
            trial_enquiries = await count(
                select(func.count(distinct(CrmAppointmentModel.contact_id))).where(
                    CrmAppointmentModel.contact_id.in_(scoped_ids),
                    CrmAppointmentModel.kind == "trial",
                    CrmAppointmentModel.status == "booked",
                    CrmAppointmentModel.starts_at >= t_start,
                )
            )
            appts_today = await count(
                select(func.count()).where(
                    CrmAppointmentModel.contact_id.in_(scoped_ids),
                    CrmAppointmentModel.status == "booked",
                    CrmAppointmentModel.starts_at >= t_start,
                    CrmAppointmentModel.starts_at < t_end,
                )
            )
            attendance_today = await count(
                select(func.count(distinct(GymAttendanceModel.contact_id))).where(
                    GymAttendanceModel.contact_id.in_(scoped_ids),
                    GymAttendanceModel.checked_in_at >= t_start,
                    GymAttendanceModel.checked_in_at < t_end,
                )
            )
            follow_ups = await count(
                select(func.count()).where(
                    CrmTaskModel.organization_id == organization_id,
                    CrmTaskModel.status == "open",
                    *(
                        [
                            or_(
                                CrmTaskModel.assigned_user_id == scope.user_id,
                                CrmTaskModel.created_by_user_id == scope.user_id,
                            )
                        ]
                        if scope.assigned_only
                        else []
                    ),
                )
            )
            overdue_follow_ups = await count(
                select(func.count()).where(
                    CrmTaskModel.organization_id == organization_id,
                    CrmTaskModel.status == "open",
                    CrmTaskModel.due_at < clock.now(),
                    *(
                        [
                            or_(
                                CrmTaskModel.assigned_user_id == scope.user_id,
                                CrmTaskModel.created_by_user_id == scope.user_id,
                            )
                        ]
                        if scope.assigned_only
                        else []
                    ),
                )
            )
            open_leads = await count(
                select(func.count())
                .select_from(C)
                .where(*contact_ok, C.lifecycle == "lead")
            )
            by_day = (
                await session.execute(
                    select(
                        func.date(
                            func.timezone(
                                "Asia/Kolkata", GymAttendanceModel.checked_in_at
                            )
                        ).label("d"),
                        func.count(distinct(GymAttendanceModel.contact_id)),
                    )
                    .where(
                        GymAttendanceModel.contact_id.in_(scoped_ids),
                        GymAttendanceModel.checked_in_at >= p_start,
                        GymAttendanceModel.checked_in_at < p_end,
                    )
                    .group_by("d")
                    .order_by("d")
                )
            ).all()
            joined_by_month = (
                await session.execute(
                    select(
                        func.to_char(P.joined_on, "YYYY-MM").label("m"), func.count()
                    )
                    .join(C, C.id == P.contact_id)
                    .where(
                        *contact_ok,
                        P.joined_on.is_not(None),
                        P.joined_on >= first,
                        P.joined_on <= last,
                    )
                    .group_by("m")
                    .order_by("m")
                )
            ).all()
            out: dict[str, Any] = {
                "as_of": today,
                "period": {"from": first, "to": last},
                "active_members": active,
                "new_members": new_members,
                "expiring_soon": expiring_n,
                "expired": expired,
                "on_hold": on_hold,
                "upcoming": upcoming,
                "trial_enquiries": trial_enquiries,
                "open_leads": open_leads,
                "appointments_today": appts_today,
                "attendance_today": attendance_today,
                "follow_ups_open": follow_ups,
                "follow_ups_overdue": overdue_follow_ups,
                "attendance_by_day": [{"day": d, "members": n} for d, n in by_day],
                "joined_by_month": [
                    {"month": m, "members": n} for m, n in joined_by_month
                ],
            }
            trainers_available = (
                await session.execute(
                    select(func.count(distinct(CrmStaffShiftModel.staff_id)))
                    .join(
                        CrmStaffModel, CrmStaffModel.id == CrmStaffShiftModel.staff_id
                    )
                    .where(
                        CrmStaffModel.active.is_(True),
                        CrmStaffShiftModel.weekday == today.weekday(),
                        ~select(CrmStaffTimeOffModel.id)
                        .where(
                            CrmStaffTimeOffModel.staff_id == CrmStaffModel.id,
                            CrmStaffTimeOffModel.starts_at < t_end,
                            CrmStaffTimeOffModel.ends_at > t_start,
                        )
                        .exists(),
                    )
                )
            ).scalar_one()
            out["trainers_available_today"] = int(trainers_available)
            if with_money:
                paid = (
                    await session.execute(
                        select(
                            func.coalesce(
                                func.sum(
                                    case(
                                        (
                                            GymPaymentModel.kind == "refund",
                                            -GymPaymentModel.amount,
                                        ),
                                        else_=GymPaymentModel.amount,
                                    )
                                ),
                                0,
                            )
                        ).where(
                            GymPaymentModel.paid_on >= first,
                            GymPaymentModel.paid_on <= last,
                        )
                    )
                ).scalar_one()
                by_month = (
                    await session.execute(
                        select(
                            func.to_char(GymPaymentModel.paid_on, "YYYY-MM").label("m"),
                            func.sum(
                                case(
                                    (
                                        GymPaymentModel.kind == "refund",
                                        -GymPaymentModel.amount,
                                    ),
                                    else_=GymPaymentModel.amount,
                                )
                            ),
                        )
                        .where(
                            GymPaymentModel.paid_on >= first,
                            GymPaymentModel.paid_on <= last,
                        )
                        .group_by("m")
                        .order_by("m")
                    )
                ).all()
                out["collected_in_period"] = _money(paid)
                out["collected_by_month"] = [
                    {"month": m, "amount": _money(v)} for m, v in by_month
                ]
        if with_money:
            owing = await self.gym_outstanding(organization_id, scope)
            out["pending_payments"] = len(owing)
            out["outstanding_amount"] = sum((o["due"] for o in owing), Decimal(0))
        return out
