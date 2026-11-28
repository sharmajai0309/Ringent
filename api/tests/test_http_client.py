"""Provider HTTP: explicit deadlines, one session per loop, honest timeout outcomes.

Runs against a real aiohttp server on 127.0.0.1 (no provider, no credentials, no
network beyond loopback). The server counts what it receives, which is how the
tests show that a timeout never causes a second request.
"""

import asyncio
import os
import subprocess
import sys
import threading
import time

import aiohttp
import pytest
from aiohttp import web
from loguru import logger
from prometheus_client.parser import text_string_to_metric_families

from api import constants
from api.services import http_client
from api.services.http_client import (
    ACTION,
    SHORT,
    STREAMING_TIMEOUT,
    ProviderHttpTimeout,
    close_shared_session,
    policy,
    shared_session,
)
from api.services.observability import active_calls, metrics
from api.services.telephony.failure_reporting import classify_telephony_exception


class Fake:
    """A loopback provider that records every request it receives."""

    def __init__(self):
        self.requests: list[tuple[str, str]] = []
        self.peers: set[int] = set()
        self.delay = 0.0
        self.base = ""

    def note(self, request):
        self.requests.append((request.method, request.path))
        self.peers.add(request.transport.get_extra_info("peername")[1])

    @property
    def calls(self) -> int:
        return len(self.requests)


@pytest.fixture
async def fake():
    state = Fake()

    async def ok(request):
        state.note(request)
        return web.json_response({"ok": True})

    async def act(request):
        state.note(request)
        await asyncio.sleep(state.delay)
        return web.json_response({"request_uuid": "abc"})

    async def slow(request):
        state.note(request)
        await asyncio.sleep(2)
        return web.json_response({})

    async def slow_body(request):
        state.note(request)
        response = web.StreamResponse()
        await response.prepare(request)
        await response.write(b"x")
        await asyncio.sleep(2)
        await response.write(b"y")
        return response

    async def stream(request):
        state.note(request)
        response = web.StreamResponse()
        await response.prepare(request)
        for _ in range(6):
            await response.write(b"chunk")
            await asyncio.sleep(0.1)
        return response

    async def status(request):
        state.note(request)
        headers = {"Retry-After": "1"} if request.match_info["code"] == "429" else {}
        return web.Response(status=int(request.match_info["code"]), headers=headers)

    async def cookie(request):
        state.note(request)
        response = web.Response(text="set")
        response.set_cookie("sid", "tenant-a-secret")
        return response

    async def echo(request):
        state.note(request)
        return web.json_response({"cookie": request.headers.get("Cookie")})

    async def hang(request):
        state.note(request)
        await asyncio.Event().wait()

    app = web.Application()
    app.add_routes(
        [
            web.get("/ok", ok),
            web.post("/act", act),
            web.post("/Call/", act),
            web.get("/slow", slow),
            web.get("/slow-body", slow_body),
            web.get("/stream", stream),
            web.get("/status/{code}", status),
            web.get("/cookie", cookie),
            web.get("/echo", echo),
            web.get("/hang", hang),
        ]
    )
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    state.base = f"http://127.0.0.1:{port}"
    yield state
    await runner.cleanup()


@pytest.fixture
async def fresh_store(monkeypatch):
    """An empty session store, so a test sees only the sessions it makes."""
    monkeypatch.setattr(http_client, "_sessions", type(http_client._sessions)())
    monkeypatch.setattr(http_client, "_created", 0)
    yield http_client
    await close_shared_session()


@pytest.fixture
def runtime(monkeypatch):
    metrics.stop()
    monkeypatch.setattr(active_calls, "_active_run_ids", set())
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", True)
    metrics.start()
    yield metrics.get_runtime()
    metrics.stop()


def total(runtime, name, **labels):
    return sum(
        s.value
        for family in text_string_to_metric_families(runtime.render().decode())
        for s in family.samples
        if s.name == name and all(s.labels.get(k) == v for k, v in labels.items())
    )


