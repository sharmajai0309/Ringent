"""The settings every ready-made agent must carry, and the few the owner may tune.

Whatever the owner changes in the editor, a business agent keeps a working
baseline: the call outcomes that the emails and WhatsApp message are keyed on, and
sane call-length and pause limits. ``apply_baseline`` is run every time the agent
is created, rerun or edited, and puts back anything that is missing or out of range.
"""

from __future__ import annotations

from typing import Any

from api.schemas.workflow_configurations import (
    DEFAULT_MAX_CALL_DURATION_SECONDS,
    DEFAULT_MAX_USER_IDLE_TIMEOUT_SECONDS,
    DEFAULT_USER_SPEECH_TIMEOUT_SECONDS,
    MAX_CALL_DURATION_SECONDS,
    MAX_USER_SPEECH_TIMEOUT_SECONDS,
)
from api.services.workflow_generator.smb_template import CALL_DISPOSITIONS

# How long one call may last, in minutes. A call longer than this is ended, so this
# is also what stops one stuck call from using up the wallet.
CALL_MINUTES = (2, 3, 5, 10, 15, 20)
DEFAULT_CALL_MINUTES = DEFAULT_MAX_CALL_DURATION_SECONDS // 60

# How long the agent waits after the caller stops speaking before it answers.
REPLY_SPEED = {
    "fast": 0.4,
    "normal": DEFAULT_USER_SPEECH_TIMEOUT_SECONDS,
    "patient": 1.0,
}


def _in_range(value: Any, low: float, high: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and low <= value <= high
    )


def call_minutes_of(configurations: dict | None) -> int | None:
    """The call-length choice the live settings match, or None for a custom value."""
    seconds = (configurations or {}).get(
        "max_call_duration", DEFAULT_MAX_CALL_DURATION_SECONDS
    )
    return next((m for m in CALL_MINUTES if m * 60 == seconds), None)


def reply_speed_of(configurations: dict | None) -> str | None:
    """The reply-speed choice the live settings match, or None for a custom value."""
    wait = (configurations or {}).get(
        "user_speech_timeout", DEFAULT_USER_SPEECH_TIMEOUT_SECONDS
    )
    return next((k for k, v in REPLY_SPEED.items() if v == wait), None)


def apply_baseline(configurations: dict | None, settings: dict) -> dict:
    """Return the configurations with the baseline in place.

    Missing or out-of-range values are replaced by the defaults; a value the owner
    set that is valid is kept. ``max_call_minutes`` and ``reply_speed`` in
    ``settings`` (when not None) are the owner's own choice and win.
    """
    out = dict(configurations or {})
    if not _in_range(out.get("max_call_duration"), 1, MAX_CALL_DURATION_SECONDS):
        out["max_call_duration"] = DEFAULT_MAX_CALL_DURATION_SECONDS
    if not _in_range(
        out.get("user_speech_timeout"), 0.1, MAX_USER_SPEECH_TIMEOUT_SECONDS
    ):
        out["user_speech_timeout"] = DEFAULT_USER_SPEECH_TIMEOUT_SECONDS
    if not _in_range(out.get("max_user_idle_timeout"), 1, 600):
        out["max_user_idle_timeout"] = DEFAULT_MAX_USER_IDLE_TIMEOUT_SECONDS
    if settings.get("max_call_minutes") in CALL_MINUTES:
        out["max_call_duration"] = settings["max_call_minutes"] * 60
    if settings.get("reply_speed") in REPLY_SPEED:
        out["user_speech_timeout"] = REPLY_SPEED[settings["reply_speed"]]
    # The owner emails and the WhatsApp message fire on these outcomes: always listed.
    out["call_dispositions"] = CALL_DISPOSITIONS
    return out
