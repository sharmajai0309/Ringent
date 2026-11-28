"""Support tickets: what a customer sends and what is attached for the person who answers.

Ticket text is redacted for secrets before it is stored, and the attached troubleshooting
context is built from facts (status, disposition, duration, connection state), never from
transcripts, recordings, credentials or tokens.
"""

from __future__ import annotations

import re
from typing import Any

from api.db import db_client
from api.db.crm_models import CrmConnectionModel

STATUSES = ("open", "in_progress", "waiting_customer", "resolved", "closed")
PRIORITIES = ("low", "normal", "high", "urgent")
CATEGORIES = ("general", "call_quality", "billing", "integration", "agent", "other")

_SECRET = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]{10,}"
    r"|sk-[a-z0-9_\-]{16,}|gsk_[a-z0-9]{16,}|ghp_[a-z0-9]{16,}|AKIA[0-9A-Z]{16}"
    r"|(?:password|passwd|secret|token|api[_ -]?key|auth[_ -]?token)\s*[:=]\s*\S+"
    r"|\b[a-f0-9]{40,}\b|\b(?:\d[ -]?){13,19}\b)"
)


def redact(text: str) -> str:
    return _SECRET.sub("[removed]", text or "")


async def run_context(
    organization_id: int, workflow_run_id: int
) -> dict[str, Any] | None:
    """Facts about one call, or None when the call is not this organization's."""
    run = await db_client.get_workflow_run(
        workflow_run_id, organization_id=organization_id
    )
    if run is None:
        return None
    gathered = run.gathered_context or {}
    initial = run.initial_context or {}
    return {
        "run_id": run.id,
        "workflow_id": run.workflow_id,
        "mode": run.mode,
        "direction": initial.get("direction"),
        "state": getattr(run.state, "value", run.state),
        "call_status": gathered.get("call_status"),
        "disposition": gathered.get("call_disposition"),
        "duration_seconds": (run.usage_info or {}).get("call_duration_seconds"),
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


async def integration_context(organization_id: int) -> dict[str, Any]:
    connections = await db_client.crm_list(CrmConnectionModel, organization_id)
    return {
        "integrations": [
            {
                "provider": c.provider,
                "status": c.status,
                "last_error": redact(c.last_error or "")[:300],
            }
            for c in connections
        ]
    }


async def open_ticket(
    organization_id: int,
    user_id: int | None,
    *,
    subject: str,
    body: str,
    priority: str = "normal",
    category: str = "general",
    workflow_run_id: int | None = None,
):
    context: dict[str, Any] = {}
    if workflow_run_id is not None:
        found = await run_context(organization_id, workflow_run_id)
        if found is None:
            workflow_run_id = None  # not this organization's call: nothing is attached
        else:
            context["call"] = found
    if category == "integration":
        context.update(await integration_context(organization_id))
    return await db_client.create_ticket(
        organization_id,
        created_by=user_id,
        subject=redact(subject.strip())[:200],
        body=redact(body.strip()),
        priority=priority,
        category=category,
        workflow_run_id=workflow_run_id,
        context=context,
        status="open",
    )
