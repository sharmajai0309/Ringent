"""What separates a model's tool call from the outside world.

The model chooses only the parameters a tool declares. Anything configured by the
owner stays out of its reach, what comes back is cut down before the model sees it,
and a repeated write does not happen twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

MAX_RESULT_CHARS = 8000
REDACTED = "[redacted]"
# The last word of a key, so "pincode" and "token_count" stay readable.
_SENSITIVE_KEY = re.compile(
    r"passw(or)?d|((^|[_\-.])("
    r"pwd|secret|token|api[_\-]?key|apikey|authorization|cookie|"
    r"credentials?|private[_\-]?key|otp|cvv|pin"
    r")$)",
    re.IGNORECASE,
)


def declared_parameters(config: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in config.get("parameters", []) or [] if p.get("name")]


def redact_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: REDACTED if _SENSITIVE_KEY.search(str(k)) else redact_sensitive(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(v) for v in value]
    return value


def minimize_tool_result(result: Any) -> Any:
    """The form of a tool's result the model may see: no secret fields, limited size."""
    cleaned = redact_sensitive(result)
    text = cleaned if isinstance(cleaned, str) else json.dumps(cleaned, default=str)
    if len(text) <= MAX_RESULT_CHARS:
        return cleaned
    if isinstance(cleaned, str):
        return text[:MAX_RESULT_CHARS] + " [cut short]"
    outer = {
        k: cleaned[k]
        for k in ("status", "status_code")
        if isinstance(cleaned, dict) and k in cleaned
    }
    return {**outer, "data": text[:MAX_RESULT_CHARS], "truncated": True}


def argument_names(arguments: dict[str, Any] | None) -> list[str]:
    """What may be logged about a tool call: names, never values."""
    return sorted(str(k) for k in (arguments or {}))


def idempotency_key(run_id: Any, tool_id: Any, arguments: dict[str, Any] | None) -> str:
    canonical = json.dumps(arguments or {}, sort_keys=True, default=str)
    return hashlib.sha256(f"{run_id}:{tool_id}:{canonical}".encode()).hexdigest()


class RepeatedCallGuard:
    """One per call. The model sometimes sends the same write again, for example after
    a timeout or in a parallel call: while the first runs or for ``window_secs`` after
    it worked, the repeat gets the first result. A failed write can be tried again.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._running: dict[str, asyncio.Future] = {}
        self._done: dict[str, tuple[float, Any]] = {}

    async def run(
        self, key: str, window_secs: float, write: Callable[[], Awaitable[Any]]
    ) -> Any:
        if key in self._running:
            return await asyncio.shield(self._running[key])
        done = self._done.get(key)
        if done and self._clock() - done[0] < window_secs:
            return done[1]
        future = asyncio.get_running_loop().create_future()
        self._running[key] = future
        try:
            result = await write()
        except BaseException as e:
            future.set_exception(e)
            future.exception()  # read here, in case nobody is waiting on it
            raise
        else:
            future.set_result(result)
            if not (isinstance(result, dict) and result.get("status") == "error"):
                self._done[key] = (self._clock(), result)
            return result
        finally:
            del self._running[key]
