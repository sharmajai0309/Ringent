"""One HTTP session per event loop for provider REST calls, with explicit deadlines.

Before this module every provider call opened its own ``aiohttp.ClientSession()``:
a new connection pool, a new TLS handshake, and aiohttp's default deadline of
300 s for the whole request. A provider that stops answering would hold a call
setup (or a campaign worker) for five minutes.

``shared_session(provider, policy)`` replaces ``aiohttp.ClientSession()`` at those
call sites and changes nothing else about how they read::

    async with shared_session("plivo", ACTION) as session:
        async with session.post(url, json=data, auth=auth) as response:
            ...

What it guarantees:

* One session (one connection pool) per event loop, created on first use and
  closed by :func:`close_shared_session` from the owner's shutdown hook. A
  session is never shared across loops or processes.
* Every request has a deadline from its policy (``connect`` covers waiting for a
  pooled connection and the TCP/TLS handshake, so a failure there means nothing
  was sent). A request may pass its own ``timeout=`` to override it.
* The cookie jar is discarded, so nothing one customer's PBX or provider sets
  can reach another customer's request. Credentials are always per request.
* Timeouts raise :class:`ProviderHttpTimeout`, which says whether the provider
  may have processed the request. Cancellation is never altered.
* Bounded-label metrics: ``ringent_provider_http_requests`` and
  ``ringent_provider_http_duration``.

Not for streaming responses or WebSockets: those own their connection and use
:data:`STREAMING_TIMEOUT` (or no HTTP timeout at all) on a session of their own.
"""

import asyncio
import functools
import re
import threading
import time
import weakref
from contextlib import asynccontextmanager
from dataclasses import dataclass

import aiohttp
from loguru import logger

from api import constants
from api.services.observability.metrics import get_runtime, valid_duration

_LABEL = re.compile(r"[a-z0-9_]{1,24}")


@dataclass(frozen=True)
class Policy:
    """A named deadline for one class of outbound request."""

    name: str
    timeout: aiohttp.ClientTimeout


def policy(name: str, total: float, connect: float | None = None) -> Policy:
    """Build a policy; a non-positive deadline is a programming error, not 'no limit'."""
    connect = (
        constants.PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS if connect is None else connect
    )
    connect = min(connect, total)
    if not (total > 0 and connect > 0):
        raise ValueError(f"policy {name!r}: timeouts must be positive")
    return Policy(
        name,
        aiohttp.ClientTimeout(total=total, connect=connect, sock_connect=connect),
    )


# Status lookups, number validation, auth lookups: small answers, nobody waits
# on them for long. The default for a shared session.
SHORT = policy("short", constants.PROVIDER_HTTP_TIMEOUT_SECONDS)
# Calls that change something at the provider (create a call, transfer, configure
# a number). Somewhat longer, and a timeout here means the outcome is unknown.
ACTION = policy("action", constants.PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS)
# Sessions owned by a streaming TTS service: keep aiohttp's own 300 s total (not
# measured, so not tightened) but fail fast when the host cannot be reached.
STREAMING_TIMEOUT = aiohttp.ClientTimeout(
    total=300,
    connect=constants.PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS,
    sock_connect=constants.PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS,
)


class ProviderHttpTimeout(aiohttp.ServerTimeoutError):
    """A provider request ran out of time.

    Still a ``TimeoutError`` and an ``aiohttp.ClientError``, so existing handlers
    keep working. ``request_may_have_been_processed`` is False only when the
    deadline hit before the request was sent (connect phase): then retrying is
    safe. Otherwise the provider may have acted, and the caller must check
    before repeating anything that is not idempotent (placing a call, a charge).
    """

    def __init__(self, provider: str, policy_name: str, phase: str):
        self.provider = provider
        self.policy_name = policy_name
        self.phase = phase
        self.request_may_have_been_processed = phase != "connect"
        outcome = (
            "it may have been processed by the provider"
            if self.request_may_have_been_processed
            else "it was not sent"
        )
        super().__init__(
            f"{provider} request timed out ({phase}, {policy_name} policy); {outcome}"
        )


