from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from loguru import logger

from api.services import external_operations
from api.services.integrations.base import IntegrationCompletionContext
from api.services.workflow.call_outcome import build_call_outcome, disposition_matches

from .clients import sync_hubspot, sync_leadsquared, sync_zoho
from .node import CrmSyncNodeData


async def _sync(data: CrmSyncNodeData, outcome) -> dict:
    if data.crm_provider == "hubspot":
        return await sync_hubspot(outcome, token=data.crm_api_key or "")
    if data.crm_provider == "leadsquared":
        return await sync_leadsquared(
            outcome,
            access_key=data.crm_api_key or "",
            secret_key=data.crm_api_secret or "",
            host=data.crm_region or "",
        )
    return await sync_zoho(
        outcome,
        refresh_token=data.crm_api_key or "",
        client_id=data.crm_client_id or "",
        client_secret=data.crm_api_secret or "",
        region=data.crm_region,
    )


async def run_completion(
    nodes: list[dict[str, Any]],
    context: IntegrationCompletionContext,
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    outcome = build_call_outcome(context.workflow_run, context.public_token)

    for node in nodes:
        node_id = node.get("id", "unknown")
        key = f"crm_{node_id}"
        try:
            data = CrmSyncNodeData.model_validate(node.get("data", {}))
        except Exception as exc:
            logger.warning(
                f"CRM Sync node #{node_id} failed validation, skipping: {exc}"
            )
            results[key] = {"error": "validation_failed"}
            continue

        if not data.crm_enabled:
            continue
        if not outcome.phone_number:
            results[key] = {"skipped": True, "reason": "no_phone_number"}
            continue
        if data.crm_only_connected and not outcome.connected:
            results[key] = {"skipped": True, "reason": "not_connected"}
            continue
        if not disposition_matches(outcome, data.crm_dispositions):
            results[key] = {"skipped": True, "reason": "disposition_not_selected"}
            continue

        try:

            async def send(data=data):
                return {
                    "provider": data.crm_provider,
                    **await _sync(data, outcome),
                    "synced_at": datetime.now(UTC).isoformat(),
                }

            # A redelivered job must not write this call to the CRM again.
            results[key] = await external_operations.run_once(
                organization_id=context.organization_id,
                workflow_run_id=context.workflow_run_id,
                kind="crm_sync",
                identity=node_id,
                write=send,
            )
        except Exception as exc:
            logger.error(
                f"CRM Sync ({data.crm_provider}) failed for node #{node_id}: {exc}"
            )
            results[key] = {"provider": data.crm_provider, "error": str(exc)[:500]}

    return results