def outcomes(runtime, outcome, **labels):
    return total(
        runtime, "ringent_provider_http_requests_total", outcome=outcome, **labels
    )


# --- policies and configuration ------------------------------------------------------


def test_policies_have_explicit_connect_and_total_deadlines():
    for pol in (SHORT, ACTION):
        assert pol.timeout.total and pol.timeout.connect and pol.timeout.sock_connect
        assert pol.timeout.connect <= pol.timeout.total
    assert SHORT.timeout.total == constants.PROVIDER_HTTP_TIMEOUT_SECONDS
    assert ACTION.timeout.total == constants.PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS
    assert ACTION.timeout.total >= SHORT.timeout.total
    # a streaming session keeps its 300 s total but fails fast to connect
    assert STREAMING_TIMEOUT.total == 300
    assert STREAMING_TIMEOUT.connect == constants.PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS


def test_the_defaults_are_the_documented_ones():
    assert (
        constants.PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS,
        constants.PROVIDER_HTTP_TIMEOUT_SECONDS,
        constants.PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS,
    ) == (3.0, 10.0, 20.0)


@pytest.mark.parametrize("bad", [0, -1, float("inf") * 0])
def test_a_policy_cannot_disable_its_own_deadline(bad):
    with pytest.raises(ValueError):
        policy("x", total=bad)


def _constants_in_a_fresh_process(**env):
    base = {
        "PATH": os.environ.get("PATH", ""),
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db",
        "REDIS_URL": "redis://localhost:6379/0",
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
    }
    code = (
        "from api import constants as c;"
        "print(c.PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS, c.PROVIDER_HTTP_TIMEOUT_SECONDS,"
        " c.PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS, c.PROVIDER_HTTP_POOL_LIMIT)"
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
        ({"PROVIDER_HTTP_TIMEOUT_SECONDS": "soon"}, "PROVIDER_HTTP_TIMEOUT_SECONDS"),
        ({"PROVIDER_HTTP_TIMEOUT_SECONDS": "0"}, "PROVIDER_HTTP_TIMEOUT_SECONDS"),
        ({"PROVIDER_HTTP_TIMEOUT_SECONDS": "-5"}, "PROVIDER_HTTP_TIMEOUT_SECONDS"),
        ({"PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS": "9999"}, "PROVIDER_HTTP_ACTION"),
        ({"PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS": "0"}, "CONNECT_TIMEOUT"),
        (
            {
                "PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS": "30",
                "PROVIDER_HTTP_TIMEOUT_SECONDS": "5",
            },
            "must not exceed",
        ),
        ({"PROVIDER_HTTP_POOL_LIMIT": "many"}, "PROVIDER_HTTP_POOL_LIMIT"),
    ],
)
def test_invalid_timeout_settings_stop_the_process_and_name_the_setting(env, message):
    result = _constants_in_a_fresh_process(**env)
    assert result.returncode != 0
    assert message in result.stderr


def test_valid_settings_are_read():
    result = _constants_in_a_fresh_process(
        PROVIDER_HTTP_TIMEOUT_SECONDS="7.5", PROVIDER_HTTP_POOL_LIMIT="40"
    )
    assert result.stdout.split() == ["3.0", "7.5", "20.0", "40"]


# --- a normal request -------------------------------------------------------------------


async def test_a_request_succeeds_and_is_counted(fake, fresh_store, runtime):
    async with shared_session("plivo", SHORT) as session:
        async with session.get(f"{fake.base}/ok") as response:
            assert response.status == 200
            assert await response.json() == {"ok": True}
    assert outcomes(runtime, "ok", provider="plivo", policy="short") == 1
    assert total(runtime, "ringent_provider_http_duration_seconds_count") == 1


