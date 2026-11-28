"""Recording helpers for the call-lifecycle metrics.

Every helper is a no-op while metrics are off and never raises into the call
path. Labels are bounded here, so a caller cannot put a run id, an organization,
a phone number or an exception message on a Prometheus series by accident.
"""

import re
import time
from datetime import UTC, datetime

from api.services.observability.metrics import get_runtime, valid_duration

# Lifecycle events, in the order a call passes them.
EVENTS = frozenset(
    {
        "inbound_received",
        "run_created",
        "stream_sent",
        "media_connected",
        "pipeline_ready",
    }
)

# Why a call or media socket was refused. Telephony validation errors map to
# their lower-case names; the media socket adds the reasons below.
REJECTION_REASONS = frozenset(
    {
        "provider_mismatch",
        "workflow_not_found",
        "account_validation_failed",
        "phone_number_not_configured",
        "signature_validation_failed",
        "concurrent_call_limit",
        "quota_exceeded",
        "general_auth_failed",
        "unsupported_provider",
        "not_inbound",
        "unauthorized",
        "run_not_found",
        "run_workflow_mismatch",
        "run_not_available",
        "wrong_run_mode",
        "internal_error",
    }
)

# EndTaskReason values (pipecat/utils/enums.py) -> outcome.
_FAILED = {"pipeline_error", "unexpected_error"}
_TIMED_OUT = {"call_duration_exceeded", "user_idle_max_duration_exceeded"}
_KNOWN_TERMINATIONS = {
    "call_duration_exceeded",
    "call_transferred",
    "end_call",
    "voicemail_detected",
    "user_idle_max_duration_exceeded",
    "user_hangup",
    "system_cancelled",
    "unexpected_error",
    "transfer_call",
    "pipeline_error",
}

_LABEL = re.compile(r"[a-z0-9_]{1,32}")
_DIRECTIONS = {"inbound", "outbound"}


def _provider(value: object) -> str:
    text = str(value or "").lower()
    return text if _LABEL.fullmatch(text) else "other"


def _direction(value: object) -> str:
    text = str(getattr(value, "value", value) or "").lower()
    return text if text in _DIRECTIONS else "unknown"


def termination_outcome(reason: str) -> str:
    if reason in _FAILED:
        return "failed"
    if reason in _TIMED_OUT:
        return "timed_out"
    return "completed"


def record_event(event: str, provider: object, direction: object) -> None:
    runtime = get_runtime()
    if runtime is None or event not in EVENTS:
        return
    runtime.call_events.add(
        1,
        {
            "event": event,
            "provider": _provider(provider),
            "direction": _direction(direction),
        },
    )


def record_rejection(stage: str, reason: object, provider: object = None) -> None:
    runtime = get_runtime()
    if runtime is None:
        return
    text = str(getattr(reason, "name", reason) or "").lower()
    runtime.call_rejections.add(
        1,
        {
            "stage": stage if stage in {"inbound_webhook", "media_socket"} else "other",
            "reason": text if text in REJECTION_REASONS else "other",
            "provider": _provider(provider),
        },
    )


IDEMPOTENCY_OUTCOMES = frozenset(
    {
        "first",
        "takeover",
        "no_identity",
        "claim_error",
        "claim_lost",
        "duplicate_replayed",
        "duplicate_acknowledged",
        "duplicate_processing",
        "duplicate_rejected",
        "duplicate_terminal",
        "conflict",
    }
)


def record_inbound_idempotency(outcome: str, provider: object) -> None:
    runtime = get_runtime()
    if runtime is None:
        return
    runtime.inbound_idempotency.add(
        1,
        {
            "outcome": outcome if outcome in IDEMPOTENCY_OUTCOMES else "other",
            "provider": _provider(provider),
        },
    )


def record_termination(reason: object) -> None:
    runtime = get_runtime()
    if runtime is None:
        return
    text = str(reason or "")
    text = text if text in _KNOWN_TERMINATIONS else "other"
    runtime.call_terminations.add(
        1, {"reason": text, "outcome": termination_outcome(text)}
    )


def record_setup_stage(
    stage: str, seconds: float, provider: object, direction: object
) -> None:
    runtime = get_runtime()
    if runtime is None or not valid_duration(seconds):
        return
    runtime.call_setup_latency.record(
        seconds,
        {
            "stage": stage,
            "provider": _provider(provider),
            "direction": _direction(direction),
        },
    )


# --- media-socket accept -> pipeline ready ---------------------------------
# Both ends run in the same worker (the socket and its pipeline share a
# process), so this one stage is timed with the monotonic clock. Keyed by run id
# in memory only; the id never reaches a label.
_SETUP_STARTED: dict[int, tuple[float, str, str]] = {}
_MAX_TRACKED = 5000  # a leak guard, far above real concurrency per worker


def mark_media_accepted(
    run_id: int, provider: object, direction: object, started: float | None = None
) -> None:
    """Start the accept-to-ready clock; ``started`` is a ``time.monotonic()`` reading."""
    if get_runtime() is None or len(_SETUP_STARTED) >= _MAX_TRACKED:
        return
    _SETUP_STARTED[run_id] = (
        time.monotonic() if started is None else started,
        _provider(provider),
        _direction(direction),
    )


def observe_pipeline_ready(run_id: int) -> None:
    started = _SETUP_STARTED.pop(run_id, None)
    if started is None:
        return
    began, provider, direction = started
    record_event("pipeline_ready", provider, direction)
    record_setup_stage(
        "media_accepted_to_pipeline_ready",
        time.monotonic() - began,
        provider,
        direction,
    )


def discard_setup(run_id: int) -> None:
    _SETUP_STARTED.pop(run_id, None)


def record_media_connected(workflow_run, provider: object, started: float) -> None:
    """The media socket won its run: count it and start the accept-to-ready clock.

    Never raises: a run that lacks a field, or a naive timestamp, only costs the
    measurement, never the call.
    """
    if get_runtime() is None:
        return
    try:
        direction = getattr(workflow_run, "call_type", None)
        record_event("media_connected", provider, direction)
        created = getattr(workflow_run, "created_at", None)
        if created is not None:
            # Two requests, maybe two workers: stored wall-clock time. A skewed
            # clock gives a negative age, which is dropped rather than recorded as
            # zero. For an outbound call this includes the time the phone rang.
            age = (datetime.now(UTC) - created).total_seconds()
            record_setup_stage(
                "run_created_to_media_connected", age, provider, direction
            )
        mark_media_accepted(
            getattr(workflow_run, "id", 0), provider, direction, started=started
        )
    except Exception:  # noqa: BLE001 - observability must not touch the call
        return
