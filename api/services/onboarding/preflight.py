"""Before an agent goes live: what is missing, from facts, with where to fix it.

``ready`` is true only when every required check passes. Recommended checks (opening hours,
knowledge, CRM) never block it, but they are listed so the owner can decide.
"""

from __future__ import annotations

from typing import Any

from api.db import db_client
from api.services.billing.service import authorize_call
from api.services.onboarding.smb_agent import read_settings
from api.services.platform import plans
from api.services.quota_service import _managed_models_missing


def _check(
    key: str, ok: bool, required: bool, message: str, href: str
) -> dict[str, Any]:
    return {
        "key": key,
        "ok": bool(ok),
        "required": required,
        "message": message,
        "href": href,
    }


def _start_prompt_present(definition: dict | None) -> bool:
    for node in (definition or {}).get("nodes") or []:
        if node.get("type") == "startCall":
            data = node.get("data") or {}
            return bool((data.get("prompt") or "").strip())
    return False


async def run(organization_id: int, workflow_id: int) -> dict[str, Any] | None:
    workflow = await db_client.get_workflow(
        workflow_id, organization_id=organization_id
    )
    if workflow is None:
        return None
    settings = read_settings(workflow.workflow_configurations)
    numbers = [
        n
        for n in await db_client.list_numbers_for_health(organization_id)
        if n["workflow_id"] == workflow_id and n["active"]
    ]
    blocked = await plans.calls_blocked_reason(organization_id)
    docs = await db_client.org_knowledge_stats(organization_id)
    crm_installed = bool(await db_client.org_template_installations(organization_id))
    tested = any(
        [
            await db_client.has_run_in_channel(organization_id, "web"),
            await db_client.has_run_in_channel(organization_id, "chat"),
        ]
    )
    checks = [
        _check(
            "published",
            workflow.released_definition_id is not None,
            True,
            "The agent has no published version. Publish it so calls use it.",
            f"/workflow/{workflow_id}",
        ),
        _check(
            "greeting",
            _start_prompt_present(workflow.workflow_definition),
            True,
            "The first step has no instructions, so the agent would not know what to say.",
            f"/workflow/{workflow_id}",
        ),
        _check(
            "status",
            getattr(workflow.status, "value", workflow.status) == "active",
            True,
            "The agent is paused or archived.",
            f"/workflow/{workflow_id}",
        ),
        _check(
            "number",
            bool(numbers),
            True,
            "No phone number sends calls to this agent.",
            "/telephony-configurations",
        ),
        _check(
            "provider",
            bool(numbers) and all(n["config_active"] for n in numbers),
            True,
            "The phone account behind its number is switched off.",
            "/telephony-configurations",
        ),
        _check(
            "models",
            not await _managed_models_missing(organization_id),
            True,
            "The voice service is not available on this server.",
            "/model-configurations",
        ),
        _check(
            "wallet",
            (await authorize_call(organization_id)).allowed,
            True,
            "The wallet is empty, so callers would hear that you cannot take calls.",
            "/billing",
        ),
        _check(
            "plan",
            blocked is None,
            True,
            blocked[1] if blocked else "",
            "/subscription",
        ),
        _check(
            "tested",
            tested,
            True,
            "Nobody has talked to this agent in the browser yet.",
            "/overview",
        ),
        _check(
            "hours",
            bool(settings and settings.get("hours")),
            False,
            "Opening hours are not set, so the agent cannot tell callers when you are open.",
            "/agent-settings",
        ),
        _check(
            "knowledge",
            docs["documents"] > 0,
            False,
            "No documents in the knowledge base: the agent only knows what is in its instructions.",
            "/files",
        ),
        _check(
            "crm",
            not (settings or {}).get("use_crm") or crm_installed,
            False,
            "The agent is set to use the CRM but no business template is installed.",
            "/crm",
        ),
    ]
    return {
        "workflow_id": workflow_id,
        "ready": all(c["ok"] for c in checks if c["required"]),
        "checks": checks,
    }