async def test_the_shared_session_itself_carries_the_short_deadline_and_pool_limits(
    fresh_store,
):
    async with shared_session("plivo", SHORT) as session:
        real = session.session
        assert real.timeout.total == SHORT.timeout.total
        assert real.timeout.connect == SHORT.timeout.connect
        assert real.connector.limit == constants.PROVIDER_HTTP_POOL_LIMIT
        assert (
            real.connector.limit_per_host == constants.PROVIDER_HTTP_POOL_LIMIT_PER_HOST
        )
        assert real.trust_env is False  # same as the bare ClientSession it replaces


async def test_the_site_can_use_the_session_as_a_plain_client(fake, fresh_store):
    async with shared_session("plivo", SHORT) as session:
        assert not session.closed  # passthrough to the real session
        async with session.request("GET", f"{fake.base}/ok") as response:
            assert response.status == 200


async def test_a_request_may_set_its_own_deadline(fake, fresh_store):
    async with shared_session("plivo", SHORT) as session:
        started = time.monotonic()
        with pytest.raises(ProviderHttpTimeout):
            async with session.get(
                f"{fake.base}/slow", timeout=aiohttp.ClientTimeout(total=0.2)
            ):
                pass
        assert time.monotonic() - started < 1.5


# --- deadlines ------------------------------------------------------------------------------


async def test_a_slow_answer_times_out_on_the_policy_deadline_not_aiohttps(
    fake, fresh_store, runtime
):
    quick = policy("quick", total=0.3)
    started = time.monotonic()
    async with shared_session("plivo", quick) as session:
        with pytest.raises(ProviderHttpTimeout) as caught:
            async with session.get(f"{fake.base}/slow"):
                pass
    assert time.monotonic() - started < 1.5  # not the 2 s the server wanted
    error = caught.value
    assert isinstance(error, TimeoutError) and isinstance(error, aiohttp.ClientError)
    assert error.phase == "total" and error.request_may_have_been_processed
    assert fake.calls == 1  # the server did get it: the outcome really is unknown
    assert outcomes(runtime, "total_timeout", provider="plivo", policy="quick") == 1


async def test_a_stalled_body_is_a_read_timeout_and_still_releases_the_connection(
    fake, fresh_store, runtime
):
    async with shared_session("plivo", SHORT) as session:
        with pytest.raises(aiohttp.SocketTimeoutError):
            async with session.get(
                f"{fake.base}/slow-body",
                timeout=aiohttp.ClientTimeout(total=5, sock_read=0.2),
            ) as response:
                await response.read()
        connector = session.session.connector
        assert len(connector._acquired) == 0  # nothing leaked
    assert outcomes(runtime, "read_timeout") == 1


async def test_waiting_for_a_pooled_connection_is_a_connect_timeout_nothing_sent(
    fake, fresh_store, runtime, monkeypatch
):
    monkeypatch.setattr(constants, "PROVIDER_HTTP_POOL_LIMIT", 1)
    monkeypatch.setattr(constants, "PROVIDER_HTTP_POOL_LIMIT_PER_HOST", 1)
    busy = policy("busy", total=5, connect=0.3)

    async def occupy():
        async with shared_session("plivo", busy) as session:
            with pytest.raises(asyncio.CancelledError):
                async with session.get(f"{fake.base}/hang"):
                    pass

    holder = asyncio.create_task(occupy())
    while fake.calls < 1:
        await asyncio.sleep(0.01)
    async with shared_session("plivo", busy) as session:
        started = time.monotonic()
        with pytest.raises(ProviderHttpTimeout) as caught:
            async with session.get(f"{fake.base}/ok"):
                pass
    assert time.monotonic() - started < 1.5
    assert caught.value.phase == "connect"
    assert caught.value.request_may_have_been_processed is False
    assert ("GET", "/ok") not in fake.requests  # it really was never sent
    assert outcomes(runtime, "connect_timeout") == 1
    holder.cancel()
    await asyncio.gather(holder, return_exceptions=True)