# --- the session store ----------------------------------------------------------------

_REAL_SESSION_CLASS = aiohttp.ClientSession
_lock = threading.Lock()
_sessions: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, aiohttp.ClientSession]" = weakref.WeakKeyDictionary()
_created = 0


def _new_session() -> aiohttp.ClientSession:
    connector = aiohttp.TCPConnector(
        limit=constants.PROVIDER_HTTP_POOL_LIMIT,
        limit_per_host=constants.PROVIDER_HTTP_POOL_LIMIT_PER_HOST,
    )
    return aiohttp.ClientSession(
        connector=connector,
        timeout=SHORT.timeout,
        cookie_jar=aiohttp.DummyCookieJar(),
    )


def _session_for_running_loop() -> aiohttp.ClientSession:
    global _created
    loop = asyncio.get_running_loop()
    with _lock:  # creation is synchronous, so two callers cannot both build one
        session = _sessions.get(loop)
        if session is None or session.closed:
            session = _new_session()
            _sessions[loop] = session
            _created += 1
            if runtime := get_runtime():
                runtime.provider_http_sessions.add(1)
        return session


_guarded_sessions: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, aiohttp.ClientSession]" = weakref.WeakKeyDictionary()


def _guarded_session_for_running_loop() -> aiohttp.ClientSession:
    from api.utils.url_security import GuardedConnector

    loop = asyncio.get_running_loop()
    with _lock:
        session = _guarded_sessions.get(loop)
        if session is None or session.closed:
            session = aiohttp.ClientSession(
                connector=GuardedConnector(
                    limit=constants.PROVIDER_HTTP_POOL_LIMIT,
                    limit_per_host=constants.PROVIDER_HTTP_POOL_LIMIT_PER_HOST,
                ),
                timeout=SHORT.timeout,
                cookie_jar=aiohttp.DummyCookieJar(),
            )
            _guarded_sessions[loop] = session
        return session


async def close_shared_session() -> None:
    """Close this loop's session. Call from the owner's shutdown hook."""
    loop = asyncio.get_running_loop()
    with _lock:
        session = _sessions.pop(loop, None)
        guarded = _guarded_sessions.pop(loop, None)
    for open_session in (session, guarded):
        if open_session is not None and not open_session.closed:
            await open_session.close()


def sessions_created() -> int:
    return _created


def pool_observations() -> list[tuple[int, str]]:
    """(count, state) for the metrics gauge; best effort, never raises."""
    try:
        with _lock:
            sessions = list(_sessions.values())
        if not sessions:
            return []
        in_use = sum(
            len(getattr(s.connector, "_acquired", ())) for s in sessions if s.connector
        )
        limit = sum(s.connector.limit for s in sessions if s.connector)
        return [(in_use, "in_use"), (limit, "limit")]
    except Exception:  # noqa: BLE001 - a scrape must never fail on a pool detail
        return []


# --- request wrapper --------------------------------------------------------------------


def _classify(exc: BaseException) -> str:
    if isinstance(exc, aiohttp.ConnectionTimeoutError):
        return "connect_timeout"
    if isinstance(exc, aiohttp.SocketTimeoutError):
        return "read_timeout"
    if isinstance(exc, TimeoutError):
        return "total_timeout"
    if isinstance(exc, aiohttp.ClientConnectorError):
        return "connect_error"
    if isinstance(exc, aiohttp.ClientError):
        return "client_error"
    return "error"


def _status_outcome(status: int) -> str:
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "http_5xx"
    if status >= 400:
        return "http_4xx"
    return "ok"


_PHASE = {
    "connect_timeout": "connect",
    "read_timeout": "read",
    "total_timeout": "total",
}


def _label(value: str) -> str:
    return value if _LABEL.fullmatch(value) else "other"


