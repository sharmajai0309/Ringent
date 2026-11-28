from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from typing import Any

from loguru import logger

from api.services import external_operations
from api.services.email.sender import Email, email_configured, send_email
from api.services.integrations.base import IntegrationCompletionContext
from api.services.workflow.call_outcome import build_call_outcome, disposition_matches
from api.utils.template_renderer import render_template

from .node import EmailFollowupNodeData


def _template_context(outcome, workflow_run) -> dict[str, Any]:
    return {
        **outcome.as_context(),
        "initial_context": workflow_run.initial_context or {},
        "gathered_context": workflow_run.gathered_context or {},
    }


def _lines(outcome) -> list[tuple[str, str]]:
    """The facts worth putting in the mail, label first."""
    rows: list[tuple[str, str]] = []
    if outcome.customer_name:
        rows.append(("Name", outcome.customer_name))
    if outcome.phone_number:
        rows.append(("Phone", outcome.phone_number))
    for key, value in outcome.variables.items():
        if key == "customer_name" or value in (None, ""):
            continue
        rows.append((key.replace("_", " ").capitalize(), str(value)))
    if outcome.disposition:
        rows.append(("Outcome", outcome.disposition))
    if outcome.summary:
        rows.append(("Summary", outcome.summary))
    if outcome.recording_url:
        rows.append(("Recording", outcome.recording_url))
    if outcome.transcript_url:
        rows.append(("Transcript", outcome.transcript_url))
    return rows


def build_email(to: str, subject: str, outcome) -> Email:
    rows = _lines(outcome)
    heading = (
        f"Call handled by {outcome.agent_name}" if outcome.agent_name else "New call"
    )
    text = "\n".join([heading, *(f"{label}: {value}" for label, value in rows)])
    cells = "".join(
        f'<tr><td style="padding:6px 12px 6px 0;color:#78716c;vertical-align:top">'
        f'{escape(label)}</td><td style="padding:6px 0">{escape(value)}</td></tr>'
        for label, value in rows
    )
    html = (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f5f5f4;'
        'font-family:Arial,sans-serif;color:#1c1917"><table role="presentation" '
        'style="max-width:560px;margin:0 auto;background:#fff;border-radius:8px;'
        'padding:28px"><tr><td><p style="font-size:18px;font-weight:bold;margin:0 0 4px">'
        f'Ringent</p><p style="font-size:15px;margin:0 0 16px">{escape(heading)}</p>'
        f'<table role="presentation" style="font-size:15px">{cells}</table>'
        "</td></tr></table></body></html>"
    )
    return Email(to=to, subject=subject, text=text, html=html)


async def run_completion(
    nodes: list[dict[str, Any]],
    context: IntegrationCompletionContext,
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    workflow_run = context.workflow_run
    outcome = build_call_outcome(workflow_run, context.public_token)
    render_context = _template_context(outcome, workflow_run)

    for node in nodes:
        node_id = node.get("id", "unknown")
        key = f"email_{node_id}"
        try:
            data = EmailFollowupNodeData.model_validate(node.get("data", {}))
        except Exception as exc:
            logger.warning(f"Email node #{node_id} failed validation, skipping: {exc}")
            results[key] = {"error": "validation_failed"}
            continue

        if not data.email_enabled:
            continue
        if data.email_only_connected and not outcome.connected:
            results[key] = {"skipped": True, "reason": "not_connected"}
            continue
        if not disposition_matches(outcome, data.email_dispositions):
            results[key] = {"skipped": True, "reason": "disposition_not_selected"}
            continue

        try:
            subject = str(render_template(data.email_subject, render_context) or "")
            email = build_email(
                data.email_recipient.strip(), subject.strip() or "New call", outcome
            )

            async def send(email=email):
                await send_email(email)
                return {
                    "to": email.to,
                    "sent_at": datetime.now(UTC).isoformat(),
                    # With EMAIL_PROVIDER=log the mail only reaches the server log.
                    "delivery": "sent" if email_configured() else "logged_only",
                }

            # A redelivered job must not mail the owner twice.
            results[key] = await external_operations.run_once(
                organization_id=context.organization_id,
                workflow_run_id=context.workflow_run_id,
                kind="email_followup",
                identity=node_id,
                write=send,
            )
        except Exception as exc:
            logger.error(f"Email follow-up failed for node #{node_id}: {exc}")
            results[key] = {"error": str(exc)[:500]}

    return results
