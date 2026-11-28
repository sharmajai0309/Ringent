"""What a run costs Ringent on its managed providers, from ``workflow_run.usage_info``.

Rates are kept in paise. The defaults come from the providers' public price
pages (October 2026, peak rates where a provider has them) and a dollar rate
of ``BILLING_USD_INR``. Real invoices win: override any rate with
``BILLING_PROVIDER_PRICES``, a JSON object of the same shape as ``_DEFAULTS``
in paise, e.g. ``{"tts": {"bulbul:v3": 3000}}``.

A model with no rate is never counted as free: it is listed under
``unpriced`` so the number can be read as incomplete.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from typing import Any

from loguru import logger

USD_INR = float(os.getenv("BILLING_USD_INR", "84"))


def _usd(dollars: float) -> float:
    return dollars * USD_INR * 100


# LLM: paise per 1M tokens (input on a cache miss, cached input, output).
# STT: paise per minute of audio. TTS: paise per 10,000 characters.
_DEFAULTS: dict[str, dict[str, Any]] = {
    "llm": {
        # deepseek-chat answers as deepseek-flash with thinking off (seen in its replies, 2026-10-31).
        "deepseek-chat": {
            "input": _usd(0.30),
            "cached": _usd(0.006),
            "output": _usd(1.20),
        },
        "deepseek-flash": {
            "input": _usd(0.30),
            "cached": _usd(0.006),
            "output": _usd(1.20),
        },
        "deepseek-v4-pro": {
            "input": _usd(1.32),
            "cached": _usd(0.044),
            "output": _usd(3.96),
        },
        "openai/gpt-oss-120b": {
            "input": _usd(0.15),
            "cached": _usd(0.075),
            "output": _usd(0.60),
        },
        "openai/gpt-oss-20b": {
            "input": _usd(0.075),
            "cached": _usd(0.0375),
            "output": _usd(0.30),
        },
        "gpt-4.1-mini": {
            "input": _usd(0.40),
            "cached": _usd(0.10),
            "output": _usd(1.60),
        },
        "openai/gpt-4o-mini": {
            "input": _usd(0.15),
            "cached": _usd(0.075),
            "output": _usd(0.60),
        },
        "openai/gpt-4o": {
            "input": _usd(2.50),
            "cached": _usd(1.25),
            "output": _usd(10.00),
        },
    },
    # Deepgram pay-as-you-go, per second. Managed agents send one language (hi, en, ...),
    # which is the monolingual rate; "multi" would be $0.0092.
    "stt": {
        "nova-3-general": _usd(0.0077),
        "nova-3": _usd(0.0077),
    },
    # Sarvam pay-as-you-go, GST extra.
    "tts": {
        "bulbul:v3": 3000,
    },
}


def _load_rates() -> dict[str, dict[str, Any]]:
    rates = {kind: dict(table) for kind, table in _DEFAULTS.items()}
    raw = os.getenv("BILLING_PROVIDER_PRICES", "").strip()
    if not raw:
        return rates
    try:
        for kind, table in json.loads(raw).items():
            rates.setdefault(kind, {}).update(table)
    except (ValueError, AttributeError) as e:
        logger.error(f"BILLING_PROVIDER_PRICES is not valid JSON, using defaults: {e}")
    return rates


RATES = _load_rates()


def _model(key: str) -> str:
    # usage_info keys look like "OpenAILLMService#0|||deepseek-chat".
    return key.split("|||", 1)[-1]


def _deepseek_off_peak(at: datetime) -> bool:
    """DeepSeek charges half outside 01:00-04:00 and 06:00-10:00 UTC, Monday to Friday."""
    at = at.astimezone(UTC)
    return at.weekday() >= 5 or not (1 <= at.hour < 4 or 6 <= at.hour < 10)


def cost_breakdown(
    usage_info: dict[str, Any] | None,
    telephony_minor: float | None = None,
    at: datetime | None = None,
) -> dict[str, Any]:
    """Paise per expense type for one run, plus the total and any unpriced models.

    ``at`` is when the run happened; without it DeepSeek is priced at its peak rate.
    Checked 2026-10-31: tokens after a top-up priced off-peak came to 3.4 cents and
    the balance fell by 3 cents. Chinese holidays, also off-peak, are not known here.
    """
    usage_info = usage_info or {}
    parts = {"llm": 0.0, "stt": 0.0, "tts": 0.0}
    unpriced: list[str] = []

    for key, entry in (usage_info.get("llm") or {}).items():
        if not isinstance(entry, dict):
            continue
        rate = RATES["llm"].get(_model(key))
        prompt = entry.get("prompt_tokens") or 0
        output = entry.get("completion_tokens") or 0
        if rate is None:
            if prompt or output:
                unpriced.append(_model(key))
            continue
        # Cached tokens are a cheaper part of prompt_tokens, not extra to it.
        cached = min(entry.get("cache_read_input_tokens") or 0, prompt)
        factor = (
            0.5
            if _model(key).startswith("deepseek") and at and _deepseek_off_peak(at)
            else 1
        )
        parts["llm"] += (
            factor
            * (
                (prompt - cached) * rate["input"]
                + cached * rate["cached"]
                + output * rate["output"]
            )
            / 1_000_000
        )

    for kind, per_unit in (("stt", 60), ("tts", 10_000)):
        for key, amount in (usage_info.get(kind) or {}).items():
            if not isinstance(amount, (int, float)) or not amount:
                continue
            rate = RATES[kind].get(_model(key))
            if rate is None:
                unpriced.append(_model(key))
                continue
            parts[kind] += amount * rate / per_unit

    if telephony_minor is not None:
        parts["telephony"] = telephony_minor
    out = {k: round(v, 2) for k, v in parts.items()}
    out["total"] = round(sum(parts.values()), 2)
    out["unpriced"] = sorted(set(unpriced))
    return out


# Where the phone provider's own charge for a run is kept until costing (see status_processor).
TELEPHONY_COST_KEY = "telephony_cost_minor"


async def record_telephony_cost(workflow_run_id: int, cost_usd: float) -> None:
    """Keep the phone provider's charge for a run; it can arrive before or after costing."""
    from api.db import db_client

    minor = round(_usd(cost_usd), 2)
    run = await db_client.update_workflow_run(
        workflow_run_id, extra={TELEPHONY_COST_KEY: minor}
    )
    from api.services.platform.usage_events import record_late_telephony

    await record_late_telephony(workflow_run_id, minor)
    if (run.cost_info or {}).get("billing_tier"):
        await db_client.update_workflow_run(
            workflow_run_id, cost_info={**run.cost_info, "telephony_minor": minor}
        )


