"""The business a piece of work runs for, and the one place that enforces it.

A request, an agent tool call or a background job runs for one business workspace of one
organization. The routes (and the code that starts an agent call) set it with
``use_business``; ``api.db.business_scope`` then adds ``business_id = <that business>`` to
every read, update and delete of a business-owned model and stamps every new row with it.
A query that forgets the business therefore cannot leak another business's rows, and
running a business-owned query with no business set raises instead of returning everything.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator


class BusinessContextError(RuntimeError):
    """A business-owned table was used with no business set (or with the wrong one)."""


_business_id: ContextVar[int | None] = ContextVar("business_id", default=None)
_unscoped: ContextVar[bool] = ContextVar("business_unscoped", default=False)


def current_business_id() -> int | None:
    return _business_id.get()


def is_unscoped() -> bool:
    return _unscoped.get()


@contextmanager
def use_business(business_id: int) -> Iterator[None]:
    token = _business_id.set(business_id)
    try:
        yield
    finally:
        _business_id.reset(token)


@contextmanager
def unscoped() -> Iterator[None]:
    """Internal jobs that must see every business of an organization (migration
    reconciliation, organization deletion, platform reports). Never use it in a route
    that acts for a user; it is a deliberate, greppable opt-out."""
    token = _unscoped.set(True)
    try:
        yield
    finally:
        _unscoped.reset(token)


def set_business(business_id: int | None) -> None:
    """Set the business for the rest of the current request/task (FastAPI dependencies
    run in the request's own context, so this is visible to the route that follows)."""
    _business_id.set(business_id)
