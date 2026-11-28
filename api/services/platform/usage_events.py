"""Durable usage events, written once per finished call.

Each event's key names its source (run id and kind), so the completion job running twice, a retry
after a crash, or a late telephony charge cannot count anything twice: the database ignores a key it
has. Costs keep their origin: ``provider`` is what the phone provider reported, ``estimated`` comes
from Ringent's configured rates (``api.services.billing.costs``), and an amount with no known rate
stays empty rather than becoming zero.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from loguru import logger

from api.db import db_client
from api.services.billing.costs import _model, cost_breakdown

FAILED_STATUSES = {"pipeline_error", "unexpected_error", "system_cancelled"}


def _base(run: Any, key: str, kind: str, quantity: float) -> dict[str, Any]:
    gathered = getattr(run, "gathered_context", None) or {}
    initial = getattr(run, "initial_context", None) or {}
    return {
        "organization_id": run.workflow.organization_id,
        "event_key": f"run:{run.id}:{key}",
        "kind": kind,
        "direction": initial.get("direction")
        if initial.get("direction") in ("inbound", "outbound")
        else None,
        "succeeded": gathered.get("call_status") not in FAILED_STATUSES,
        "workflow_id": run.workflow_id,
        "workflow_run_id": run.id,
        "quantity": quantity,
        "occurred_at": getattr(run, "created_at", None) or datetime.now(UTC),
        "meta": {},
    }


def build_run_events(run: Any, cost_info: dict[str, Any]) -> list[dict[str, Any]]:
    usage = getattr(run, "usage_info", None) or {}
    managed = cost_info.get("billing_tier") == "managed"
    events: list[dict[str, Any]] = []

    seconds = usage.get("call_duration_seconds")
    if isinstance(seconds, (int, float)) and seconds > 0:
        events.append(_base(run, "call_seconds", "call_seconds", float(seconds)))

    def priced(subset: dict[str, Any], part: str) -> dict[str, Any]:
        """Estimated cost of one provider's usage: only on Ringent's own keys, and only with a known rate."""
        if not managed:
            return {"cost_minor": None, "cost_source": None, "meta": {"own_keys": True}}
        result = cost_breakdown(subset, at=getattr(run, "created_at", None))
        if result["unpriced"]:
            return {"cost_minor": None, "cost_source": None, "meta": {"unpriced": True}}
        return {"cost_minor": result[part], "cost_source": "estimated", "meta": {}}

    for key, entry in (usage.get("llm") or {}).items():
        if not isinstance(entry, dict):
            continue
        tokens = (entry.get("prompt_tokens") or 0) + (
            entry.get("completion_tokens") or 0
        )
        if tokens:
            event = _base(run, f"llm:{_model(key)}", "llm_tokens", float(tokens))
            event.update(provider=_model(key), **priced({"llm": {key: entry}}, "llm"))
            events.append(event)
    for kind, name, part, unit in (
        ("stt", "stt_seconds", "stt", "seconds"),
        ("tts", "tts_chars", "tts", "chars"),
    ):
        for key, amount in (usage.get(kind) or {}).items():
            if isinstance(amount, (int, float)) and amount:
                event = _base(run, f"{kind}:{_model(key)}", name, float(amount))
                event.update(
                    provider=_model(key), **priced({kind: {key: amount}}, part)
                )
                events.append(event)

    telephony = cost_info.get("telephony_minor")
    if telephony is not None:
        events.append(telephony_event(run, float(telephony)))
    return events


def telephony_event(run: Any, minor: float) -> dict[str, Any]:
    seconds = (getattr(run, "usage_info", None) or {}).get("call_duration_seconds") or 0
    event = _base(run, "telephony", "telephony", float(seconds))
    event.update(
        provider=(getattr(run, "initial_context", None) or {}).get("provider"),
        cost_minor=minor,
        cost_source="provider",
    )
    return event


async def record_run_usage(run: Any, cost_info: dict[str, Any]) -> int:
    """Returns how many events were new. Never raises: metering must not fail a completed call."""
    try:
        return await db_client.add_usage_events(build_run_events(run, cost_info))
    except Exception as e:
        logger.error(f"Could not record usage for run {getattr(run, 'id', '?')}: {e}")
        return 0


async def record_late_telephony(workflow_run_id: int, minor: float) -> None:
    """The phone provider's charge can arrive after the run was metered."""
    try:
        run = await db_client.get_workflow_run_by_id(workflow_run_id)
        if run is not None and run.is_completed:
            await db_client.add_usage_events([telephony_event(run, minor)])
    except Exception as e:
        logger.error(f"Could not record telephony usage for run {workflow_run_id}: {e}")
