"""The database pool: configuration, the timing hooks, and what they never record.

Runs against the test PostgreSQL on separate engines (real connections), never the
rolled-back test session, because pool behaviour is about connections.
"""

import asyncio
import os
import subprocess
import sys
import time

import pytest
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import constants
from api.db import db_client, pool_instrumentation
from api.services.observability import active_calls, metrics


@pytest.fixture
def runtime(monkeypatch):
    metrics.stop()
    monkeypatch.setattr(active_calls, "_active_run_ids", set())
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", True)
    metrics.start()
    yield metrics.get_runtime()
    metrics.stop()


@pytest.fixture
async def small_pool(setup_test_database, runtime):
    """One connection, no overflow, a short wait: the easiest pool to exhaust."""
    engine = create_async_engine(
        setup_test_database,
        poolclass=pool_instrumentation.InstrumentedPool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.4,
        pool_pre_ping=True,
    )
    pool_instrumentation.attach(engine)
    yield engine, async_sessionmaker(engine)
    await engine.dispose()


def families(runtime):
    return {
        f.name: f for f in text_string_to_metric_families(runtime.render().decode())
    }


def total(runtime, name, **labels):
    return sum(
        s.value
        for f in families(runtime).values()
        for s in f.samples
        if s.name == name and all(s.labels.get(k) == v for k, v in labels.items())
    )


# --- configuration -----------------------------------------------------------------


def test_the_shared_client_uses_the_instrumented_pool_with_the_configured_limits():
    pool = db_client.engine.pool
    assert isinstance(pool, pool_instrumentation.InstrumentedPool)
    assert pool.size() == constants.DB_POOL_SIZE
    assert pool._max_overflow == constants.DB_MAX_OVERFLOW
    assert pool._timeout == constants.DB_POOL_TIMEOUT_SECONDS
    assert pool._pre_ping is True  # the stale-connection guard is kept


async def test_the_client_builds_its_pool_from_the_settings(monkeypatch):
    from api.db.base_client import BaseDBClient

    monkeypatch.setattr(constants, "DB_POOL_SIZE", 3)
    monkeypatch.setattr(constants, "DB_MAX_OVERFLOW", 2)
    monkeypatch.setattr(constants, "DB_POOL_TIMEOUT_SECONDS", 7.5)
    monkeypatch.setattr(constants, "DB_POOL_RECYCLE_SECONDS", 900)
    client = BaseDBClient()
    try:
        pool = client.engine.pool
        assert (pool.size(), pool._max_overflow, pool._timeout, pool._recycle) == (
            3,
            2,
            7.5,
            900,
        )
        assert pool._pre_ping is True
    finally:
        await client.engine.dispose()


def test_the_defaults_are_sqlalchemys_own_so_nothing_changes_until_measured():
    assert (
        constants.DB_POOL_SIZE,
        constants.DB_MAX_OVERFLOW,
        constants.DB_POOL_TIMEOUT_SECONDS,
        constants.DB_POOL_RECYCLE_SECONDS,
    ) == (5, 10, 30.0, -1)


