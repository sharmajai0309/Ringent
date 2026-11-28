from datetime import datetime
from zoneinfo import ZoneInfo

from loguru import logger

from api.services.organization_preferences import get_organization_preferences

DEFAULT_TIMEZONE = "Asia/Kolkata"


def is_within_calling_hours(
    now: datetime, *, start: str, end: str, timezone: str | None
) -> bool:
    """Whether ``now`` falls in [start, end) local time ("HH:MM", 24h)."""
    try:
        tz = ZoneInfo(timezone or DEFAULT_TIMEZONE)
    except Exception:
        tz = ZoneInfo(DEFAULT_TIMEZONE)
    local = now.astimezone(tz).strftime("%H:%M")
    if start <= end:
        return start <= local < end
    # A window that crosses midnight, e.g. 22:00-06:00.
    return local >= start or local < end


async def calling_hours_open(organization_id: int, now: datetime | None = None) -> bool:
    """Whether the organization may place outbound campaign calls right now."""
    try:
        preferences = await get_organization_preferences(organization_id)
    except Exception:
        logger.exception("Couldn't read calling hours for org {}", organization_id)
        return True
    if not preferences.calling_hours_enabled:
        return True
    return is_within_calling_hours(
        now or datetime.now(ZoneInfo("UTC")),
        start=preferences.calling_hours_start,
        end=preferences.calling_hours_end,
        timezone=preferences.timezone,
    )
