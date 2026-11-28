from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from api.db import db_client

RECENT_CALLS = 8
FLAGGED_CALLS = 5


def _seconds(value: Any) -> float:
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0


def summarize(
    runs: List[Dict[str, Any]], days: int, tz: ZoneInfo, today: datetime
) -> Dict[str, Any]:
    """Owner dashboard numbers from run rows (newest first).

    A call counts as a booking when the agent got both a day and a time from the
    caller; the Calls page stays the source of truth.
    """
    calls: Counter = Counter()
    bookings: Counter = Counter()
    seconds = 0.0
    recent: List[Dict[str, Any]] = []
    flagged: List[Dict[str, Any]] = []
    flagged_count = 0
    for run in runs:
        local_day = run["created_at"].astimezone(tz).date().isoformat()
        booked = bool(run["day"] and run["time"])
        calls[local_day] += 1
        bookings[local_day] += booked
        seconds += _seconds(run["duration"])
        if run.get("flagged_at"):
            flagged_count += 1
            if len(flagged) < FLAGGED_CALLS:
                flagged.append(
                    {
                        "run_id": run["id"],
                        "workflow_id": run.get("workflow_id"),
                        "created_at": run["created_at"].isoformat(),
                        "caller": run["name"] or run["phone"] or "",
                        "note": run.get("flag_note") or "",
                    }
                )
        if len(recent) < RECENT_CALLS:
            recent.append(
                {
                    "run_id": run["id"],
                    "created_at": run["created_at"].isoformat(),
                    "caller": run["name"] or run["phone"] or "",
                    "booked": booked,
                    "seconds": round(_seconds(run["duration"])),
                }
            )
    first = today.astimezone(tz).date() - timedelta(days=days - 1)
    daily = []
    for i in range(days):
        d = (first + timedelta(days=i)).isoformat()
        daily.append({"date": d, "calls": calls[d], "bookings": bookings[d]})
    return {
        "days": days,
        "calls": sum(calls.values()),
        "bookings": sum(bookings.values()),
        "minutes": round(seconds / 60),
        "daily": daily,
        "recent": recent,
        "flagged_count": flagged_count,
        "flagged": flagged,
    }


async def get_business_summary(
    organization_id: int, days: int, timezone: str
) -> Dict[str, Any]:
    tz = ZoneInfo(timezone)
    now = datetime.now(tz)
    start = (now - timedelta(days=days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    runs = await db_client.get_business_summary_runs(organization_id, start, now)
    return summarize(runs, days, tz, now)
