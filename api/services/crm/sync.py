"""External CRM sync through an outbox (``crm_sync_jobs``) run by ARQ.

A change in Ringent writes one job row keyed by record and version, so the same change
never queues twice. The worker sends it, records the external id in ``crm_external_links``
(unique both ways, so a retry cannot create a second Zoho record), and keeps the outcome
and error on the row: that row is the sync history the owner sees.

Direction is one way, Ringent to the external CRM. When the external CRM is authoritative
for contacts and the record changed there since the last sync, the job stops as
``conflict`` instead of overwriting; the owner decides. Disconnecting revokes the tokens
and cancels queued jobs; native records, links and history stay.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from loguru import logger

from api.db import db_client
from api.db.business_context import unscoped
from api.db.crm_models import (
    CrmActivityModel,
    CrmConnectionModel,
    CrmContactModel,
    CrmExternalLinkModel,
    CrmSyncJobModel,
)
from api.services.crm import zoho

PROVIDERS = ("zoho",)
MODES = ("external_only", "hybrid")
MAX_ATTEMPTS = 5
STUCK_AFTER = timedelta(minutes=10)
LOOKUP_TIMEOUT_SECS = 3.0


def _now() -> datetime:
    return datetime.now(UTC)


def default_authority(mode: str) -> dict[str, str]:
    return {"contact": "zoho" if mode == "external_only" else "ringent"}


async def live_connection(organization_id: int) -> CrmConnectionModel | None:
    return await db_client.live_crm_connection(organization_id)


# --------------------------------------------------------------------------- queueing


async def _queue(
    connection: CrmConnectionModel,
    record_type: str,
    local_id: int,
    operation: str,
    key: str,
) -> int | None:
    job_id = await db_client.queue_crm_sync_job(
        connection, record_type, local_id, operation, key
    )
    if job_id is not None:
        await _enqueue(job_id)
    return job_id


async def _enqueue(job_id: int) -> None:
    try:
        from api.tasks.arq import enqueue_job
        from api.tasks.function_names import FunctionNames

        await enqueue_job(
            FunctionNames.PROCESS_CRM_SYNC_JOB, job_id, _job_id=f"crm-sync-{job_id}"
        )
    except Exception as e:
        # The sweeper picks the row up; the change is not lost.
        logger.warning(f"Couldn't enqueue CRM sync job {job_id}: {e}")


async def contact_changed(organization_id: int, contact: CrmContactModel) -> None:
    """Queues the contact for the connected CRM, if there is one. Never raises."""
    try:
        connection = await live_connection(organization_id)
        if connection is None or connection.status == "disconnected":
            return
        version = int(contact.updated_at.timestamp() * 1000)
        await _queue(
            connection,
            "contact",
            contact.id,
            "upsert_contact",
            f"contact:{contact.id}:{version}",
        )
    except Exception as e:
        logger.warning(f"Couldn't queue CRM sync for contact {contact.id}: {e}")


async def note_added(organization_id: int, activity: CrmActivityModel) -> None:
    try:
        connection = await live_connection(organization_id)
        if connection is None or activity.contact_id is None:
            return
        await _queue(
            connection, "note", activity.id, "create_note", f"note:{activity.id}"
        )
    except Exception as e:
        logger.warning(f"Couldn't queue CRM sync for note {activity.id}: {e}")


# --------------------------------------------------------------------------- running


async def connector_for(connection: CrmConnectionModel) -> zoho.ZohoClient:
    """A client with a fresh access token; a refreshed token is saved, encrypted."""
    tokens = connection.tokens or {}
    if not tokens:
        raise zoho.ZohoError("This connection has no tokens. Connect Zoho again.")
    if zoho.needs_refresh(tokens):
        try:
            tokens = await zoho.refresh(tokens, connection.accounts_server or "")
        except zoho.ZohoError as e:
            if not e.retryable:
                await db_client.update_crm_connection(
                    connection.id,
                    status="error",
                    last_error="Zoho refused the saved access. Connect again.",
                )
            raise
        await db_client.update_crm_connection(connection.id, tokens=tokens)
    return zoho.ZohoClient(connection.api_domain or "", tokens["access_token"])


async def _mapping(connection_id: int) -> dict[str, str]:
    return await db_client.crm_field_mapping(connection_id, "contact") or dict(
        zoho.DEFAULT_CONTACT_MAPPING
    )


class _Conflict(Exception):
    pass


def _changed_externally(record: dict | None, link: CrmExternalLinkModel) -> bool:
    if not record or link.last_synced_at is None:
        return False
    try:
        modified = datetime.fromisoformat(str(record.get("Modified_Time")))
    except ValueError:
        return False
    return modified > link.last_synced_at + timedelta(seconds=5)


async def _push_contact(
    connection: CrmConnectionModel, client: zoho.ZohoClient, contact_id: int
) -> str:
    # The connection belongs to the organization; the record id names its own business.
    with unscoped():
        contact = await db_client.crm_get(
            CrmContactModel, connection.organization_id, contact_id
        )
    if contact is None or contact.deleted_at is not None:
        raise _Conflict("The contact was deleted in Ringent; nothing was sent.")
    record = zoho.contact_record(contact, await _mapping(connection.id))
    external_wins = (connection.authority or {}).get("contact") == "zoho"
    link = await db_client.get_crm_link(connection.id, "contact", contact.id)
    if link is not None:
        if external_wins and _changed_externally(
            await client.get(link.external_module or "Leads", link.external_id), link
        ):
            raise _Conflict(
                "Changed in Zoho since the last sync; Ringent did not overwrite it."
            )
        await client.update(link.external_module or "Leads", link.external_id, record)
        await db_client.save_crm_link(
            connection, contact.id, link.external_id, link.external_module or "Leads"
        )
        return link.external_id
    module = "Contacts" if contact.lifecycle == "customer" else "Leads"
    if contact.phone_normalized:
        matches = await client.search(module, phone=contact.phone_normalized)
        if len(matches) > 1:
            raise _Conflict(
                f"{len(matches)} Zoho {module} have this phone number; link one by hand."
            )
        if matches:
            external_id = str(matches[0]["id"])
            if not external_wins:
                await client.update(module, external_id, record)
            await db_client.save_crm_link(connection, contact.id, external_id, module)
            return external_id
    external_id, _action = await client.upsert(
        module, record, ["Phone"] if contact.phone_normalized else ["Email"]
    )
    await db_client.save_crm_link(connection, contact.id, external_id, module)
    return external_id


async def _push_note(
    connection: CrmConnectionModel, client: zoho.ZohoClient, activity_id: int
) -> str:
    with unscoped():
        activity = await db_client.crm_get(
            CrmActivityModel, connection.organization_id, activity_id
        )
    if activity is None or activity.contact_id is None:
        raise _Conflict("The note no longer exists.")
    link = await db_client.get_crm_link(connection.id, "contact", activity.contact_id)
    if link is None:
        # The contact's own job has not linked it yet; try again shortly.
        raise zoho.ZohoError("Waiting for the contact to sync first.", retryable=True)
    return await client.add_note(
        link.external_module or "Leads",
        link.external_id,
        f"Ringent: {activity.summary}",
        activity.body or activity.summary,
    )


async def process_job(job_id: int) -> str:
    """Runs one job; returns its new status. Safe to call twice: only a pending job runs."""
    job = await db_client.claim_crm_sync_job(job_id)
    if job is None:
        return "skipped"
    connection = await db_client.crm_get(
        CrmConnectionModel, job.organization_id, job.connection_id
    )
    if connection is None or connection.disconnected_at is not None:
        await db_client.finish_crm_sync_job(
            job.id, "cancelled", error="The CRM was disconnected."
        )
        return "cancelled"
    try:
        client = await connector_for(connection)
        if job.operation == "upsert_contact":
            external_id = await _push_contact(connection, client, job.local_id)
        elif job.operation == "create_note":
            external_id = await _push_note(connection, client, job.local_id)
        else:
            raise _Conflict(f"Unknown operation {job.operation}.")
    except _Conflict as e:
        await db_client.finish_crm_sync_job(job.id, "conflict", error=str(e))
        return "conflict"
    except zoho.ZohoError as e:
        if e.retryable and job.attempts < MAX_ATTEMPTS:
            delay = timedelta(minutes=2**job.attempts)
            await db_client.finish_crm_sync_job(
                job.id, "pending", error=str(e), retry_at=_now() + delay
            )
            return "pending"
        await db_client.finish_crm_sync_job(job.id, "failed", error=str(e))
        await db_client.update_crm_connection(connection.id, last_error=str(e)[:500])
        return "failed"
    except Exception as e:
        logger.exception(f"CRM sync job {job.id} failed")
        await db_client.finish_crm_sync_job(
            job.id, "failed", error=f"Unexpected error: {type(e).__name__}"
        )
        return "failed"
    await db_client.finish_crm_sync_job(job.id, "succeeded", external_id=external_id)
    await db_client.update_crm_connection(
        connection.id,
        last_synced_at=_now(),
        last_error=None,
        **({"status": "connected"} if connection.status == "error" else {}),
    )
    return "succeeded"


async def sweep() -> int:
    """Re-queues due jobs and releases ones a dead worker left running."""
    due = await db_client.due_crm_sync_jobs(STUCK_AFTER)
    for job_id in due:
        await _enqueue(job_id)
    return len(due)


async def retry(
    organization_id: int, job_id: int, resolution: str | None = None
) -> CrmSyncJobModel | None:
    """Puts a failed or conflicting job back in the queue. ``keep_ringent`` resolves a
    conflict by sending Ringent's version; ``keep_external`` drops the job instead."""
    job = await db_client.requeue_crm_sync_job(organization_id, job_id, resolution)
    if job is not None and job.status == "pending":
        await _enqueue(job.id)
    return job