async def _billing_tier(workflow_run) -> str:
    from api.services.billing.service import (
        BILLING_TIER_BYOK,
        BILLING_TIER_KEY,
        BILLING_TIER_MANAGED,
    )

    tier = (getattr(workflow_run, "extra", None) or {}).get(BILLING_TIER_KEY)
    if tier:
        return tier
    # Text chats never pass through the call start that records the tier.
    from api.db import db_client
    from api.services.configuration.ai_model_configuration import (
        get_effective_ai_model_configuration_for_workflow,
    )

    organization_id = workflow_run.workflow.organization_id
    config = await get_effective_ai_model_configuration_for_workflow(
        organization_id=organization_id,
        workflow_configurations=await db_client.get_definition_configurations(
            workflow_run.definition_id, organization_id=organization_id
        ),
    )
    return BILLING_TIER_MANAGED if config.is_managed else BILLING_TIER_BYOK


async def record_run_cost(workflow_run) -> dict[str, Any]:
    """Store what this run cost Ringent in ``cost_info``. Safe to call again.

    Only managed runs cost Ringent for AI; on the customer's own keys their
    providers bill them. The phone line is the number owner's account today, so
    it is kept beside the total, not inside it.
    """
    from api.db import db_client

    tier = await _billing_tier(workflow_run)
    cost_info = {
        **(getattr(workflow_run, "cost_info", None) or {}),
        "billing_tier": tier,
        "our_cost_minor": cost_breakdown(
            workflow_run.usage_info, at=getattr(workflow_run, "created_at", None)
        )
        if tier == "managed"
        else None,
        "usd_inr": USD_INR,
    }
    telephony = (getattr(workflow_run, "extra", None) or {}).get(TELEPHONY_COST_KEY)
    if telephony is not None:
        cost_info["telephony_minor"] = telephony
    await db_client.update_workflow_run(workflow_run.id, cost_info=cost_info)
    return cost_info