class _Call:
    """One request: applies the deadline, records the outcome, converts timeouts."""

    def __init__(self, scoped: "_Scoped", method: str, args: tuple, kwargs: dict):
        self._scoped = scoped
        self._method = method
        self._args = args
        self._kwargs = kwargs
        self._cm = None
        self._response = None
        self._started = 0.0
        self._done = False

    async def __aenter__(self):
        scoped = self._scoped
        kwargs = dict(self._kwargs)
        if scoped.inject_timeout:
            kwargs.setdefault("timeout", scoped.policy.timeout)
        self._started = time.monotonic()
        try:
            self._cm = getattr(scoped.session, self._method)(*self._args, **kwargs)
            self._response = await self._cm.__aenter__()
        except asyncio.CancelledError:
            self._finish("cancelled")
            raise
        except Exception as exc:
            outcome = _classify(exc)
            self._finish(outcome)
            phase = _PHASE.get(outcome)
            if phase is not None:
                logger.warning(
                    "{} HTTP request timed out ({}, {} policy)",
                    scoped.provider,
                    phase,
                    scoped.policy.name,
                )
                raise ProviderHttpTimeout(
                    scoped.provider, scoped.policy.name, phase
                ) from exc
            raise
        return self._response

    async def __aexit__(self, exc_type, exc, tb):
        try:
            return await self._cm.__aexit__(exc_type, exc, tb)
        finally:
            if exc_type is not None and issubclass(exc_type, asyncio.CancelledError):
                self._finish("cancelled")
            elif exc is not None and isinstance(
                exc, (TimeoutError, aiohttp.ClientError)
            ):
                self._finish(_classify(exc))  # e.g. the body stalled mid-read
            else:
                self._finish(_status_outcome(getattr(self._response, "status", 200)))

    def __await__(self):
        return self.__aenter__().__await__()

    def _finish(self, outcome: str) -> None:
        if self._done:
            return
        self._done = True
        runtime = get_runtime()
        if runtime is None:
            return
        labels = {
            "provider": _label(self._scoped.provider),
            "policy": _label(self._scoped.policy.name),
        }
        runtime.provider_http_requests.add(1, {**labels, "outcome": outcome})
        seconds = time.monotonic() - self._started
        if valid_duration(seconds):
            runtime.provider_http_duration.record(seconds, labels)


class _Scoped:
    """The shared session as seen by one call site: its provider and its deadline."""

    def __init__(self, session, provider: str, policy: Policy, inject_timeout: bool):
        self.session = session
        self.provider = provider
        self.policy = policy
        # The shared session already defaults to SHORT, so only another policy
        # needs its deadline passed with the request.
        self.inject_timeout = inject_timeout

    def _call(self, method: str, *args, **kwargs) -> _Call:
        return _Call(self, method, args, kwargs)

    request = functools.partialmethod(_call, "request")
    get = functools.partialmethod(_call, "get")
    post = functools.partialmethod(_call, "post")
    put = functools.partialmethod(_call, "put")
    patch = functools.partialmethod(_call, "patch")
    delete = functools.partialmethod(_call, "delete")
    head = functools.partialmethod(_call, "head")

    def __getattr__(self, name):  # anything else behaves like the session itself
        return getattr(self.session, name)


@asynccontextmanager
async def guarded_session(provider: str, policy: Policy = SHORT):
    """``shared_session`` for an address from a customer's settings: every connection and
    redirect is checked (``GuardedConnector``)."""
    if aiohttp.ClientSession is not _REAL_SESSION_CLASS:
        async with aiohttp.ClientSession() as session:
            yield _Scoped(session, provider, policy, inject_timeout=False)
        return
    yield _Scoped(
        _guarded_session_for_running_loop(),
        provider,
        policy,
        inject_timeout=policy is not SHORT,
    )


@asynccontextmanager
async def shared_session(provider: str, policy: Policy = SHORT):
    """Drop-in for ``aiohttp.ClientSession()`` at a call site. Does not close on exit."""
    if aiohttp.ClientSession is not _REAL_SESSION_CLASS:
        # The session class has been replaced (a test double): give the call site
        # exactly what it asked for before, a session of its own, no extra arguments.
        async with aiohttp.ClientSession() as session:
            yield _Scoped(session, provider, policy, inject_timeout=False)
        return
    yield _Scoped(
        _session_for_running_loop(),
        provider,
        policy,
        inject_timeout=policy is not SHORT,
    )
