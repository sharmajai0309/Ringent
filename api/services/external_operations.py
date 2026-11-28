"""Keep a retry from repeating a write to an outside system.

Agent retries, provider timeouts, redelivered jobs and worker restarts can all ask for the same
write twice. Each write gets a key from organization, run, kind and arguments, recorded in
``external_operations`` before it is sent.

What this gives is **at-most-once**, not exactly-once: Cal.com, WhatsApp, the CRMs and MCP servers
offer no way to ask "did that arrive?". So:

- it worked: a repeat gets the stored result and nothing is sent;
- it failed for certain (refused, or never connected): it may be tried again;
- no answer (timeout, 5xx, cancelled, the worker died): the record says uncertain and it is **not**
  sent again in this run. The agent is told to say the team will confirm, not that it worked.

HTTP tools also send ``Idempotency-Key``, which makes a retry safe on servers that honour it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import httpx
from loguru import logger

from api.db import db_client
from api.db.external_operation_client import FAILED, SUCCEEDED, UNCERTAIN

# A write still "started" after this has lost its worker.
STALE_AFTER = timedelta(minutes=5)

UNCERTAIN_RESULT = {
    "status": "uncertain",
    "error": (
        "No confirmation came back, so this may or may not have happened. Do not try again "
        "and do not say it worked. Tell the caller the team will confirm."
    ),
}
RUNNING_RESULT = {
    "status": "uncertain",
    "error": "The same request is still being handled. Do not send it again.",
}


class OperationNotSent(RuntimeError):
    """The write certainly did not leave, so trying again cannot repeat it."""


class OutcomeUnknown(RuntimeError):
    """The write may have happened."""


def operation_key(run_id: Any, kind: str, identity: Any) -> str:
    canonical = json.dumps(identity, sort_keys=True, default=str)
    return hashlib.sha256(f"{run_id}:{kind}:{canonical}".encode()).hexdigest()


def _failed_for_certain(error: BaseException) -> bool:
    return isinstance(
        error, (httpx.ConnectError, httpx.ConnectTimeout, OperationNotSent)
    ) or bool(getattr(error, "definite_failure", False))


def _default_classify(result: Any) -> str:
    if isinstance(result, dict):
        if result.get("outcome_unknown"):
            return UNCERTAIN
        if result.get("status") == "error":
            return FAILED
    return SUCCEEDED


async def run_once(
    *,
    organization_id: int,
    workflow_run_id: int,
    kind: str,
    identity: Any,
    write: Callable[[], Awaitable[Any]],
    window_secs: float | None = None,
    classify: Callable[[Any], str] = _default_classify,
) -> Any:
    """Do ``write`` unless this run already did it. ``window_secs``: how long a success counts
    as the same request; None means the whole run. Uncertain always lasts the whole run."""
    key = operation_key(workflow_run_id, kind, identity)
    state, stored = await db_client.claim_external_operation(
        organization_id=organization_id,
        workflow_run_id=workflow_run_id,
        operation_key=key,
        kind=kind,
        window_secs=window_secs,
        stale_after=STALE_AFTER,
    )
    if state == "done":
        logger.info(
            f"Repeat of {kind} in run {workflow_run_id}: stored result returned"
        )
        return (stored or {}).get("value")
    if state == "running":
        return RUNNING_RESULT
    if state == "uncertain":
        return UNCERTAIN_RESULT

    async def finish(status: str, result: Any = None) -> None:
        await db_client.finish_external_operation(
            organization_id=organization_id,
            operation_key=key,
            status=status,
            result={"value": result} if status == SUCCEEDED else None,
        )

    try:
        result = await write()
    except asyncio.CancelledError:
        # The tool deadline, or shutdown. It may already have reached the other side.
        await asyncio.shield(finish(UNCERTAIN))
        raise
    except Exception as error:  # noqa: BLE001 - every error is sorted into the two kinds
        if _failed_for_certain(error):
            await finish(FAILED)
            raise
        await finish(UNCERTAIN)
        logger.warning(
            f"{kind} in run {workflow_run_id}: outcome unknown ({type(error).__name__})"
        )
        return UNCERTAIN_RESULT
    status = classify(result)
    await finish(status, result)
    return UNCERTAIN_RESULT if status == UNCERTAIN else result
