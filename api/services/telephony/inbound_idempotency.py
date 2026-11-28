"""Make an inbound-call webhook safe to receive twice.

A carrier that gets no answer in time sends the same webhook again. Without a
guard each delivery created its own workflow run and took its own concurrency
slot. This module puts a durable claim, keyed by the carrier's own call
identifier, in front of everything that allocates something.

Order of work in a route (signature already verified, so a forged request cannot
claim anything)::

    begin()            -> owner: carry on          duplicate: duplicate_response()
    acquire slot       -> limit reached: reject(claim, CONCURRENT_CALL_LIMIT)
    create run         -> points the claim at the run in the same transaction
    quota              -> refused: reject(claim, QUOTA_EXCEEDED)
    stream response    -> any failure: fail(claim)

Why a database row and not a Redis key: the claim must outlive a restart and be
seen by every worker and instance, and it must tie to the run that the same
transaction created. Redis still holds the concurrency slot; the two systems do
not commit together, so each failure between them is handled explicitly:

* claim written, slot refused      -> claim ``rejected`` (a redelivery gets the
  same refusal and never takes a slot)
* slot taken, run creation fails   -> the route releases the slot and settles the
  claim ``failed``; an unsettled claim is recovered by the lease below
* the process dies after the claim -> the claim stays ``claimed`` with no run; after
  ``INBOUND_CLAIM_LEASE_SECONDS`` one later delivery takes it over (a conditional
  UPDATE, so exactly one does), and the run is created only if the claim is still
  that attempt's. A slot the dead process took expires on its own in Redis.
* the process dies after the run exists -> the claim says ``run_created``; a
  redelivery gets a fresh stream instruction for that same run.

This protects call creation. It does not make billing or the carrier's other
callbacks idempotent.
"""

import asyncio
import re
import time
from dataclasses import dataclass

from fastapi import Response
from fastapi.responses import JSONResponse
from loguru import logger

from api import constants
from api.db import db_client
from api.db.inbound_call_claim_client import InboundClaim
from api.enums import WorkflowRunState
from api.errors.telephony_errors import TelephonyError
from api.services.observability import voice_metrics
from api.services.telephony import ws_auth
from api.utils.common import get_backend_endpoints
from api.utils.telephony_helper import generic_hangup_response

# Carriers use SIDs, UUIDs and base64-like control ids. Allow what they use; refuse
# whitespace, control characters and anything long enough to be a payload.
_CALL_ID = re.compile(r"[A-Za-z0-9._:@+=/~\-]{1,200}")
_POLL_INTERVAL = 0.1


def normalize_call_id(raw: object) -> str | None:
    """The carrier's call id as a claim key, or None when it cannot be one.

    Case is kept (some ids are case-sensitive). A phone number alone is never a
    key, and nothing is guessed from other fields.
    """
    text = str(raw or "").strip()
    return text if _CALL_ID.fullmatch(text) else None


@dataclass(frozen=True)
class Begin:
    """``owner``: carry on. ``duplicate``: answer from ``claim``. ``unprotected``: no usable id."""

    kind: str
    claim: InboundClaim | None = None


async def begin(
    *, organization_id: int, provider: str, normalized_data, workflow_id: int
) -> Begin:
    call_id = normalize_call_id(getattr(normalized_data, "call_id", None))
    if call_id is None:
        # Without a stable id there is nothing to key on. The call proceeds as it
        # always did (no deduplication), and this is counted so it is visible.
        voice_metrics.record_inbound_idempotency("no_identity", provider)
        logger.warning(
            "{} inbound webhook has no usable call id; it cannot be deduplicated",
            provider,
        )
        return Begin("unprotected")
    try:
        claim, owner = await db_client.claim_inbound_call(
            organization_id=organization_id,
            provider=provider,
            external_call_id=call_id,
            workflow_id=workflow_id,
            lease_seconds=constants.INBOUND_CLAIM_LEASE_SECONDS,
        )
    except Exception:  # noqa: BLE001 - counted, then the route's own handler decides
        voice_metrics.record_inbound_idempotency("claim_error", provider)
        raise
    if owner:
        voice_metrics.record_inbound_idempotency(
            "first" if claim.attempts == 1 else "takeover", provider
        )
        return Begin("owner", claim)
    return Begin("duplicate", claim)


