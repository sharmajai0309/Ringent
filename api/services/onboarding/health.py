"""What would stop a caller from reaching the agent right now.

The checklist says what is still to do; this says what is *wrong*. (A company that is
not approved cannot reach this at all: the API refuses it earlier, see
``organization_status``.) Each problem
names what the caller hears, in the owner's words, and where to fix it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from api.db import db_client
from api.services.billing.service import authorize_call
from api.services.onboarding.smb_agent import read_settings
from api.services.quota_service import _managed_models_missing
from api.services.workflow_generator.smb_template import CALL_DISPOSITIONS


@dataclass
class HealthFacts:
    wallet_ok: bool = True
    models_missing: bool = False
    numbers: list[dict[str, Any]] = field(default_factory=list)
    # The Quick-setup agent's live configurations; None when there is none.
    agent_configurations: dict[str, Any] | None = None


def evaluate(facts: HealthFacts) -> list[dict[str, str]]:
    """Problems, most serious first. Empty means calls get through."""

    def problem(key: str, message: str, href: str) -> dict[str, str]:
        return {"key": key, "message": message, "href": href}

    found: list[dict[str, str]] = []
    if facts.models_missing:
        found.append(
            problem(
                "voice_unavailable",
                "The voice service is not available on this server, so no call can start. Please contact support.",
                "/overview",
            )
        )
    if not facts.wallet_ok:
        found.append(
            problem(
                "wallet_empty",
                "Your wallet is empty, so callers hear that you cannot take calls. Add money to start answering again.",
                "/billing",
            )
        )
    for number in facts.numbers:
        if not number["active"]:
            continue
        label = number["address"]
        if not number["config_active"]:
            found.append(
                problem(
                    "provider_off",
                    f"The phone account behind {label} is switched off, so calls to it are not answered.",
                    "/telephony-configurations",
                )
            )
        elif (
            number["workflow_id"] is not None and number["workflow_status"] != "active"
        ):
            found.append(
                problem(
                    "agent_off",
                    f"The agent for {label} is switched off or deleted, so callers hear that you cannot take calls.",
                    "/telephony-configurations",
                )
            )
    configs = facts.agent_configurations
    if configs is not None:
        codes = {d.get("code") for d in configs.get("call_dispositions") or []}
        if not {d["code"] for d in CALL_DISPOSITIONS} <= codes:
            found.append(
                problem(
                    "outcomes_missing",
                    "Your agent has lost its call outcomes, so booking and message emails and the WhatsApp message will not be sent. Press Save on Edit my agent to put them back.",
                    "/agent-settings",
                )
            )
    return found


async def gather(organization_id: int) -> HealthFacts:
    rows = await db_client.get_all_workflows_for_listing(
        organization_id=organization_id, status="active"
    )
    configurations = None
    for row in sorted(rows, key=lambda r: r.id, reverse=True)[:50]:
        workflow = await db_client.get_workflow(row.id, organization_id=organization_id)
        if workflow and read_settings(workflow.workflow_configurations):
            configurations = workflow.workflow_configurations
            break
    return HealthFacts(
        wallet_ok=(await authorize_call(organization_id)).allowed,
        models_missing=await _managed_models_missing(organization_id),
        numbers=await db_client.list_numbers_for_health(organization_id),
        agent_configurations=configurations,
    )
