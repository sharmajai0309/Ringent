"""Opening hours of a business: the one place they are read, validated and answered from.

Stored in the business settings: ``business_hours`` {"mon": "05:00-11:00,16:00-22:00", ..., "sun": "closed"}
(days left out are "not set") and ``holidays`` [{"day": "2026-11-12", "until": "2026-11-13", "hours": "closed",
"note": "Diwali"}]. A holiday (or a closure over several days) replaces the weekly hours on its dates. Times are
in the business's own time zone; a shift ends on the day it starts (no past-midnight shifts)."""

import re
from datetime import date

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_RANGE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]|24):([0-5]\d)$")


def parse(text: str) -> list[tuple[str, str]]:
    """``closed`` -> []; otherwise the shifts, checked: each ends after it starts, none overlap."""
    text = (text or "").strip().lower()
    if text == "closed":
        return []
    shifts = []
    for part in text.split(","):
        m = _RANGE.match(part.strip())
        if not m:
            raise ValueError(f"'{part.strip()}' is not HH:MM-HH:MM")
        start, end = f"{m[1]}:{m[2]}", f"{m[3]}:{m[4]}"
        if end == "24:00" or m[3] == "24":
            if m[4] != "00":
                raise ValueError("24:00 is the latest closing time")
        if end <= start:
            raise ValueError(f"{start}-{end} must close after it opens (same day)")
        shifts.append((start, end))
    shifts.sort()
    for (_, end), (start, _) in zip(shifts, shifts[1:]):
        if start < end:
            raise ValueError("Two shifts on the same day overlap")
    if not shifts:
        raise ValueError("Give at least one shift or 'closed'")
    return shifts


def normalise(text: str) -> str:
    shifts = parse(text)
    return ",".join(f"{a}-{b}" for a, b in shifts) if shifts else "closed"


def for_day(settings: dict, day: date) -> dict:
    """What the business has set for ``day``; never a guess."""
    for h in settings.get("holidays") or []:
        first = h.get("day")
        last = h.get("until") or first
        if first and first <= day.isoformat() <= last:
            return {
                "hours": h.get("hours") or "closed",
                "holiday": h.get("note") or True,
            }
    weekly = (settings.get("business_hours") or {}).get(DAYS[day.weekday()])
    return {"hours": weekly} if weekly else {"hours": None}
