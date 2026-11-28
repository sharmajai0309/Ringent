from loguru import logger

from api.db import db_client
from api.services.compliance.phone import customer_phone_number, normalize_phone_number

# Dispositions meaning the caller asked not to be called again.
OPT_OUT_DISPOSITIONS = {"do_not_call", "dnc"}


async def is_do_not_call(organization_id: int, phone_number: object) -> bool:
    normalized = normalize_phone_number(phone_number)
    if normalized is None:
        return False
    return await db_client.is_do_not_call_number(organization_id, normalized)


async def do_not_call_numbers(
    organization_id: int, phone_numbers: list[object]
) -> set[str]:
    """The normalized numbers among ``phone_numbers`` that must not be called."""
    normalized = [n for n in map(normalize_phone_number, phone_numbers) if n]
    return await db_client.get_do_not_call_numbers(organization_id, normalized)


async def add_to_do_not_call(
    organization_id: int,
    phone_numbers: list[object],
    *,
    source: str,
    note: str | None = None,
    workflow_run_id: int | None = None,
) -> tuple[int, list[str]]:
    """Add numbers to the list. Returns (newly added, invalid inputs)."""
    valid: list[str] = []
    invalid: list[str] = []
    for raw in phone_numbers:
        normalized = normalize_phone_number(raw)
        if normalized is None:
            invalid.append(str(raw))
        else:
            valid.append(normalized)
    added = await db_client.add_do_not_call_numbers(
        organization_id,
        valid,
        source=source,
        note=note,
        workflow_run_id=workflow_run_id,
    )
    return added, invalid


async def record_opt_out_from_run(workflow_run_id: int) -> bool:
    """Add the customer to the do-not-call list when the call ended with an
    opt-out disposition. Returns True when a number was added."""
    workflow_run, organization_id = await db_client.get_workflow_run_with_context(
        workflow_run_id
    )
    if workflow_run is None or organization_id is None:
        return False
    gathered = workflow_run.gathered_context or {}
    dispositions = {
        str(gathered.get(key) or "").strip().casefold()
        for key in ("call_disposition", "mapped_call_disposition")
    }
    if not dispositions & OPT_OUT_DISPOSITIONS:
        return False
    number = customer_phone_number(workflow_run.initial_context)
    if number is None:
        return False
    added, _ = await add_to_do_not_call(
        organization_id,
        [number],
        source="call",
        note="Caller asked not to be called again",
        workflow_run_id=workflow_run_id,
    )
    if added:
        logger.info(
            "Added the caller of run {} to the do-not-call list", workflow_run_id
        )
    return added > 0
