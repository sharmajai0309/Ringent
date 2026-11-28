"""Organization-scoped queries for the business workspace (api/db/crm_models.py).

Every method takes the organization id first and filters by it, so a record id from
another organization reads as missing. ``RecordScope`` narrows reads and writes to what
is assigned to one member; the routes build it from the member's role.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable, Sequence, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from api.services import clock
from api.db.base_client import BaseDBClient
from api.db.business_context import unscoped
from api.db.crm_models import (
    CrmActivityModel,
    CrmAppointmentModel,
    CrmContactModel,
    CrmCustomFieldDefinitionModel,
    CrmLeadSourceModel,
    CrmPipelineStageModel,
    CrmStaffModel,
    CrmStaffShiftModel,
    CrmStaffTimeOffModel,
    CrmTaskModel,
    GymAttendanceModel,
    GymMembershipModel,
    GymPlanModel,
    TemplateInstallationModel,
)

T = TypeVar("T")

BUSINESS_TZ = ZoneInfo("Asia/Kolkata")


class DuplicateContactError(Exception):
    def __init__(self, existing_id: int | None):
        super().__init__("A contact with this phone number already exists.")
        self.existing_id = existing_id


class SlotTakenError(Exception):
    """The staff member already has a booked appointment that overlaps."""


class DuplicateKeyError(Exception):
    """Same idempotency key or unique name: the write already happened."""


@dataclass(frozen=True)
class RecordScope:
    """None user_id means every record of the organization (agents, owners)."""

    user_id: int | None = None
    staff_ids: tuple[int, ...] = field(default_factory=tuple)

    @property
    def assigned_only(self) -> bool:
        return self.user_id is not None


ALL_RECORDS = RecordScope()


def _now() -> datetime:
    return datetime.now(UTC)


def _contact_scope(scope: RecordScope):
    """A member with "assigned records only" sees the contacts assigned to them; one linked to staff
    records (a trainer) also sees the members those staff are the trainer of, or booked with."""
    mine = CrmContactModel.assigned_user_id == scope.user_id
    if not scope.staff_ids:
        return mine
    from sqlalchemy.orm import aliased

    from api.db.gym_models import GymMemberProfileModel

    staff = list(scope.staff_ids)
    # Aliases, correlated to the contact only, so the check works inside queries that also join these tables.
    profile, appointment = aliased(GymMemberProfileModel), aliased(CrmAppointmentModel)
    trained = (
        select(profile.id)
        .where(
            profile.contact_id == CrmContactModel.id,
            profile.assigned_trainer_id.in_(staff),
        )
        .correlate(CrmContactModel)
        .exists()
    )
    booked = (
        select(appointment.id)
        .where(
            appointment.contact_id == CrmContactModel.id,
            appointment.staff_id.in_(staff),
        )
        .correlate(CrmContactModel)
        .exists()
    )
    return or_(mine, trained, booked)


def _apply(obj: Any, values: dict[str, Any]) -> None:
    for key, value in values.items():
        setattr(obj, key, value)


def _constraint(error: IntegrityError) -> str:
    return str(getattr(error.orig, "constraint_name", "") or error.orig)


class CrmClient(BaseDBClient):
    # ------------------------------------------------------------------ generic

    async def crm_get(
        self, model: type[T], organization_id: int, record_id: int
    ) -> T | None:
        async with self.async_session() as session:
            result = await session.execute(
                select(model).where(
                    model.id == record_id, model.organization_id == organization_id
                )
            )
            return result.scalar_one_or_none()

    async def crm_list(
        self, model: type[T], organization_id: int, *where, order_by=None, limit=500
    ) -> list[T]:
        async with self.async_session() as session:
            result = await session.execute(
                select(model)
                .where(model.organization_id == organization_id, *where)
                .order_by(*(order_by if order_by is not None else (model.id,)))
                .limit(limit)
            )
            return list(result.scalars().all())

    async def crm_create(self, model: type[T], organization_id: int, **values) -> T:
        async with self.async_session() as session:
            obj = model(organization_id=organization_id, **values)
            session.add(obj)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise DuplicateKeyError(_constraint(e)) from e
            await session.refresh(obj)
            return obj

    async def crm_update(
        self, model: type[T], organization_id: int, record_id: int, **values
    ) -> T | None:
        async with self.async_session() as session:
            obj = (
                await session.execute(
                    select(model).where(
                        model.id == record_id, model.organization_id == organization_id
                    )
                )
            ).scalar_one_or_none()
            if obj is None:
                return None
            _apply(obj, values)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise DuplicateKeyError(_constraint(e)) from e
            await session.refresh(obj)
            return obj

    async def crm_delete(
        self, model: type[T], organization_id: int, record_id: int
    ) -> bool:
        async with self.async_session() as session:
            result = await session.execute(
                delete(model).where(
                    model.id == record_id, model.organization_id == organization_id
                )
            )
            await session.commit()
            return result.rowcount > 0

    # ------------------------------------------------------------------ contacts

    async def list_crm_contacts(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        lifecycle: str | None = None,
        lifecycles: Sequence[str] | None = None,
        stage_id: int | None = None,
        assigned_user_id: int | None = None,
        search: str | None = None,
        phone_normalized: str | None = None,
        sort: str = "-created_at",
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[CrmContactModel], int]:
        conditions = [
            CrmContactModel.organization_id == organization_id,
            CrmContactModel.deleted_at.is_(None),
        ]
        if scope.assigned_only:
            conditions.append(_contact_scope(scope))
        if lifecycle:
            conditions.append(CrmContactModel.lifecycle == lifecycle)
        if lifecycles is not None:
            conditions.append(CrmContactModel.lifecycle.in_(list(lifecycles)))
        if stage_id is not None:
            conditions.append(CrmContactModel.stage_id == stage_id)
        if assigned_user_id is not None:
            conditions.append(CrmContactModel.assigned_user_id == assigned_user_id)
        if search:
            like = f"%{search.strip()}%"
            matches = [
                CrmContactModel.name.ilike(like),
                CrmContactModel.email.ilike(like),
                CrmContactModel.phone.ilike(like),
            ]
            if phone_normalized:
                matches.append(CrmContactModel.phone_normalized == phone_normalized)
            conditions.append(or_(*matches))
        column_name = sort.lstrip("-")
        column = {
            "created_at": CrmContactModel.created_at,
            "updated_at": CrmContactModel.updated_at,
            "name": CrmContactModel.name,
        }.get(column_name, CrmContactModel.created_at)
        order = column.desc() if sort.startswith("-") else column.asc()
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(CrmContactModel).where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(CrmContactModel)
                    .where(*conditions)
                    .order_by(order, CrmContactModel.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars()
            return list(rows), total

    async def get_crm_contact(
        self, organization_id: int, contact_id: int, scope: RecordScope = ALL_RECORDS
    ) -> CrmContactModel | None:
        conditions = [
            CrmContactModel.id == contact_id,
            CrmContactModel.organization_id == organization_id,
            CrmContactModel.deleted_at.is_(None),
        ]
        if scope.assigned_only:
            conditions.append(_contact_scope(scope))
        async with self.async_session() as session:
            return (
                await session.execute(select(CrmContactModel).where(*conditions))
            ).scalar_one_or_none()

    async def find_crm_contact_by_phone(
        self, organization_id: int, phone_normalized: str
    ) -> CrmContactModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(CrmContactModel).where(
                        CrmContactModel.organization_id == organization_id,
                        CrmContactModel.phone_normalized == phone_normalized,
                        CrmContactModel.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()

    async def create_crm_contact(
        self, organization_id: int, *, activity: dict | None = None, **values
    ) -> CrmContactModel:
        """Creates the contact and, in the same transaction, its first activity."""
        async with self.async_session() as session:
            contact = CrmContactModel(organization_id=organization_id, **values)
            session.add(contact)
            try:
                await session.flush()
                if activity:
                    session.add(
                        CrmActivityModel(
                            organization_id=organization_id,
                            contact_id=contact.id,
                            **activity,
                        )
                    )
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                if "uq_crm_contacts_org_phone" in _constraint(e):
                    existing = await self.find_crm_contact_by_phone(
                        organization_id, values.get("phone_normalized") or ""
                    )
                    raise DuplicateContactError(
                        existing.id if existing else None
                    ) from e
                raise
            await session.refresh(contact)
            return contact

    async def update_crm_contact(
        self,
        organization_id: int,
        contact_id: int,
        scope: RecordScope,
        values: dict[str, Any],
        *,
        activities: Sequence[dict] = (),
    ) -> CrmContactModel | None:
        async with self.async_session() as session:
            conditions = [
                CrmContactModel.id == contact_id,
                CrmContactModel.organization_id == organization_id,
                CrmContactModel.deleted_at.is_(None),
            ]
            if scope.assigned_only:
                conditions.append(_contact_scope(scope))
            contact = (
                await session.execute(
                    select(CrmContactModel).where(*conditions).with_for_update()
                )
            ).scalar_one_or_none()
            if contact is None:
                return None
            _apply(contact, values)
            for activity in activities:
                session.add(
                    CrmActivityModel(
                        organization_id=organization_id,
                        contact_id=contact_id,
                        **activity,
                    )
                )
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                if "uq_crm_contacts_org_phone" in _constraint(e):
                    existing = await self.find_crm_contact_by_phone(
                        organization_id, values.get("phone_normalized") or ""
                    )
                    raise DuplicateContactError(
                        existing.id if existing else None
                    ) from e
                raise
            await session.refresh(contact)
            return contact

    async def crm_contact_names(
        self, organization_id: int, contact_ids: Iterable[int]
    ) -> dict[int, str | None]:
        ids = list({i for i in contact_ids if i is not None})
        if not ids:
            return {}
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    CrmContactModel.id, CrmContactModel.name, CrmContactModel.phone
                ).where(
                    CrmContactModel.organization_id == organization_id,
                    CrmContactModel.id.in_(ids),
                )
            )
            return {i: name or phone for i, name, phone in result.all()}

    # ---------------------------------------------------------------- activities

    async def add_crm_activity(
        self, organization_id: int, **values
    ) -> CrmActivityModel:
        return await self.crm_create(CrmActivityModel, organization_id, **values)

    async def list_crm_activities(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        contact_id: int | None = None,
        kind: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[CrmActivityModel], int]:
        conditions = [CrmActivityModel.organization_id == organization_id]
        if contact_id is not None:
            conditions.append(CrmActivityModel.contact_id == contact_id)
        if kind:
            conditions.append(CrmActivityModel.kind == kind)
        if scope.assigned_only:
            conditions.append(
                CrmActivityModel.contact_id.in_(
                    select(CrmContactModel.id).where(
                        CrmContactModel.organization_id == organization_id,
                        _contact_scope(scope),
                    )
                )
            )
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(CrmActivityModel)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(CrmActivityModel)
                    .where(*conditions)
                    .order_by(
                        CrmActivityModel.created_at.desc(), CrmActivityModel.id.desc()
                    )
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars()
            return list(rows), total

    # --------------------------------------------------------------------- tasks

    def _task_scope(self, organization_id: int, scope: RecordScope):
        return or_(
            CrmTaskModel.assigned_user_id == scope.user_id,
            CrmTaskModel.contact_id.in_(
                select(CrmContactModel.id).where(
                    CrmContactModel.organization_id == organization_id,
                    _contact_scope(scope),
                )
            ),
        )

    async def list_crm_tasks(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        status: str | None = None,
        contact_id: int | None = None,
        assigned_user_id: int | None = None,
        due_before: datetime | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[CrmTaskModel], int]:
        conditions = [CrmTaskModel.organization_id == organization_id]
        if scope.assigned_only:
            conditions.append(self._task_scope(organization_id, scope))
        if status:
            conditions.append(CrmTaskModel.status == status)
        if contact_id is not None:
            conditions.append(CrmTaskModel.contact_id == contact_id)
        if assigned_user_id is not None:
            conditions.append(CrmTaskModel.assigned_user_id == assigned_user_id)
        if due_before is not None:
            conditions.append(CrmTaskModel.due_at < due_before)
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(CrmTaskModel).where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(CrmTaskModel)
                    .where(*conditions)
                    .order_by(
                        CrmTaskModel.due_at.asc().nulls_last(), CrmTaskModel.id.desc()
                    )
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars()
            return list(rows), total

    async def get_crm_task(
        self, organization_id: int, task_id: int, scope: RecordScope
    ) -> CrmTaskModel | None:
        conditions = [
            CrmTaskModel.id == task_id,
            CrmTaskModel.organization_id == organization_id,
        ]
        if scope.assigned_only:
            conditions.append(self._task_scope(organization_id, scope))
        async with self.async_session() as session:
            return (
                await session.execute(select(CrmTaskModel).where(*conditions))
            ).scalar_one_or_none()

    async def create_crm_task(
        self, organization_id: int, *, activity: dict | None = None, **values
    ) -> tuple[CrmTaskModel, bool]:
        """(task, created). A repeated idempotency key returns the first task."""
        async with self.async_session() as session:
            task = CrmTaskModel(organization_id=organization_id, **values)
            session.add(task)
            try:
                await session.flush()
                if activity and task.contact_id:
                    session.add(
                        CrmActivityModel(
                            organization_id=organization_id,
                            contact_id=task.contact_id,
                            **activity,
                        )
                    )
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                key = values.get("idempotency_key")
                if key and "uq_crm_task_key" in _constraint(e):
                    existing = (
                        await session.execute(
                            select(CrmTaskModel).where(
                                CrmTaskModel.organization_id == organization_id,
                                CrmTaskModel.idempotency_key == key,
                            )
                        )
                    ).scalar_one()
                    return existing, False
                raise
            await session.refresh(task)
            return task, True

    # -------------------------------------------------------------- appointments

    def _appointment_scope(self, organization_id: int, scope: RecordScope):
        conditions = [
            CrmAppointmentModel.assigned_user_id == scope.user_id,
            CrmAppointmentModel.contact_id.in_(
                select(CrmContactModel.id).where(
                    CrmContactModel.organization_id == organization_id,
                    _contact_scope(scope),
                )
            ),
        ]
        if scope.staff_ids:
            conditions.append(CrmAppointmentModel.staff_id.in_(scope.staff_ids))
        return or_(*conditions)

    async def list_crm_appointments(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        starts_after: datetime | None = None,
        starts_before: datetime | None = None,
        status: str | None = None,
        kind: str | None = None,
        staff_id: int | None = None,
        contact_id: int | None = None,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[list[CrmAppointmentModel], int]:
        conditions = [CrmAppointmentModel.organization_id == organization_id]
        if scope.assigned_only:
            conditions.append(self._appointment_scope(organization_id, scope))
        if starts_after is not None:
            conditions.append(CrmAppointmentModel.starts_at >= starts_after)
        if starts_before is not None:
            conditions.append(CrmAppointmentModel.starts_at < starts_before)
        if status:
            conditions.append(CrmAppointmentModel.status == status)
        if kind:
            conditions.append(CrmAppointmentModel.kind == kind)
        if staff_id is not None:
            conditions.append(CrmAppointmentModel.staff_id == staff_id)
        if contact_id is not None:
            conditions.append(CrmAppointmentModel.contact_id == contact_id)
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(CrmAppointmentModel)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(CrmAppointmentModel)
                    .where(*conditions)
                    .order_by(
                        CrmAppointmentModel.starts_at.asc(), CrmAppointmentModel.id
                    )
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars()
            return list(rows), total

    async def get_crm_appointment(
        self, organization_id: int, appointment_id: int, scope: RecordScope
    ) -> CrmAppointmentModel | None:
        conditions = [
            CrmAppointmentModel.id == appointment_id,
            CrmAppointmentModel.organization_id == organization_id,
        ]
        if scope.assigned_only:
            conditions.append(self._appointment_scope(organization_id, scope))
        async with self.async_session() as session:
            return (
                await session.execute(select(CrmAppointmentModel).where(*conditions))
            ).scalar_one_or_none()

    async def create_crm_appointment(
        self, organization_id: int, *, activity: dict | None = None, **values
    ) -> tuple[CrmAppointmentModel, bool]:
        """(appointment, created). Overlap for the same staff member raises
        SlotTakenError; a repeated idempotency key returns the first booking."""
        async with self.async_session() as session:
            appointment = CrmAppointmentModel(organization_id=organization_id, **values)
            session.add(appointment)
            try:
                await session.flush()
                if activity:
                    session.add(
                        CrmActivityModel(
                            organization_id=organization_id,
                            contact_id=appointment.contact_id,
                            **activity,
                        )
                    )
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                name = _constraint(e)
                if "ex_crm_appointment_staff_overlap" in name:
                    raise SlotTakenError() from e
                key = values.get("idempotency_key")
                if key and "uq_crm_appointment_key" in name:
                    existing = (
                        await session.execute(
                            select(CrmAppointmentModel).where(
                                CrmAppointmentModel.organization_id == organization_id,
                                CrmAppointmentModel.idempotency_key == key,
                            )
                        )
                    ).scalar_one()
                    return existing, False
                raise
            await session.refresh(appointment)
            return appointment, True

    async def update_crm_appointment(
        self,
        organization_id: int,
        appointment_id: int,
        scope: RecordScope,
        values: dict,
    ) -> CrmAppointmentModel | None:
        async with self.async_session() as session:
            conditions = [
                CrmAppointmentModel.id == appointment_id,
                CrmAppointmentModel.organization_id == organization_id,
            ]
            if scope.assigned_only:
                conditions.append(self._appointment_scope(organization_id, scope))
            appointment = (
                await session.execute(select(CrmAppointmentModel).where(*conditions))
            ).scalar_one_or_none()
            if appointment is None:
                return None
            _apply(appointment, values)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                if "ex_crm_appointment_staff_overlap" in _constraint(e):
                    raise SlotTakenError() from e
                raise
            await session.refresh(appointment)
            return appointment

    async def booked_appointments_between(
        self,
        organization_id: int,
        start: datetime,
        end: datetime,
        staff_ids: Iterable[int] | None = None,
    ) -> list[CrmAppointmentModel]:
        conditions = [
            CrmAppointmentModel.organization_id == organization_id,
            CrmAppointmentModel.status == "booked",
            CrmAppointmentModel.starts_at < end,
            CrmAppointmentModel.ends_at > start,
        ]
        if staff_ids is not None:
            conditions.append(CrmAppointmentModel.staff_id.in_(list(staff_ids)))
        async with self.async_session() as session:
            return list(
                (
                    await session.execute(
                        select(CrmAppointmentModel).where(*conditions)
                    )
                ).scalars()
            )

    # --------------------------------------------------------------------- staff

    async def staff_ids_for_user(
        self, organization_id: int, user_id: int
    ) -> tuple[int, ...]:
        async with self.async_session() as session:
            result = await session.execute(
                select(CrmStaffModel.id).where(
                    CrmStaffModel.organization_id == organization_id,
                    CrmStaffModel.user_id == user_id,
                )
            )
            return tuple(result.scalars())

    async def staff_schedule(
        self,
        organization_id: int,
        staff_ids: Iterable[int],
        start: datetime,
        end: datetime,
    ) -> tuple[list[CrmStaffShiftModel], list[CrmStaffTimeOffModel]]:
        ids = list(staff_ids)
        async with self.async_session() as session:
            shifts = (
                await session.execute(
                    select(CrmStaffShiftModel).where(
                        CrmStaffShiftModel.organization_id == organization_id,
                        CrmStaffShiftModel.staff_id.in_(ids),
                    )
                )
            ).scalars()
            time_off = (
                await session.execute(
                    select(CrmStaffTimeOffModel).where(
                        CrmStaffTimeOffModel.organization_id == organization_id,
                        CrmStaffTimeOffModel.staff_id.in_(ids),
                        CrmStaffTimeOffModel.starts_at < end,
                        CrmStaffTimeOffModel.ends_at > start,
                    )
                )
            ).scalars()
            return list(shifts), list(time_off)

    async def replace_staff_shifts(
        self, organization_id: int, staff_id: int, shifts: Sequence[dict]
    ) -> list[CrmStaffShiftModel]:
        async with self.async_session() as session:
            await session.execute(
                delete(CrmStaffShiftModel).where(
                    CrmStaffShiftModel.organization_id == organization_id,
                    CrmStaffShiftModel.staff_id == staff_id,
                )
            )
            rows = [
                CrmStaffShiftModel(
                    organization_id=organization_id, staff_id=staff_id, **s
                )
                for s in shifts
            ]
            session.add_all(rows)
            await session.commit()
            for row in rows:
                await session.refresh(row)
            return rows

    # ----------------------------------------------------------------------- gym

    async def list_gym_memberships(
        self,
        organization_id: int,
        scope: RecordScope,
        *,
        contact_id: int | None = None,
        status: str | None = None,
        expiring_within_days: int | None = None,
        expired: bool | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[GymMembershipModel], int]:
        today = clock.today(BUSINESS_TZ)
        conditions = [GymMembershipModel.organization_id == organization_id]
        if scope.assigned_only:
            conditions.append(
                GymMembershipModel.contact_id.in_(
                    select(CrmContactModel.id).where(
                        CrmContactModel.organization_id == organization_id,
                        _contact_scope(scope),
                    )
                )
            )
        if contact_id is not None:
            conditions.append(GymMembershipModel.contact_id == contact_id)
        if status:
            conditions.append(GymMembershipModel.status == status)
        if expiring_within_days is not None:
            conditions += [
                GymMembershipModel.status == "active",
                GymMembershipModel.ends_on >= today,
                GymMembershipModel.ends_on
                <= today + timedelta(days=expiring_within_days),
            ]
        if expired is True:
            conditions.append(GymMembershipModel.ends_on < today)
        elif expired is False:
            conditions.append(GymMembershipModel.ends_on >= today)
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(GymMembershipModel)
                    .where(*conditions)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(GymMembershipModel)
                    .where(*conditions)
                    .order_by(GymMembershipModel.ends_on.asc(), GymMembershipModel.id)
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars()
            return list(rows), total

    async def gym_dashboard_counts(
        self, organization_id: int, scope: RecordScope
    ) -> dict:
        # A business day is an Indian day: "today" starts at midnight IST, not UTC.
        now = _now()
        today = now.astimezone(BUSINESS_TZ).date()
        week_ago = now - timedelta(days=7)
        contact_filter = [
            CrmContactModel.organization_id == organization_id,
            CrmContactModel.deleted_at.is_(None),
        ]
        if scope.assigned_only:
            contact_filter.append(_contact_scope(scope))
        scoped_contacts = select(CrmContactModel.id).where(*contact_filter)
        async with self.async_session() as session:

            async def count(model, *conditions) -> int:
                return (
                    await session.execute(
                        select(func.count()).select_from(model).where(*conditions)
                    )
                ).scalar_one()

            active = [
                GymMembershipModel.organization_id == organization_id,
                GymMembershipModel.status == "active",
                GymMembershipModel.starts_on <= today,
                GymMembershipModel.ends_on >= today,
                GymMembershipModel.contact_id.in_(scoped_contacts),
            ]
            return {
                "total_members": await count(
                    CrmContactModel,
                    *contact_filter,
                    CrmContactModel.lifecycle == "customer",
                ),
                "new_leads_7d": await count(
                    CrmContactModel,
                    *contact_filter,
                    CrmContactModel.lifecycle == "lead",
                    CrmContactModel.created_at >= week_ago,
                ),
                "open_leads": await count(
                    CrmContactModel,
                    *contact_filter,
                    CrmContactModel.lifecycle == "lead",
                ),
                "active_memberships": await count(GymMembershipModel, *active),
                "expiring_30d": await count(
                    GymMembershipModel,
                    *active,
                    GymMembershipModel.ends_on <= today + timedelta(days=30),
                ),
                "upcoming_trials": await count(
                    CrmAppointmentModel,
                    CrmAppointmentModel.organization_id == organization_id,
                    CrmAppointmentModel.kind == "trial",
                    CrmAppointmentModel.status == "booked",
                    CrmAppointmentModel.starts_at >= now,
                    CrmAppointmentModel.contact_id.in_(scoped_contacts),
                ),
                "upcoming_appointments": await count(
                    CrmAppointmentModel,
                    CrmAppointmentModel.organization_id == organization_id,
                    CrmAppointmentModel.status == "booked",
                    CrmAppointmentModel.starts_at >= now,
                    CrmAppointmentModel.contact_id.in_(scoped_contacts),
                ),
                "open_follow_ups": await count(
                    CrmTaskModel,
                    CrmTaskModel.organization_id == organization_id,
                    CrmTaskModel.status == "open",
                    *(
                        [self._task_scope(organization_id, scope)]
                        if scope.assigned_only
                        else []
                    ),
                ),
                "check_ins_today": await count(
                    GymAttendanceModel,
                    GymAttendanceModel.organization_id == organization_id,
                    GymAttendanceModel.checked_in_at
                    >= datetime.combine(today, datetime.min.time(), tzinfo=BUSINESS_TZ),
                    GymAttendanceModel.contact_id.in_(scoped_contacts),
                ),
            }

    # ----------------------------------------------------------------- templates

    async def get_template_installations(
        self, organization_id: int
    ) -> list[TemplateInstallationModel]:
        return await self.crm_list(TemplateInstallationModel, organization_id)

    async def org_template_installations(
        self, organization_id: int
    ) -> list[TemplateInstallationModel]:
        """Every business's installations: for organization-wide views (readiness,
        dashboards) that run outside any one business."""
        with unscoped():
            return await self.crm_list(TemplateInstallationModel, organization_id)

    async def upsert_template_installation(
        self,
        organization_id: int,
        template_key: str,
        version: int,
        modules: list[str],
        user_id,
    ) -> TemplateInstallationModel:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(TemplateInstallationModel)
                    .where(
                        TemplateInstallationModel.organization_id == organization_id,
                        TemplateInstallationModel.template_key == template_key,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                row = TemplateInstallationModel(
                    organization_id=organization_id,
                    template_key=template_key,
                    installed_by_user_id=user_id,
                )
                session.add(row)
            row.version = version
            row.modules = list(modules)
            await session.commit()
            await session.refresh(row)
            return row

    async def add_missing_stages(
        self, organization_id: int, stages: Sequence[dict]
    ) -> int:
        """Adds stages whose key is new; never renames or removes an existing one."""
        async with self.async_session() as session:
            existing = set(
                (
                    await session.execute(
                        select(CrmPipelineStageModel.key).where(
                            CrmPipelineStageModel.organization_id == organization_id
                        )
                    )
                ).scalars()
            )
            added = [s for s in stages if s["key"] not in existing]
            session.add_all(
                CrmPipelineStageModel(organization_id=organization_id, **s)
                for s in added
            )
            await session.commit()
            return len(added)

    async def add_missing_named(
        self, model, organization_id: int, rows: Sequence[dict], key: str = "name"
    ) -> int:
        async with self.async_session() as session:
            existing = set(
                (
                    await session.execute(
                        select(getattr(model, key)).where(
                            model.organization_id == organization_id
                        )
                    )
                ).scalars()
            )
            added = [r for r in rows if r[key] not in existing]
            session.add_all(model(organization_id=organization_id, **r) for r in added)
            await session.commit()
            return len(added)

    async def reassign_crm_records(
        self, organization_id: int, from_user_id: int, to_user_id: int | None
    ) -> None:
        """Used when a member leaves: their open records, in every business of the
        organization, go to someone else or nobody."""
        with unscoped():
            async with self.async_session() as session:
                for model in (CrmContactModel, CrmTaskModel, CrmAppointmentModel):
                    await session.execute(
                        update(model)
                        .where(
                            model.organization_id == organization_id,
                            model.assigned_user_id == from_user_id,
                        )
                        .values(assigned_user_id=to_user_id)
                    )
                await session.commit()

    async def crm_lookup_names(self, organization_id: int) -> dict[str, dict[int, str]]:
        """Stage, source and staff names, for labelling lists in one query each."""
        async with self.async_session() as session:
            out: dict[str, dict[int, str]] = {}
            for key, model in (
                ("stages", CrmPipelineStageModel),
                ("sources", CrmLeadSourceModel),
                ("staff", CrmStaffModel),
                ("plans", GymPlanModel),
            ):
                result = await session.execute(
                    select(model.id, model.name).where(
                        model.organization_id == organization_id
                    )
                )
                out[key] = dict(result.all())
            return out

    async def count_custom_fields(self, organization_id: int, object_type: str) -> int:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(func.count())
                    .select_from(CrmCustomFieldDefinitionModel)
                    .where(
                        CrmCustomFieldDefinitionModel.organization_id
                        == organization_id,
                        CrmCustomFieldDefinitionModel.object_type == object_type,
                    )
                )
            ).scalar_one()

    async def gym_membership_summary(
        self, organization_id: int, contact_id: int
    ) -> GymMembershipModel | None:
        """The membership that matters now: active today, else the latest."""
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(GymMembershipModel)
                    .where(
                        GymMembershipModel.organization_id == organization_id,
                        GymMembershipModel.contact_id == contact_id,
                    )
                    .order_by(
                        and_(
                            GymMembershipModel.status == "active",
                            GymMembershipModel.ends_on >= clock.today(BUSINESS_TZ),
                        ).desc(),
                        GymMembershipModel.ends_on.desc(),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()

    async def run_workflow_ids(
        self, organization_id: int, run_ids: Iterable[int]
    ) -> dict[int, int]:
        """run id -> agent id, for linking a CRM entry to its call. Other orgs' runs drop out."""
        from api.db.models import WorkflowModel, WorkflowRunModel

        ids = list({i for i in run_ids if i is not None})
        if not ids:
            return {}
        async with self.async_session() as session:
            result = await session.execute(
                select(WorkflowRunModel.id, WorkflowRunModel.workflow_id)
                .join(WorkflowModel, WorkflowModel.id == WorkflowRunModel.workflow_id)
                .where(
                    WorkflowRunModel.id.in_(ids),
                    WorkflowModel.organization_id == organization_id,
                )
            )
            return dict(result.all())

    async def crm_contact_ids_for_run(
        self, organization_id: int, run_id: int
    ) -> list[int]:
        """Contacts a call touched: created in it, or given an activity during it."""
        async with self.async_session() as session:
            created = select(CrmContactModel.id).where(
                CrmContactModel.organization_id == organization_id,
                CrmContactModel.workflow_run_id == run_id,
                CrmContactModel.deleted_at.is_(None),
            )
            touched = select(CrmActivityModel.contact_id).where(
                CrmActivityModel.organization_id == organization_id,
                CrmActivityModel.workflow_run_id == run_id,
                CrmActivityModel.contact_id.is_not(None),
            )
            result = await session.execute(created.union(touched))
            return sorted({row[0] for row in result.all()})

    async def crm_call_logged(
        self, organization_id: int, run_id: int, contact_id: int
    ) -> bool:
        async with self.async_session() as session:
            found = await session.execute(
                select(CrmActivityModel.id)
                .where(
                    CrmActivityModel.organization_id == organization_id,
                    CrmActivityModel.workflow_run_id == run_id,
                    CrmActivityModel.contact_id == contact_id,
                    CrmActivityModel.kind == "call",
                    CrmActivityModel.actor_kind == "system",
                )
                .limit(1)
            )
            return found.first() is not None
