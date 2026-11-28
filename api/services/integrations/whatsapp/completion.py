from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from loguru import logger

from api.services import external_operations
from api.services.integrations.base import IntegrationCompletionContext
from api.services.workflow.call_outcome import build_call_outcome, disposition_matches
from api.utils.template_renderer import render_template

from .client import send_template
from .node import WhatsAppFollowupNodeData


def template_context(outcome, workflow_run) -> dict[str, Any]:
    return {
        **outcome.as_context(),
        "initial_context": workflow_run.initial_context or {},
        "gathered_context": workflow_run.gathered_context or {},
    }


def body_parameters(
    data: WhatsAppFollowupNodeData, context: dict[str, Any]
) -> list[str]:
    lines = [
        line
        for line in (data.whatsapp_body_parameters or "").splitlines()
        if line.strip()
    ]
    return [str(render_template(line, context) or "") for line in lines]


async def run_completion(
    nodes: list[dict[str, Any]],
    context: IntegrationCompletionContext,
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    workflow_run = context.workflow_run
    outcome = build_call_outcome(workflow_run, context.public_token)
    render_context = template_context(outcome, workflow_run)

    for node in nodes:
        node_id = node.get("id", "unknown")
        key = f"whatsapp_{node_id}"
        try:
            data = WhatsAppFollowupNodeData.model_validate(node.get("data", {}))
        except Exception as exc:
            logger.warning(
                f"WhatsApp node #{node_id} failed validation, skipping: {exc}"
            )
            results[key] = {"error": "validation_failed"}
            continue

        if not data.whatsapp_enabled:
            continue
        if not outcome.phone_number:
            results[key] = {"skipped": True, "reason": "no_phone_number"}
            continue
        if data.whatsapp_only_connected and not outcome.connected:
            results[key] = {"skipped": True, "reason": "not_connected"}
            continue
        if not disposition_matches(outcome, data.whatsapp_dispositions):
            results[key] = {"skipped": True, "reason": "disposition_not_selected"}
            continue

        try:

            async def send(data=data):
                delivery = await send_template(
                    phone_number_id=data.whatsapp_phone_number_id or "",
                    access_token=data.whatsapp_access_token or "",
                    to=outcome.phone_number,
                    template_name=(data.whatsapp_template_name or "").strip(),
                    language=(data.whatsapp_language or "en").strip(),
                    body_parameters=body_parameters(data, render_context),
                )
                return {
                    **delivery,
                    "template": data.whatsapp_template_name,
                    "to": outcome.phone_number,
                    "sent_at": datetime.now(UTC).isoformat(),
                }

            # A redelivered job must not message the caller twice.
            results[key] = await external_operations.run_once(
                organization_id=context.organization_id,
                workflow_run_id=context.workflow_run_id,
                kind="whatsapp_followup",
                identity=node_id,
                write=send,
            )
        except Exception as exc:
            logger.error(f"WhatsApp follow-up failed for node #{node_id}: {exc}")
            results[key] = {"error": str(exc)[:500]}

    return results