async def _settle(claim: InboundClaim | None, state: str, reason: str | None) -> None:
    """Record how an attempt ended. Never raises: the lease recovers an unsettled claim."""
    if claim is None:
        return
    try:
        await db_client.settle_inbound_call_claim(claim.token, state, reason)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "could not settle inbound claim {} as {} ({})",
            claim.id,
            state,
            type(exc).__name__,
        )


async def reject(claim: InboundClaim | None, error: TelephonyError) -> None:
    """The call was refused (busy line, quota): a redelivery gets the same refusal."""
    await _settle(claim, "rejected", error.name)


async def fail(claim: InboundClaim | None) -> None:
    """The attempt died after allocating something; the run (if any) is already failed."""
    await _settle(claim, "failed", "internal_error")


async def _wait_while_processing(claim: InboundClaim) -> InboundClaim:
    deadline = time.monotonic() + constants.INBOUND_DUPLICATE_WAIT_SECONDS
    while claim.state == "claimed" and time.monotonic() < deadline:
        await asyncio.sleep(_POLL_INTERVAL)
        latest = await db_client.get_inbound_call_claim(claim.id)
        if latest is None:
            break
        claim = latest
    return claim


async def duplicate_response(
    *,
    claim: InboundClaim,
    provider_class,
    provider_instance,
    normalized_data,
    workflow_id: int,
    organization_id: int,
) -> Response:
    """Answer a redelivered webhook without creating or allocating anything."""
    provider = provider_class.PROVIDER_NAME

    if claim.workflow_id != workflow_id:
        # The same carrier call id now resolves to a different agent: not a
        # redelivery of what was claimed. Refuse rather than guess.
        voice_metrics.record_inbound_idempotency("conflict", provider)
        logger.warning("{} inbound call id reused for a different agent", provider)
        return generic_hangup_response()

    claim = await _wait_while_processing(claim)

    if claim.state == "claimed":
        # The first request is still working. A retryable error tells the carrier
        # to ask again (or fall back), instead of starting a second call.
        voice_metrics.record_inbound_idempotency("duplicate_processing", provider)
        return Response(status_code=503, headers={"Retry-After": "1"})

    if claim.state == "rejected":
        voice_metrics.record_inbound_idempotency("duplicate_rejected", provider)
        try:
            error = TelephonyError[claim.reason or ""]
        except KeyError:
            return generic_hangup_response()
        return provider_class.generate_validation_error_response(error)

    run_state = None
    if claim.state == "run_created" and claim.workflow_run_id is not None:
        run_state = await db_client.get_workflow_run_state(
            claim.workflow_run_id, organization_id
        )
    if run_state != WorkflowRunState.INITIALIZED.value:
        # Failed, finished, or already connected: there is nothing to start again.
        voice_metrics.record_inbound_idempotency("duplicate_terminal", provider)
        return generic_hangup_response()

    if getattr(provider_instance, "inbound_stream_is_a_command", False):
        # The first request already told the provider to answer. Acknowledge only.
        voice_metrics.record_inbound_idempotency("duplicate_acknowledged", provider)
        return JSONResponse({"status": "ok"})

    # Instructions are rebuilt, not replayed: the stored media URL carries an
    # expiring token. The run is the same one, so the socket claim still admits
    # exactly one connection.
    backend_endpoint, wss_backend_endpoint = await get_backend_endpoints()
    websocket_url = ws_auth.build_media_ws_url(
        wss_backend_endpoint, workflow_id, organization_id, claim.workflow_run_id
    )
    voice_metrics.record_inbound_idempotency("duplicate_replayed", provider)
    return await provider_instance.start_inbound_stream(
        websocket_url=websocket_url,
        workflow_run_id=claim.workflow_run_id,
        normalized_data=normalized_data,
        backend_endpoint=backend_endpoint,
    )