async def disconnect(
    organization_id: int, connection_id: int
) -> CrmConnectionModel | None:
    connection = await db_client.crm_get(
        CrmConnectionModel, organization_id, connection_id
    )
    if connection is None or connection.disconnected_at is not None:
        return connection
    try:
        await zoho.revoke(connection.tokens or {}, connection.accounts_server or "")
    except Exception as e:
        # The tokens are deleted here either way; Zoho expires an unused one.
        logger.warning(
            f"Zoho token revoke failed for connection {connection_id}: {type(e).__name__}"
        )
    await db_client.close_crm_connection(connection_id)
    return await db_client.crm_get(CrmConnectionModel, organization_id, connection_id)


async def external_lookup(organization_id: int, phone: str) -> dict[str, Any] | None:
    """For a call, in external-only mode: the matching external record's safe fields,
    or None. Gives up after a few seconds so the call is not held up."""
    connection = await live_connection(organization_id)
    if (
        connection is None
        or connection.status != "connected"
        or connection.mode != "external_only"
    ):
        return None

    async def look() -> dict[str, Any] | None:
        client = await connector_for(connection)
        for module in ("Contacts", "Leads"):
            matches = await client.search(module, phone=phone)
            if len(matches) == 1:
                record = matches[0]
                return {
                    "source": "zoho",
                    "module": module,
                    "name": record.get("Full_Name") or record.get("Last_Name"),
                    "status": record.get("Lead_Status"),
                }
        return None

    try:
        return await asyncio.wait_for(look(), LOOKUP_TIMEOUT_SECS)
    except Exception as e:
        logger.warning(f"External CRM lookup failed: {type(e).__name__}")
        return None
