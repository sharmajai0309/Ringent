"""Pool and query timing for the database engine, using SQLAlchemy's public hooks.

* ``InstrumentedPool`` overrides the public ``Pool.connect()`` to time how long a
  caller waited for a connection (queueing behind a full pool, or opening a new
  connection) and to count the pool-timeout error. SQLAlchemy offers no event for
  either: ``handle_error`` does not see a pool timeout and ``checkout`` fires only
  after the wait.
* Pool events count connections opened and invalidated, and time how long each
  checkout is held (a long hold means a session was kept open across slow work).
* Cursor events time statements, labelled only by verb.

Nothing here reads SQL text beyond its first word or any parameter, and every label
comes from a fixed set. Recording is an in-memory counter update.
"""

import asyncio
import time

from loguru import logger
from sqlalchemy import event
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.pool import AsyncAdaptedQueuePool

from api.services.observability.metrics import get_runtime, valid_duration

_VERBS = {"select", "insert", "update", "delete"}


class InstrumentedPool(AsyncAdaptedQueuePool):
    """The engine's normal async queue pool, timing and counting checkouts."""

    def connect(self):
        started = time.monotonic()
        try:
            connection = super().connect()
        except PoolTimeoutError:
            if runtime := get_runtime():
                runtime.db_pool_events.add(1, {"event": "checkout_timeout"})
            raise
        waited = time.monotonic() - started
        if (runtime := get_runtime()) and valid_duration(waited):
            runtime.db_pool_wait.record(waited)
        return connection


def attach(engine) -> None:
    """Register the pool and cursor listeners on an engine's sync side."""
    sync_engine = engine.sync_engine

    @event.listens_for(sync_engine, "connect")
    def _opened(_dbapi_connection, _record):
        if runtime := get_runtime():
            runtime.db_pool_events.add(1, {"event": "connect"})

    @event.listens_for(sync_engine, "invalidate")
    def _invalidated(_dbapi_connection, _record, _exception):
        if runtime := get_runtime():
            runtime.db_pool_events.add(1, {"event": "invalidate"})

    @event.listens_for(sync_engine, "checkout")
    def _checked_out(_dbapi_connection, record, _proxy):
        record.info["checked_out_at"] = time.monotonic()

    @event.listens_for(sync_engine, "checkin")
    def _checked_in(_dbapi_connection, record):
        started = record.info.pop("checked_out_at", None) if record else None
        if started is not None and (runtime := get_runtime()):
            held = time.monotonic() - started
            if valid_duration(held):
                runtime.db_connection_hold.record(held)

    @event.listens_for(sync_engine, "before_cursor_execute")
    def _statement_started(_conn, _cursor, _statement, _params, context, _many):
        context._ringent_started = time.monotonic()

    @event.listens_for(sync_engine, "after_cursor_execute")
    def _statement_finished(_conn, _cursor, statement, _params, context, _many):
        started = getattr(context, "_ringent_started", None)
        runtime = get_runtime()
        if started is None or runtime is None:
            return
        verb = statement.lstrip()[:7].split(" ", 1)[0].lower()
        runtime.db_query_duration.record(
            time.monotonic() - started,
            {"operation": verb if verb in _VERBS else "other"},
        )


async def warm(engine, connections: int) -> int:
    """Open ``connections`` pooled connections at once and hand them back.

    Bounded by the pool itself (it cannot open more than its size plus overflow),
    and a failure is logged, not raised: a database that is not up yet must not
    stop the API from starting.
    """
    if connections <= 0:
        return 0
    # return_exceptions: every attempt is allowed to finish, so none is left running
    # (and holding a connection) after the first one fails.
    results = await asyncio.gather(
        *(engine.connect() for _ in range(connections)), return_exceptions=True
    )
    opened = [r for r in results if not isinstance(r, BaseException)]
    failures = [r for r in results if isinstance(r, BaseException)]
    for connection in opened:
        await connection.close()
    if failures:
        logger.warning(
            "database pool warm-up opened {} of {} connections ({})",
            len(opened),
            connections,
            type(failures[0]).__name__,
        )
    return len(opened)


def describe(engine) -> str:
    """One safe line about the pool, for the startup log (no URL, no credentials)."""
    pool = engine.pool
    return (
        f"database pool: size={pool.size()} max_overflow={getattr(pool, '_max_overflow', '?')} "
        f"timeout={getattr(pool, '_timeout', '?')}s recycle={getattr(pool, '_recycle', '?')} "
        f"pre_ping={getattr(pool, '_pre_ping', '?')}"
    )


def log_pool(engine) -> None:
    logger.info(describe(engine))
