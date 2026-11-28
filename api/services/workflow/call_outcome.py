"""A flat summary of a finished call for post-call integrations (CRM sync,
WhatsApp follow-up): who the customer was, how the call went, and links to its
recording and transcript."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from api.constants import BACKEND_API_ENDPOINT
from api.services.compliance.phone import customer_phone_number

_NAME_KEYS = ("customer_name", "name", "caller_name", "full_name", "first_name")
_EMAIL_KEYS = ("customer_email", "email", "email_address")
# Telephony outcomes for calls that never reached a conversation.
NOT_CONNECTED_DISPOSITIONS = {
    "no-answer",
    "no_answer",
    "busy",
    "failed",
    "canceled",
    "cancelled",
    "error",
    "voicemail",
}


@dataclass
class CallOutcome:
    workflow_run_id: int
    agent_name: str | None
    direction: str | None
    phone_number: str | None
    customer_name: str | None
    customer_email: str | None
    disposition: str | None
    duration_seconds: float | None
    summary: str | None
    recording_url: str | None
    transcript_url: str | None
    call_time: str
    variables: dict[str, Any] = field(default_factory=dict)

    @property
    def connected(self) -> bool:
        disposition = (self.disposition or "").strip().casefold()
        if disposition in NOT_CONNECTED_DISPOSITIONS:
            return False
        return bool(self.duration_seconds) or bool(disposition)

    def note_text(self) -> str:
        """A plain-text call note for a CRM timeline."""
        lines = [f"Ringent call ({self.direction or 'call'}) - {self.call_time}"]
        if self.agent_name:
            lines.append(f"Agent: {self.agent_name}")
        if self.disposition:
            lines.append(f"Outcome: {self.disposition}")
        if self.duration_seconds:
            lines.append(f"Duration: {int(self.duration_seconds)}s")
        if self.summary:
            lines.append(f"Summary: {self.summary}")
        for key, value in self.variables.items():
            lines.append(f"{key}: {value}")
        if self.recording_url:
            lines.append(f"Recording: {self.recording_url}")
        if self.transcript_url:
            lines.append(f"Transcript: {self.transcript_url}")
        return "\n".join(lines)

    def as_context(self) -> dict[str, Any]:
        """Values for {{...}} templates."""
        return {
            "workflow_run_id": self.workflow_run_id,
            "agent_name": self.agent_name or "",
            "phone_number": self.phone_number or "",
            "customer_name": self.customer_name or "",
            "customer_email": self.customer_email or "",
            "disposition": self.disposition or "",
            "duration_seconds": int(self.duration_seconds or 0),
            "summary": self.summary or "",
            "recording_url": self.recording_url or "",
            "transcript_url": self.transcript_url or "",
            "call_time": self.call_time,
        }


def _first(values: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = values.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _qa_summary(annotations: dict) -> str | None:
    """The first non-empty summary written by a QA node, if any."""
    for key, result in (annotations or {}).items():
        if not key.startswith("qa_") or not isinstance(result, dict):
            continue
        for node_result in (result.get("node_results") or {}).values():
            summary = isinstance(node_result, dict) and node_result.get("summary")
            if isinstance(summary, str) and summary.strip():
                return summary.strip()
    return None


def _scalar_variables(gathered: dict) -> dict[str, Any]:
    """Extracted variables worth showing in a CRM note: short scalar values,
    without Ringent's own bookkeeping keys."""
    skip = {
        "call_disposition",
        "mapped_call_disposition",
        "provider",
        "call_id",
        "sip_call_id",
        *_NAME_KEYS,
        *_EMAIL_KEYS,
    }
    variables: dict[str, Any] = {}
    for key, value in (gathered or {}).items():
        if key in skip or key.startswith("_"):
            continue
        if isinstance(value, (str, int, float, bool)) and len(str(value)) <= 300:
            variables[key] = value
    return dict(list(variables.items())[:30])


def build_call_outcome(workflow_run: Any, public_token: str | None) -> CallOutcome:
    initial = workflow_run.initial_context or {}
    gathered = workflow_run.gathered_context or {}
    usage = workflow_run.usage_info or {}

    duration = usage.get("call_duration_seconds")
    try:
        duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration = None

    recording_url = transcript_url = None
    if public_token:
        base = f"{BACKEND_API_ENDPOINT}/api/v1/public/download/workflow/{public_token}"
        recording_url = f"{base}/recording" if workflow_run.recording_url else None
        transcript_url = f"{base}/transcript" if workflow_run.transcript_url else None

    workflow = getattr(workflow_run, "workflow", None)
    return CallOutcome(
        workflow_run_id=workflow_run.id,
        agent_name=getattr(workflow, "name", None),
        direction=initial.get("direction"),
        phone_number=customer_phone_number(initial),
        customer_name=_first(gathered, _NAME_KEYS) or _first(initial, _NAME_KEYS),
        customer_email=_first(gathered, _EMAIL_KEYS) or _first(initial, _EMAIL_KEYS),
        disposition=gathered.get("mapped_call_disposition")
        or gathered.get("call_disposition"),
        duration_seconds=duration,
        summary=_qa_summary(workflow_run.annotations or {}),
        recording_url=recording_url,
        transcript_url=transcript_url,
        call_time=(workflow_run.created_at or datetime.now(UTC)).isoformat(),
        variables=_scalar_variables(gathered),
    )


def disposition_matches(outcome: CallOutcome, allowed: str | None) -> bool:
    """Whether the call's disposition is in a comma-separated allowlist;
    an empty allowlist matches every call."""
    wanted = {d.strip().casefold() for d in (allowed or "").split(",") if d.strip()}
    if not wanted:
        return True
    return (outcome.disposition or "").strip().casefold() in wanted
