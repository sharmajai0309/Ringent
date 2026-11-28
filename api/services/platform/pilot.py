"""Controlled pilots: which organizations are in one, how far their setup is, what they use, and
what they reported. Everything is read from the organization's real rows; a pilot with no calls
shows zero calls.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Any

from api.db import db_client
from api.db.business_context import unscoped
from api.db.crm_models import (
    CrmAppointmentModel,
    CrmContactModel,
    CrmStaffModel,
    CrmStaffShiftModel,
    CrmTaskModel,
    GymPlanModel,
)
from api.services.onboarding import checklist as onboarding_checklist
from api.services.platform import plans

STAGES = ("invited", "onboarding", "live", "paused", "ended")
ITEM_KINDS = ("feedback", "issue")
ITEM_STATUSES = ("open", "in_progress", "resolved", "wont_fix")


async def _any(model: Any, organization_id: int, *where: Any) -> bool:
    with unscoped():  # a fact about the whole organization, across its businesses
        return bool(await db_client.crm_list(model, organization_id, *where, limit=1))


async def gym_checklist(organization_id: int) -> dict[str, Any]:
    """The Gym pilot checklist: each step true only when the data for it exists."""
    base = await onboarding_checklist.gather_facts(organization_id)
    steps = base.business_steps or {}
    agent_made_lead = await _any(
        CrmContactModel, organization_id, CrmContactModel.created_via == "agent"
    )
    agent_booked = await _any(
        CrmAppointmentModel, organization_id, CrmAppointmentModel.created_via == "agent"
    )
    installed = {
        t.template_key
        for t in await db_client.org_template_installations(organization_id)
    }
    items = [
        ("profile", "Business profile completed", steps.get("profile")),
        ("template", "Gym template installed", "gym" in installed),
        (
            "trainer",
            "At least one trainer added",
            await _any(CrmStaffModel, organization_id),
        ),
        (
            "shifts",
            "Trainer shifts set (needed to offer trial slots)",
            await _any(CrmStaffShiftModel, organization_id),
        ),
        (
            "plans",
            "Membership plans defined",
            await _any(GymPlanModel, organization_id),
        ),
        (
            "knowledge",
            "Prices and timings uploaded to the knowledge base",
            steps.get("knowledge"),
        ),
        ("agent", "Phone agent created", base.agent_exists),
        ("number", "Phone number connected to the agent", base.number_routed),
        ("wallet", "Wallet funded", base.wallet_ok),
        ("test", "Agent tried in the browser", base.tested),
        ("team", "Team invited", steps.get("team")),
        ("real_call", "First real call received", base.real_call),
        ("agent_lead", "Agent saved a caller as an enquiry", agent_made_lead),
        ("agent_trial", "Agent booked a trial", agent_booked),
        (
            "follow_up",
            "A follow-up task exists",
            await _any(CrmTaskModel, organization_id),
        ),
        (
            "feedback",
            "Owner feedback captured",
            bool(await db_client.list_pilot_items(organization_id, kind="feedback")),
        ),
    ]
    rows = [{"key": k, "title": t, "done": bool(d)} for k, t, d in items]
    return {"items": rows, "done": sum(r["done"] for r in rows), "total": len(rows)}


async def organization_summary(organization_id: int, days: int = 30) -> dict[str, Any]:
    end = datetime.now(UTC)
    start = end - timedelta(days=days)
    calls = await db_client.org_call_stats(organization_id, start, end)
    crm = await db_client.org_crm_counts(organization_id, start, end)
    usage = await db_client.usage_totals(organization_id, start, end, "kind")
    items = await db_client.list_pilot_items(organization_id)
    onboarding = onboarding_checklist.build_checklist(
        await onboarding_checklist.gather_facts(organization_id)
    )
    return {
        "organization_id": organization_id,
        "days": days,
        "onboarding_percent": onboarding["percent"],
        "required_steps_done": f"{onboarding['required_done']}/{onboarding['required_total']}",
        "ready": onboarding["ready"],
        "calls": calls["total"],
        "answered": calls["answered"],
        "missed": calls["missed"],
        "call_minutes": round(calls["seconds"] / 60, 1),
        "leads": crm["leads"],
        "appointments": sum(a["count"] for a in crm["appointments"]),
        "estimated_cost_minor": round(sum(u["estimated_cost_minor"] for u in usage), 2),
        "provider_cost_minor": round(sum(u["provider_cost_minor"] for u in usage), 2),
        "unpriced_events": sum(u["unpriced_events"] for u in usage),
        "open_issues": sum(
            1
            for i in items
            if i.kind == "issue" and i.status in ("open", "in_progress")
        ),
        "resolved_issues": sum(
            1 for i in items if i.kind == "issue" and i.status == "resolved"
        ),
        "feedback_items": sum(1 for i in items if i.kind == "feedback"),
        "plan": (await plans.snapshot(organization_id))["status"],
    }


def to_csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            # A cell starting with = + - @ would run as a formula in a spreadsheet.
            writer.writerow(
                {
                    k: ("'" + v if isinstance(v, str) and v[:1] in "=+-@" else v)
                    for k, v in row.items()
                }
            )
    return out.getvalue()