async def test_a_refused_connection_is_a_connect_error_not_a_timeout(
    fresh_store, runtime
):
    async with shared_session("plivo", SHORT) as session:
        with pytest.raises(aiohttp.ClientConnectorError) as caught:
            async with session.get("http://127.0.0.1:9/never"):
                pass
    assert not isinstance(caught.value, ProviderHttpTimeout)
    assert outcomes(runtime, "connect_error") == 1


# --- statuses and retries -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "code,outcome",
    [(429, "rate_limited"), (500, "http_5xx"), (503, "http_5xx"), (404, "http_4xx")],
)
async def test_error_statuses_come_back_to_the_caller_once_and_are_never_retried(
    fake, fresh_store, runtime, code, outcome
):
    async with shared_session("plivo", ACTION) as session:
        async with session.get(f"{fake.base}/status/{code}") as response:
            assert response.status == code
    assert fake.requests.count(("GET", f"/status/{code}")) == 1
    assert outcomes(runtime, outcome) >= 1


async def test_a_timed_out_action_is_sent_exactly_once(fake, fresh_store):
    fake.delay = 2
    quick = policy("quick_action", total=0.3)
    async with shared_session("plivo", quick) as session:
        with pytest.raises(ProviderHttpTimeout):
            async with session.post(f"{fake.base}/act", json={"to": "x"}):
                pass
    await asyncio.sleep(0.5)  # a hidden retry would have arrived by now
    assert fake.requests.count(("POST", "/act")) == 1


# --- one session, reused ------------------------------------------------------------------------------


async def test_many_requests_share_one_session_and_one_connection(fake, fresh_store):
    for _ in range(8):
        async with shared_session("plivo", SHORT) as session:
            async with session.get(f"{fake.base}/ok") as response:
                await response.read()
    assert http_client.sessions_created() == 1
    assert len(fake.peers) == 1  # the same TCP connection served all eight


async def test_the_old_way_opened_a_connection_per_request(fake):
    for _ in range(8):
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{fake.base}/ok") as response:
                await response.read()
    assert len(fake.peers) == 8


async def test_concurrent_first_use_builds_exactly_one_session(
    fake, fresh_store, runtime
):
    async def one():
        async with shared_session("plivo", SHORT) as session:
            async with session.get(f"{fake.base}/ok") as response:
                return response.status

    results = await asyncio.gather(*(one() for _ in range(50)))
    assert results == [200] * 50
    assert http_client.sessions_created() == 1
    assert total(runtime, "ringent_provider_http_sessions_total") == 1


async def test_leaving_the_block_does_not_close_the_shared_session(fake, fresh_store):
    async with shared_session("plivo", SHORT) as first:
        session = first.session
    assert not session.closed
    async with shared_session("plivo", SHORT) as second:
        assert second.session is session


async def test_shutdown_closes_the_session_and_a_later_call_makes_a_new_one(
    fake, fresh_store
):
    async with shared_session("plivo", SHORT) as session:
        old = session.session
    await close_shared_session()
    assert old.closed
    await close_shared_session()  # a second shutdown is harmless
    async with shared_session("plivo", SHORT) as session:
        assert session.session is not old and not session.session.closed
    assert http_client.sessions_created() == 2


def test_each_event_loop_owns_its_own_session(fake_in_thread):
    first, second = fake_in_thread(), fake_in_thread()
    assert first["session"] is not second["session"]
    assert first["closed_after"] and second["closed_after"]
    assert first["status"] == second["status"] == 200


@pytest.fixture
def fake_in_thread():
    """Run a request on a brand-new event loop in its own thread, then shut it down."""

    def run():
        out = {}

        async def inner():
            app = web.Application()

            async def ok(_request):
                return web.json_response({})

            app.add_routes([web.get("/ok", ok)])
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            url = f"http://127.0.0.1:{runner.addresses[0][1]}/ok"
            async with shared_session("plivo", SHORT) as session:
                async with session.get(url) as response:
                    out["status"] = response.status
                out["session"] = (
                    session.session
                )  # keep it alive: ids of freed objects get reused
                real = session.session
            await close_shared_session()
            out["closed_after"] = real.closed
            await runner.cleanup()

        thread = threading.Thread(target=lambda: asyncio.run(inner()))
        thread.start()
        thread.join(timeout=20)
        return out

    return run


