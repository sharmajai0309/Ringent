"""The organization dashboard: numbers read from stored rows for a date range, inside one organization.

Template-specific tiles (Gym, Real estate) use the same CRM rows; nothing is estimated.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from api.db import db_client
from api.services.platform import plans


def _appts(
    rows: list[dict], kind: str | None = None, statuses: tuple[str, ...] | None = None
) -> int:
    return sum(
        r["count"]
        for r in rows
        if (kind is None or r["kind"] == kind)
        and (statuses is None or r["status"] in statuses)
    )


def _tiles(template: str, crm: dict[str, Any]) -> list[dict[str, Any]]:
    stage = crm["by_stage"]
    rows = crm["appointments"]
    live = ("booked", "completed")
    if template == "gym":
        return [
            {"key": "enquiries", "label": "New enquiries", "value": crm["leads"]},
            {
                "key": "membership_interest",
                "label": "Membership interest",
                "value": stage.get("trial_done", 0) + stage.get("negotiation", 0),
                "hint": "New contacts now at trial done or discussing a plan",
            },
            {
                "key": "trials",
                "label": "Trial bookings",
                "value": _appts(rows, "trial", live),
            },
            {
                "key": "confirmed",
                "label": "Confirmed appointments",
                "value": _appts(rows, None, live),
            },
            {
                "key": "follow_ups",
                "label": "Follow-ups created",
                "value": crm["follow_ups"],
            },
        ]
    if template == "real_estate":
        return [
            {"key": "enquiries", "label": "Property enquiries", "value": crm["leads"]},
            {
                "key": "qualified",
                "label": "Qualified leads",
                "value": sum(
                    stage.get(k, 0)
                    for k in ("qualified", "site_visit", "negotiation", "closed_won")
                ),
                "hint": "New contacts at Qualified or beyond",
            },
            {
                "key": "site_visits",
                "label": "Site visit requests",
                "value": _appts(rows, "site_visit", live),
            },
            {
                "key": "follow_ups",
                "label": "Follow-up activities",
                "value": crm["follow_ups"],
            },
        ]
    return []


async def build(organization_id: int, start: datetime, end: datetime) -> dict[str, Any]:
    calls = await db_client.org_call_stats(organization_id, start, end)
    crm = await db_client.org_crm_counts(organization_id, start, end)
    installed = [
        t.template_key
        for t in await db_client.org_template_installations(organization_id)
        if getattr(t, "template_key", None)
    ]
    tiles: list[dict[str, Any]] = []
    for key in installed:
        tiles += _tiles(key, crm)
    return {
        "start": start,
        "end": end,
        "calls": {
            **calls,
            "average_seconds": round(calls["seconds"] / calls["answered"], 1)
            if calls["answered"]
            else 0,
        },
        "crm": {k: v for k, v in crm.items() if k != "by_stage"},
        "template": {"installed": installed, "tiles": tiles},
        "knowledge": await db_client.org_knowledge_stats(organization_id),
        "plan": await plans.snapshot(organization_id),
    }
