"""Free time for staff: weekly shifts, minus leave, minus booked appointments.

A shift says someone works; only this check says a slot is free. Times are worked out in
the organization's timezone (its preferences) and returned in UTC.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from api.services import clock
from api.db import db_client
from api.db.crm_models import CrmStaffModel
from api.services.compliance.calling_hours import DEFAULT_TIMEZONE
from api.services.organization_preferences import get_organization_preferences

MAX_DAYS = 14
MAX_SLOTS = 60


@dataclass(frozen=True)
class Slot:
    staff_id: int
    staff_name: str
    starts_at: datetime
    ends_at: datetime


async def organization_tz(organization_id: int) -> ZoneInfo:
    try:
        preferences = await get_organization_preferences(organization_id)
        return ZoneInfo(preferences.timezone or DEFAULT_TIMEZONE)
    except Exception:
        return ZoneInfo(DEFAULT_TIMEZONE)


def _subtract(windows, busy):
    """Windows minus busy intervals; both are lists of (start, end)."""
    for start, end in sorted(busy):
        cut = []
        for w_start, w_end in windows:
            if end <= w_start or start >= w_end:
                cut.append((w_start, w_end))
                continue
            if start > w_start:
                cut.append((w_start, start))
            if end < w_end:
                cut.append((end, w_end))
        windows = cut
    return windows


async def free_slots(
    organization_id: int,
    *,
    first_day: date,
    days: int = 1,
    duration_minutes: int = 60,
    staff_ids: list[int] | None = None,
    not_before: datetime | None = None,
) -> list[Slot]:
    """Slots of ``duration_minutes`` on the half hour, for active staff."""
    days = max(1, min(days, MAX_DAYS))
    duration = timedelta(minutes=max(15, min(duration_minutes, 480)))
    tz = await organization_tz(organization_id)
    staff = await db_client.crm_list(
        CrmStaffModel,
        organization_id,
        CrmStaffModel.active.is_(True),
        *([CrmStaffModel.id.in_(staff_ids)] if staff_ids else []),
    )
    if not staff:
        return []
    range_start = datetime.combine(first_day, time.min, tzinfo=tz)
    range_end = range_start + timedelta(days=days)
    shifts, time_off = await db_client.staff_schedule(
        organization_id, [s.id for s in staff], range_start, range_end
    )
    booked = await db_client.booked_appointments_between(
        organization_id, range_start, range_end, [s.id for s in staff]
    )
    not_before = not_before or clock.now()
    slots: list[Slot] = []
    for day_offset in range(days):
        day = first_day + timedelta(days=day_offset)
        for member in staff:
            windows = [
                (
                    datetime.combine(day, shift.start_time, tzinfo=tz),
                    datetime.combine(day, shift.end_time, tzinfo=tz),
                )
                for shift in shifts
                if shift.staff_id == member.id and shift.weekday == day.weekday()
            ]
            busy = [
                (t.starts_at, t.ends_at) for t in time_off if t.staff_id == member.id
            ]
            busy += [
                (a.starts_at, a.ends_at) for a in booked if a.staff_id == member.id
            ]
            for start, end in _subtract(windows, busy):
                # Start on the next half hour inside the window.
                cursor = start
                if cursor.minute % 30 or cursor.second:
                    cursor = cursor.replace(second=0, microsecond=0) + timedelta(
                        minutes=30 - cursor.minute % 30
                    )
                while cursor + duration <= end:
                    if cursor >= not_before:
                        slots.append(
                            Slot(
                                member.id,
                                member.name,
                                cursor.astimezone(UTC),
                                (cursor + duration).astimezone(UTC),
                            )
                        )
                    cursor += timedelta(minutes=30)
    slots.sort(key=lambda s: (s.starts_at, s.staff_name))
    return slots[:MAX_SLOTS]


async def staff_conflicts(
    organization_id: int,
    staff_id: int,
    starts_at: datetime,
    ends_at: datetime,
    *,
    ignore_appointment_id: int | None = None,
) -> list[str]:
    """Why this staff member cannot take this time, or [] when they can."""
    member = await db_client.crm_get(CrmStaffModel, organization_id, staff_id)
    if member is None:
        return ["Staff member not found."]
    if not member.active:
        return [f"{member.name} is inactive."]
    tz = await organization_tz(organization_id)
    local_start, local_end = starts_at.astimezone(tz), ends_at.astimezone(tz)
    shifts, time_off = await db_client.staff_schedule(
        organization_id, [staff_id], starts_at, ends_at
    )
    reasons = []
    inside_shift = local_start.date() == local_end.date() and any(
        s.weekday == local_start.weekday()
        and s.start_time <= local_start.time()
        and local_end.time() <= s.end_time
        for s in shifts
    )
    if not inside_shift:
        reasons.append(f"Outside {member.name}'s shift.")
    if time_off:
        reasons.append(f"{member.name} is on leave then.")
    booked = await db_client.booked_appointments_between(
        organization_id, starts_at, ends_at, [staff_id]
    )
    if any(a.id != ignore_appointment_id for a in booked):
        reasons.append(f"{member.name} already has an appointment then.")
    return reasons