# --- cancellation and cleanup -----------------------------------------------------------------------------


async def test_cancelling_a_request_propagates_and_releases_the_connection(
    fake, fresh_store, runtime
):
    async def call(holder):
        async with shared_session("plivo", SHORT) as session:
            holder.append(session.session)
            async with session.get(f"{fake.base}/hang"):
                pass

    holder: list = []
    task = asyncio.create_task(call(holder))
    while fake.calls < 1:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)
    assert len(holder[0].connector._acquired) == 0  # no leaked connection
    assert outcomes(runtime, "cancelled") == 1
    async with shared_session("plivo", SHORT) as session:  # and the session works
        async with session.get(f"{fake.base}/ok") as response:
            assert response.status == 200


async def test_a_timeout_leaves_no_connection_behind(fake, fresh_store):
    quick = policy("quick", total=0.2)
    async with shared_session("plivo", quick) as session:
        for _ in range(5):
            with pytest.raises(ProviderHttpTimeout):
                async with session.get(f"{fake.base}/slow"):
                    pass
        connector = session.session.connector
        assert len(connector._acquired) == 0  # none in use
        assert sum(len(c) for c in connector._conns.values()) == 0  # none parked either


# --- tenants do not share cookies ------------------------------------------------------------------------------


async def test_a_cookie_set_for_one_request_never_reaches_another(fake, fresh_store):
    async with shared_session("vicidial", SHORT) as session:
        async with session.get(f"{fake.base}/cookie") as response:
            assert response.status == 200
    async with shared_session("vicidial", SHORT) as session:
        async with session.get(f"{fake.base}/echo") as response:
            assert (await response.json())["cookie"] is None


# --- streaming keeps its own lifecycle ------------------------------------------------------------------------------


async def test_a_streaming_session_is_not_cut_by_the_short_request_deadline(fake):
    async def read_all(timeout):
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{fake.base}/stream") as response:
                return len(await response.read())

    assert await read_all(STREAMING_TIMEOUT) == 6 * 5
    with pytest.raises(TimeoutError):  # what a 0.3 s REST policy would have done
        await read_all(policy("rest_like", total=0.3).timeout)


# --- what callers and logs see ------------------------------------------------------------------------------


async def test_timeout_messages_and_logs_carry_no_url_or_credentials(fake, fresh_store):
    lines: list[str] = []
    # Only what the client module logs; the loopback server logs its own access line.
    sink = logger.add(
        lambda message: (
            lines.append(str(message))
            if message.record["name"].startswith("api.services.http_client")
            else None
        ),
        level="DEBUG",
    )
    quick = policy("quick", total=0.2)
    try:
        async with shared_session("plivo", quick) as session:
            with pytest.raises(ProviderHttpTimeout) as caught:
                async with session.get(
                    f"{fake.base}/slow?token=SECRET-TOKEN",
                    auth=aiohttp.BasicAuth("MAAUTHID123", "auth-token-value"),
                    headers={"X-Api-Key": "abc123"},
                ):
                    pass
    finally:
        logger.remove(sink)
    text = str(caught.value) + "".join(lines)
    for secret in (
        "SECRET-TOKEN",
        "MAAUTHID123",
        "auth-token-value",
        "abc123",
        "127.0.0.1",
        "/slow",
    ):
        assert secret not in text, secret
    assert "plivo" in text


