"""Fire-and-forget tasks that cannot be garbage-collected mid-run and never fail silently.

``asyncio`` keeps only a weak reference to a running task, so ``asyncio.create_task(...)``
with the result thrown away can lose the task before it finishes (documented in the
standard library), and an exception in it surfaces only as a late "never retrieved"
warning. ``spawn`` holds a strong reference until the task is done and logs a failure
with its traceback. Cancellation is not an error. Use it where the caller does not await
the task; code that awaits or cancels its own task keeps doing that.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any

from loguru import logger

_running: set[asyncio.Task] = set()


def spawn(coro: Coroutine[Any, Any, Any], *, name: str | None = None) -> asyncio.Task:
    task = (
        asyncio.create_task(coro)
        if name is None
        else asyncio.create_task(coro, name=name)
    )
    _running.add(task)
    task.add_done_callback(_finished)
    return task


def _finished(task: asyncio.Task) -> None:
    _running.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.opt(exception=error).error("Background task {} failed", task.get_name())


def running_count() -> int:
    """How many spawned tasks have not finished (for tests and shutdown diagnostics)."""
    return len(_running)


async def cancel_all() -> None:
    """Cancel what is still running and wait for it; for an orderly shutdown."""
    pending = list(_running)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
