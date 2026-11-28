"""The business clock. Production reads the real time; a test may pin a virtual one for the current task.

``virtual_time`` exists so a month of gym life (attendance, expiry, freezes, reminders) can be replayed in
seconds without touching the host clock. It refuses to switch on in production, and the pin lives in a
ContextVar, so it never leaks to another request or task."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime, tzinfo
from typing import Iterator

from api import constants
from api.enums import Environment

_virtual: ContextVar[datetime | None] = ContextVar("virtual_now", default=None)


def now() -> datetime:
    """Current time, timezone aware (UTC)."""
    return _virtual.get() or datetime.now(UTC)


def today(tz: tzinfo | None = None) -> date:
    """The business day in ``tz`` (local calendar day of ``now()``)."""
    return now().astimezone(tz).date() if tz else now().date()


def is_virtual() -> bool:
    return _virtual.get() is not None


@contextmanager
def virtual_time(moment: datetime) -> Iterator[None]:
    if constants.ENVIRONMENT == Environment.PRODUCTION.value:
        raise RuntimeError("The virtual clock cannot be used in production.")
    if moment.tzinfo is None:
        raise ValueError("A virtual time needs a timezone.")
    token = _virtual.set(moment.astimezone(UTC))
    try:
        yield
    finally:
        _virtual.reset(token)