def _constants_in_a_fresh_process(**env):
    base = {
        "PATH": os.environ.get("PATH", ""),
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db",
        "REDIS_URL": "redis://localhost:6379/0",
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
    }
    code = (
        "from api import constants as c;"
        "print(c.DB_POOL_SIZE, c.DB_MAX_OVERFLOW, c.DB_POOL_TIMEOUT_SECONDS,"
        " c.DB_POOL_RECYCLE_SECONDS)"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize(
    "env,message",
    [
        ({"DB_POOL_SIZE": "0"}, "DB_POOL_SIZE"),
        ({"DB_POOL_SIZE": "lots"}, "DB_POOL_SIZE"),
        ({"DB_POOL_SIZE": "100000"}, "DB_POOL_SIZE"),
        ({"DB_MAX_OVERFLOW": "-1"}, "DB_MAX_OVERFLOW"),
        ({"DB_POOL_TIMEOUT_SECONDS": "0"}, "DB_POOL_TIMEOUT_SECONDS"),
        ({"DB_POOL_TIMEOUT_SECONDS": "forever"}, "DB_POOL_TIMEOUT_SECONDS"),
        ({"DB_POOL_RECYCLE_SECONDS": "5"}, "DB_POOL_RECYCLE_SECONDS"),
        ({"DB_POOL_RECYCLE_SECONDS": "0"}, "DB_POOL_RECYCLE_SECONDS"),
    ],
)
def test_invalid_pool_settings_stop_the_process_and_name_the_setting(env, message):
    result = _constants_in_a_fresh_process(**env)
    assert result.returncode != 0
    assert message in result.stderr


def test_valid_pool_settings_are_read():
    result = _constants_in_a_fresh_process(
        DB_POOL_SIZE="8", DB_MAX_OVERFLOW="0", DB_POOL_RECYCLE_SECONDS="1800"
    )
    assert result.stdout.split() == ["8", "0", "30.0", "1800"]


def test_the_startup_line_describes_the_pool_and_never_the_url():
    line = pool_instrumentation.describe(db_client.engine)
    assert "size=5" in line and "max_overflow=10" in line
    assert "postgres" not in line and "@" not in line and "password" not in line.lower()


# --- waiting for a connection ------------------------------------------------------------


async def test_a_caller_queued_behind_a_full_pool_is_timed(small_pool, runtime):
    engine, Session = small_pool

    async def hold_briefly():
        async with Session() as session:
            await session.execute(text("select pg_sleep(0.3)"))

    holder = asyncio.create_task(hold_briefly())
    await asyncio.sleep(0.05)  # the holder has the only connection
    async with Session() as session:
        await session.execute(text("select 1"))
    await holder

    # two checkouts: the immediate one, and the one that waited about 0.25 s
    assert total(runtime, "ringent_db_pool_wait_seconds_count") == 2
    assert 0.15 < total(runtime, "ringent_db_pool_wait_seconds_sum") < 0.6
    assert total(runtime, "ringent_db_pool_wait_seconds_bucket", le="0.1") == 1


async def test_pool_exhaustion_is_an_error_to_the_caller_and_is_counted(
    small_pool, runtime
):
    engine, Session = small_pool

    async def hold():
        async with Session() as session:
            await session.execute(text("select pg_sleep(1.2)"))

    holder = asyncio.create_task(hold())
    await asyncio.sleep(0.05)
    started = time.monotonic()
    with pytest.raises(PoolTimeoutError):
        async with Session() as session:
            await session.execute(text("select 1"))
    assert 0.3 < time.monotonic() - started < 1.0  # the configured 0.4 s, not 30 s

    holder.cancel()
    await asyncio.gather(holder, return_exceptions=True)
    assert total(runtime, "ringent_db_pool_events_total", event="checkout_timeout") == 1


async def test_a_cancelled_waiter_leaves_no_connection_and_the_pool_recovers(
    small_pool, runtime
):
    engine, Session = small_pool

    async def hold():
        async with Session() as session:
            await session.execute(text("select pg_sleep(0.8)"))

    async def wait_for_it():
        async with Session() as session:
            await session.execute(text("select 1"))

    holder = asyncio.create_task(hold())
    await asyncio.sleep(0.05)
    waiter = asyncio.create_task(wait_for_it())
    await asyncio.sleep(0.1)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    await holder

    assert engine.pool.checkedout() == 0  # nothing leaked
    async with Session() as session:  # and the pool still serves
        assert (await session.execute(text("select 1"))).scalar_one() == 1
    assert engine.pool.checkedout() == 0


async def test_a_session_that_fails_mid_transaction_returns_its_connection(small_pool):
    engine, Session = small_pool
    with pytest.raises(RuntimeError):
        async with Session() as session:
            await session.execute(text("select 1"))
            raise RuntimeError("handler failed while the transaction was open")
    assert engine.pool.checkedout() == 0
    async with Session() as session:
        assert (await session.execute(text("select 2"))).scalar_one() == 2


# --- hold time, statements, connections -------------------------------------------------------


async def test_the_time_a_connection_is_held_is_recorded(small_pool, runtime):
    engine, Session = small_pool
    async with Session() as session:
        await session.execute(text("select pg_sleep(0.2)"))
    held = total(runtime, "ringent_db_connection_hold_seconds_sum")
    assert 0.15 < held < 0.8
    assert total(runtime, "ringent_db_connection_hold_seconds_count") == 1


async def test_statement_time_is_labelled_by_verb_only(small_pool, runtime):
    engine, Session = small_pool
    secret = "very-secret-value-4242"
    async with Session() as session:
        await session.execute(text("select :v"), {"v": secret})
        await session.execute(text("create temp table t_probe (a text)"))
        await session.execute(text("insert into t_probe values (:v)"), {"v": secret})
        await session.execute(text("update t_probe set a = :v"), {"v": secret})
        await session.execute(text("delete from t_probe"))
        await session.commit()

    operations = {
        s.labels["operation"]
        for f in families(runtime).values()
        for s in f.samples
        if s.name == "ringent_db_query_duration_seconds_count"
    }
    assert operations == {"select", "insert", "update", "delete", "other"}
    rendered = runtime.render().decode()
    assert secret not in rendered and "t_probe" not in rendered


async def test_new_connections_and_invalidations_are_counted(small_pool, runtime):
    engine, Session = small_pool
    async with Session() as session:
        await session.execute(text("select 1"))
        raw = await session.connection()
        await raw.invalidate()
    async with Session() as session:  # needs a fresh one now
        await session.execute(text("select 1"))
    assert total(runtime, "ringent_db_pool_events_total", event="connect") == 2
    assert total(runtime, "ringent_db_pool_events_total", event="invalidate") == 1


async def test_metrics_cost_nothing_when_they_are_off(setup_test_database, monkeypatch):
    metrics.stop()
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", False)
    engine = create_async_engine(
        setup_test_database,
        poolclass=pool_instrumentation.InstrumentedPool,
        pool_size=1,
        max_overflow=0,
    )
    pool_instrumentation.attach(engine)
    try:
        async with async_sessionmaker(engine)() as session:
            assert (await session.execute(text("select 1"))).scalar_one() == 1
    finally:
        await engine.dispose()


# --- sessions are never shared -----------------------------------------------------------------


async def test_every_use_of_the_client_gets_its_own_session(setup_test_database):
    seen = []

    async def one():
        async with db_client.async_session() as session:
            seen.append(session)
            await session.execute(text("select pg_sleep(0.05)"))

    await asyncio.gather(*(one() for _ in range(6)))
    assert len({id(s) for s in seen}) == 6  # six concurrent users, six sessions
    await db_client.engine.dispose()


# --- warming the pool -----------------------------------------------------------------------


async def test_warming_opens_the_asked_connections_and_returns_them_idle(
    setup_test_database, runtime
):
    engine = create_async_engine(
        setup_test_database,
        poolclass=pool_instrumentation.InstrumentedPool,
        pool_size=4,
        max_overflow=0,
    )
    pool_instrumentation.attach(engine)
    try:
        assert await pool_instrumentation.warm(engine, 3) == 3
        assert engine.pool.checkedout() == 0 and engine.pool.checkedin() == 3
        assert total(runtime, "ringent_db_pool_events_total", event="connect") == 3
        # a request now finds a ready connection instead of opening one
        before = total(runtime, "ringent_db_pool_events_total", event="connect")
        async with async_sessionmaker(engine)() as session:
            await session.execute(text("select 1"))
        assert total(runtime, "ringent_db_pool_events_total", event="connect") == before
    finally:
        await engine.dispose()


async def test_warming_nothing_does_nothing(setup_test_database):
    engine = create_async_engine(
        setup_test_database,
        poolclass=pool_instrumentation.InstrumentedPool,
        pool_size=2,
    )
    try:
        assert await pool_instrumentation.warm(engine, 0) == 0
        assert engine.pool.checkedin() == 0
    finally:
        await engine.dispose()


async def test_a_database_that_is_down_does_not_stop_the_warm_up_from_returning():
    engine = create_async_engine(
        "postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none",
        poolclass=pool_instrumentation.InstrumentedPool,
        pool_size=2,
        max_overflow=0,
        pool_timeout=2,
    )
    try:
        assert await pool_instrumentation.warm(engine, 2) == 0  # logged, not raised
        assert engine.pool.checkedout() == 0
    finally:
        await engine.dispose()


def test_warm_up_cannot_exceed_the_pool_size():
    result = _constants_in_a_fresh_process(
        DB_POOL_SIZE="3", DB_POOL_WARM_CONNECTIONS="4"
    )
    assert result.returncode != 0 and "DB_POOL_WARM_CONNECTIONS" in result.stderr
    ok = _constants_in_a_fresh_process(DB_POOL_SIZE="3", DB_POOL_WARM_CONNECTIONS="3")
    assert ok.returncode == 0
