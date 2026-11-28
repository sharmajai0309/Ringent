"""After a call: put the call on the history of each customer it concerned.

The customers are the ones the agent created or wrote to during the call, or, on a
phone call where the agent did not use the CRM, an existing customer with the caller's
number. Nobody is created here; making a customer is the agent's tool's job. Runs in
the completion job, which may run twice, so a call already on a history is skipped.
"""

from __future__ import annotations

from loguru import logger

from api.db import db_client
from api.services.compliance.phone import customer_phone_number
from api.services.crm import sync
from api.services.workflow.call_outcome import build_call_outcome


async def record_call(workflow_run_id: int) -> int:
    """Returns how many histories got the call."""
    run = await db_client.get_workflow_run_by_id(workflow_run_id)
    if run is None:
        return 0
    organization_id = await db_client.get_organization_id_by_workflow_run_id(
        workflow_run_id
    )
    if not organization_id:
        return 0
    contact_ids = await db_client.crm_contact_ids_for_run(
        organization_id, workflow_run_id
    )
    if not contact_ids:
        phone = customer_phone_number(run.initial_context)
        known = (
            await db_client.find_crm_contact_by_phone(organization_id, phone)
            if phone
            else None
        )
        contact_ids = [known.id] if known else []
    if not contact_ids:
        return 0
    outcome = build_call_outcome(run, None)
    mode = str(getattr(run, "mode", "") or "").lower()
    if mode == "textchat":
        kind = "Text chat"
    elif mode in ("smallwebrtc", "webrtc"):
        kind = "Web call"
    else:
        kind = f"{(outcome.direction or 'phone').capitalize()} call"
    parts = [kind]
    if outcome.disposition:
        parts.append(outcome.disposition.replace("_", " "))
    if outcome.duration_seconds:
        parts.append(f"{int(outcome.duration_seconds)} s")
    summary = ", ".join(parts)
    written = 0
    for contact_id in contact_ids:
        # ponytail: check-then-insert; two completion jobs racing could both write.
        if await db_client.crm_call_logged(
            organization_id, workflow_run_id, contact_id
        ):
            continue
        activity = await db_client.add_crm_activity(
            organization_id,
            contact_id=contact_id,
            kind="call",
            summary=summary,
            body=outcome.summary,
            details={
                "disposition": outcome.disposition,
                "duration_seconds": outcome.duration_seconds,
                "direction": outcome.direction,
            },
            workflow_run_id=workflow_run_id,
            actor_kind="system",
        )
        await sync.note_added(organization_id, activity)
        written += 1
    if written:
        logger.info(f"Call {workflow_run_id} added to {written} customer history(ies)")
    return written