async def test_metric_labels_are_bounded(fake, fresh_store, runtime):
    quick = policy("quick", total=0.2)
    async with shared_session("plivo", SHORT) as session:
        async with session.get(f"{fake.base}/ok?run=987654&phone=%2B919876543210"):
            pass
    async with shared_session("Weird Provider!!", quick) as session:
        with pytest.raises(ProviderHttpTimeout):
            async with session.get(f"{fake.base}/slow"):
                pass
    seen = set()
    for family in text_string_to_metric_families(runtime.render().decode()):
        if not family.name.startswith("ringent_provider_http"):
            continue
        for sample in family.samples:
            seen |= set(sample.labels)
            text = " ".join(sample.labels.values())
            assert "987654" not in text and "9876543210" not in text
            assert "Weird" not in text
    assert seen <= {"provider", "policy", "outcome", "le", "state"}
    assert total(runtime, "ringent_provider_http_requests_total", provider="other") == 1


def test_the_pool_gauge_reports_in_use_and_limit(fresh_store, runtime):
    states = {
        s.labels["state"]
        for family in text_string_to_metric_families(runtime.render().decode())
        for s in family.samples
        if s.name == "ringent_provider_http_pool_connections"
    }
    assert states <= {"in_use", "limit"}  # empty before any session exists


# --- the callers ------------------------------------------------------------------------------


def test_an_unknown_outcome_timeout_is_never_marked_retryable():
    after_send = ProviderHttpTimeout("plivo", "action", "total")
    failure = classify_telephony_exception(after_send, provider="plivo")
    assert failure.retryable is False
    assert failure.code == "plivo-timeout-unknown-outcome"
    assert "check the call list" in failure.external_message
    assert "plivo" in failure.internal_message


def test_a_timeout_before_anything_was_sent_stays_an_ordinary_retryable_failure():
    before_send = ProviderHttpTimeout("plivo", "action", "connect")
    failure = classify_telephony_exception(before_send, provider="plivo")
    assert failure.retryable is not False


async def test_plivo_places_a_call_once_even_when_the_provider_is_slow(
    fake, fresh_store, monkeypatch
):
    from api.services.telephony.providers.plivo import provider as plivo_module

    provider = plivo_module.PlivoProvider(
        {"auth_id": "MAAUTH", "auth_token": "tok", "from_numbers": ["+14155550100"]}
    )
    provider.base_url = fake.base
    monkeypatch.setattr(plivo_module, "ACTION", policy("action", total=0.3))
    fake.delay = 2

    with pytest.raises(ProviderHttpTimeout) as caught:
        await provider.initiate_call("+14155550199", "https://example.test/answer")
    assert caught.value.request_may_have_been_processed
    await asyncio.sleep(0.5)  # a hidden retry would have arrived by now
    assert fake.requests.count(("POST", "/Call/")) == 1


# --- nobody went back to a private session per call ---------------------------------------------


ALLOWED_PRIVATE_SESSIONS = {
    "api/services/http_client.py",  # the shared one
    "api/services/pipecat/service_factory.py",  # two streaming TTS sessions, closed by the service
    "api/services/telephony/providers/ari/external_pbx/vicidial.py",  # has its own explicit deadline
}


def test_provider_calls_no_longer_open_a_session_of_their_own():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    offenders = []
    for path in (root / "api").rglob("*.py"):
        rel = str(path.relative_to(root))
        if "/tests/" in rel or rel in ALLOWED_PRIVATE_SESSIONS:
            continue
        if "aiohttp.ClientSession(" in path.read_text():
            offenders.append(rel)
    assert offenders == []


def test_no_provider_request_relies_on_aiohttps_default_deadline():
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[2]
    text = (root / "api/services/pipecat/service_factory.py").read_text()
    for match in re.finditer(r"aiohttp\.ClientSession\(([^)]*)\)", text):
        assert "STREAMING_TIMEOUT" in match.group(1)
    vicidial = (
        root / "api/services/telephony/providers/ari/external_pbx/vicidial.py"
    ).read_text()
    assert "ClientTimeout(" in vicidial
