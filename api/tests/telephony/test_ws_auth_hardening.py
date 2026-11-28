"""The media WebSocket token: expiring, bound to one run, single use, fail-closed.

Covers the token format and its rejections, the startup check that keeps a
reachable deployment from running unauthenticated, the handler's order of work
(authenticate, then look anything up, then claim the run, then start the
pipeline), concurrent connections for one run, and what reaches the logs.
"""

import asyncio
import logging
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from loguru import logger as loguru_logger

from api import constants
from api.routes import telephony as telephony_routes
from api.services.telephony import ws_auth
from api.services.telephony.providers.plivo.provider import PlivoProvider

NOW = 1_800_000_000.0
STRONG = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"  # shaped like `openssl rand -hex 32`
TTL = 300


@pytest.fixture(autouse=True)
def clock_and_secret(monkeypatch):
    monkeypatch.setattr(ws_auth.time, "time", lambda: NOW)
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", STRONG)
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_ENFORCE", True)
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_TTL_SECONDS", TTL)


def _mint(wf=7, org=3, run=42, now=NOW):
    return ws_auth.mint_ws_token(wf, org, run, now=now)


# --- the token itself --------------------------------------------------------


def test_a_token_is_an_expiry_and_a_mac():
    expires_at, dot, mac = _mint().partition(".")
    assert dot == "." and int(expires_at) == int(NOW) + TTL
    assert len(mac) == 64 and set(mac) <= set("0123456789abcdef")


def test_a_token_opens_only_the_run_it_was_minted_for():
    token = _mint()
    assert ws_auth.verify_ws_token(7, 3, 42, token)
    for wrong in ((8, 3, 42), (7, 4, 42), (7, 3, 43), (42, 3, 7)):
        assert not ws_auth.verify_ws_token(*wrong, token)


def test_a_token_expires():
    token = _mint()
    assert ws_auth.verify_ws_token(7, 3, 42, token, now=NOW + TTL - 1)
    assert ws_auth.verify_ws_token(7, 3, 42, token, now=NOW + TTL)
    assert not ws_auth.verify_ws_token(7, 3, 42, token, now=NOW + TTL + 1)
    assert not ws_auth.verify_ws_token(7, 3, 42, token, now=NOW + 86_400)


def test_a_token_cannot_be_given_a_longer_life():
    expires_at, _, mac = _mint().partition(".")
    assert not ws_auth.verify_ws_token(7, 3, 42, f"{int(expires_at) + 600}.{mac}")
    assert not ws_auth.verify_ws_token(7, 3, 42, f"{int(expires_at) - 1}.{mac}")


def test_a_token_from_the_future_beyond_any_configured_life_is_not_ours():
    # Minted with an hour-plus lifetime: no configurable TTL produces that.
    far = ws_auth.mint_ws_token(7, 3, 42, now=NOW + 7200)
    assert not ws_auth.verify_ws_token(7, 3, 42, far)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "",
        ".",
        "abc",
        "1800000300",
        "1800000300.",
        ".{mac}",
        "x.{mac}",
        "1800000300.{mac}.{mac}",
        "1800000300.{short}",
        "1800000300.{upper}",
        "-1.{mac}",
        " 1800000300.{mac}",
        "1800000300.{mac} ",
        "café.☕☕",
        "9" * 200,
        "1800000300.{mac}" + "0" * 100,
    ],
)
def test_malformed_tokens_are_invalid_not_errors(bad):
    expires_at, _, mac = _mint().partition(".")
    if isinstance(bad, str):
        bad = bad.format(mac=mac, short=mac[:-1], upper=mac.upper())
    assert ws_auth.verify_ws_token(7, 3, 42, bad) is False


def test_an_old_style_plain_hmac_token_is_refused():
    """The earlier token had no expiry and would have stayed valid forever."""
    import hashlib
    import hmac

    legacy = hmac.new(STRONG.encode(), b"7:3:42", hashlib.sha256).hexdigest()
    assert not ws_auth.verify_ws_token(7, 3, 42, legacy)


def test_another_secret_or_a_rotated_one_invalidates_tokens(monkeypatch):
    token = _mint()
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", "e1c7" * 16)
    assert not ws_auth.verify_ws_token(7, 3, 42, token)


def test_the_events_token_and_the_media_token_are_not_interchangeable():
    events = ws_auth.mint_events_token(42)
    assert not ws_auth.verify_ws_token(7, 3, 42, events)
    assert not ws_auth.verify_events_token(42, _mint())


def test_the_ari_ids_as_strings_make_the_same_token():
    assert ws_auth.mint_ws_token("7", 3, "42", now=NOW) == _mint()
    assert ws_auth.verify_ws_token("7", "3", "42", _mint())


def test_no_secret_means_nothing_is_minted_or_accepted(monkeypatch):
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", None)
    assert ws_auth.mint_ws_token(7, 3, 42) is None
    assert ws_auth.verify_ws_token(7, 3, 42, "1800000300." + "a" * 64) is False


# --- startup: fail closed ------------------------------------------------------


@pytest.mark.parametrize(
    "mode,env",
    [("oss", "local"), ("oss", "test"), ("OSS", "Local")],
)
def test_a_local_oss_run_may_leave_the_secret_unset(mode, env):
    ws_auth.require_telephony_ws_auth(mode, env, None, False)


@pytest.mark.parametrize(
    "mode,env",
    [
        ("oss", "production"),
        ("saas", "local"),
        ("saas", "production"),
        ("oss", "Production"),
    ],
)
def test_a_reachable_deployment_without_a_secret_does_not_start(mode, env):
    with pytest.raises(RuntimeError) as e:
        ws_auth.require_telephony_ws_auth(mode, env, None, True)
    assert "TELEPHONY_WS_TOKEN_SECRET" in str(e.value)


@pytest.mark.parametrize(
    "weak",
    [
        "short",
        "a" * 40,
        "changeme" * 5,
        "change-me-to-a-long-random-secret",
        "your-secret-here-please-change-it-x",
        "ab" * 20,
        "Example" + "0123456789" * 3,
    ],
)
def test_a_weak_or_placeholder_secret_does_not_start_and_is_never_printed(weak):
    with pytest.raises(RuntimeError) as e:
        ws_auth.require_telephony_ws_auth("saas", "production", weak, True)
    assert weak not in str(e.value)
    assert "TELEPHONY_WS_TOKEN_SECRET" in str(e.value)


def test_a_reachable_deployment_must_enforce():
    with pytest.raises(RuntimeError) as e:
        ws_auth.require_telephony_ws_auth("saas", "production", STRONG, False)
    assert "TELEPHONY_WS_TOKEN_ENFORCE" in str(e.value) and STRONG not in str(e.value)


def test_a_properly_configured_reachable_deployment_starts():
    ws_auth.require_telephony_ws_auth("saas", "production", STRONG, True)
    ws_auth.require_telephony_ws_auth("oss", "production", STRONG, True)


def test_the_check_is_wired_into_the_app_and_the_ari_manager():
    import inspect

    from api import app as app_module
    from api.services.telephony import ari_manager

    assert "require_telephony_ws_auth" in inspect.getsource(app_module)
    assert "require_telephony_ws_auth" in inspect.getsource(ari_manager.main)


def _constants_in_a_fresh_process(**env):
    base = {
        "PATH": os.environ.get("PATH", ""),
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db",
        "REDIS_URL": "redis://localhost:6379/0",
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
    }
    code = (
        "from api import constants as c;"
        "print(c.TELEPHONY_WS_TOKEN_ENFORCE, c.TELEPHONY_WS_TOKEN_TTL_SECONDS)"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize(
    "env,expected",
    [
        ({}, "True 300"),
        ({"TELEPHONY_WS_TOKEN_ENFORCE": ""}, "True 300"),
        ({"TELEPHONY_WS_TOKEN_ENFORCE": "false"}, "False 300"),
        ({"TELEPHONY_WS_TOKEN_ENFORCE": "TRUE"}, "True 300"),
        ({"TELEPHONY_WS_TOKEN_TTL_SECONDS": "5"}, "True 30"),
        ({"TELEPHONY_WS_TOKEN_TTL_SECONDS": "99999"}, "True 3600"),
        ({"TELEPHONY_WS_TOKEN_TTL_SECONDS": "120"}, "True 120"),
    ],
)
def test_enforcement_is_on_by_default_and_the_lifetime_is_bounded(env, expected):
    done = _constants_in_a_fresh_process(**env)
    assert done.returncode == 0, done.stderr[-400:]
    assert done.stdout.strip().splitlines()[-1] == expected


def test_a_garbage_lifetime_stops_the_process_instead_of_being_ignored():
    done = _constants_in_a_fresh_process(TELEPHONY_WS_TOKEN_TTL_SECONDS="soon")
    assert done.returncode != 0 and "TELEPHONY_WS_TOKEN_TTL_SECONDS" not in done.stdout


# --- the handler: authenticate first, change nothing until then ---------------


class _Socket:
    def __init__(self, query_params=None):
        self.query_params = query_params or {}
        self.closed_with = None
        self.received = 0

    async def close(self, code=1000, reason=""):
        self.closed_with = (code, reason)

    async def receive(self):  # a hot-path read; auth failures must never reach it
        self.received += 1
        return {}


@pytest.fixture
def world(monkeypatch):
    """A fake database whose run can be claimed once, and a provider that records starts."""
    db = telephony_routes.db_client
    run = SimpleNamespace(
        id=42,
        workflow_id=7,
        state="initialized",
        mode="plivo",
        initial_context={"provider": "plivo"},
        gathered_context={},
    )
    workflow = SimpleNamespace(id=7, organization_id=3)
    claimed = {"by": []}
    lock = asyncio.Lock()

    async def claim(run_id):
        async with lock:
            await asyncio.sleep(0)  # let a racing connection in between
            if claimed["by"]:
                return False
            claimed["by"].append(run_id)
            return True

    async def carrier_call(websocket, *ids):
        # The real handler runs until the call ends and then closes the socket; a fake
        # that returned silently would leave a test client waiting for ever.
        await websocket.close(code=1000)

    provider = SimpleNamespace(
        PROVIDER_NAME="plivo", handle_websocket=AsyncMock(side_effect=carrier_call)
    )
    mocks = SimpleNamespace(
        get_run=AsyncMock(return_value=run),
        get_workflow=AsyncMock(return_value=workflow),
        claim=AsyncMock(side_effect=claim),
        provider_for_run=AsyncMock(return_value=provider),
        provider=provider,
        claimed=claimed,
    )
    monkeypatch.setattr(db, "get_workflow_run", mocks.get_run)
    monkeypatch.setattr(db, "get_workflow", mocks.get_workflow)
    monkeypatch.setattr(db, "claim_initialized_workflow_run", mocks.claim)
    monkeypatch.setattr(
        telephony_routes, "get_telephony_provider_for_run", mocks.provider_for_run
    )
    return mocks


def _untouched(world):
    world.get_run.assert_not_awaited()
    world.get_workflow.assert_not_awaited()
    world.claim.assert_not_awaited()
    world.provider_for_run.assert_not_awaited()
    world.provider.handle_websocket.assert_not_awaited()


def _served(ws):
    """The fake carrier ran the call and then closed normally (1000)."""
    return ws.closed_with == (1000, "")


async def _connect(token=None, query=None, ids=(7, 3, 42)):
    ws = _Socket(query)
    await telephony_routes._handle_telephony_websocket(ws, *ids, token=token)
    return ws


async def test_a_valid_token_reaches_the_pipeline_once(world):
    ws = await _connect(token=_mint())

    assert _served(ws)
    world.claim.assert_awaited_once_with(42)
    world.provider.handle_websocket.assert_awaited_once()


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "garbage",
        "expired",
        "other_run",
        "other_org",
        "other_workflow",
        "wrong_secret",
        "legacy",
    ],
)
async def test_a_bad_token_is_refused_before_anything_is_read_or_changed(
    world, monkeypatch, case
):
    tokens = {
        "missing": None,
        "garbage": "not-a-token",
        "expired": ws_auth.mint_ws_token(7, 3, 42, now=NOW - TTL - 10),
        "other_run": _mint(run=43),
        "other_org": _mint(org=4),
        "other_workflow": _mint(wf=8),
        "wrong_secret": None,
        "legacy": "a" * 64,
    }
    if case == "wrong_secret":
        monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", "9d2b" * 16)
        token = _mint()
        monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", STRONG)
    else:
        token = tokens[case]

    ws = await _connect(token=token)

    assert ws.closed_with == (4401, "Unauthorized")
    _untouched(world)  # no run lookup, no claim, no provider, no audio read
    assert ws.received == 0


async def test_a_token_for_another_organizations_run_does_not_open_this_one(world):
    """Organization isolation: the URL names org 3, the token was minted for org 9."""
    ws = await _connect(token=_mint(org=9), ids=(7, 3, 42))
    assert ws.closed_with == (4401, "Unauthorized")
    _untouched(world)


async def test_the_query_form_for_ari_is_checked_the_same_way(world):
    refused = await _connect(query={"token": _mint(run=1)})
    assert refused.closed_with == (4401, "Unauthorized")
    _untouched(world)

    accepted = await _connect(query={"token": _mint()})
    assert _served(accepted)
    world.provider.handle_websocket.assert_awaited_once()


async def test_a_token_works_once_the_second_use_finds_the_run_taken(world):
    token = _mint()
    first = await _connect(token=token)
    second = await _connect(token=token)

    assert _served(first)
    assert second.closed_with == (4409, "Workflow run not available for connection")
    world.provider.handle_websocket.assert_awaited_once()


async def test_concurrent_connections_for_one_run_produce_one_pipeline(world):
    token = _mint()
    sockets = await asyncio.gather(*(_connect(token=token) for _ in range(8)))

    winners = [s for s in sockets if _served(s)]
    losers = [s for s in sockets if not _served(s)]
    assert len(winners) == 1 and len(losers) == 7
    assert {s.closed_with[0] for s in losers} == {4409}
    world.provider.handle_websocket.assert_awaited_once()
    assert world.claimed["by"] == [42]


async def test_an_unverifiable_connection_is_only_logged_when_enforcement_is_off(
    world, monkeypatch
):
    """Development only: the startup check refuses this in a reachable deployment."""
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_ENFORCE", False)
    ws = await _connect(token=None)
    assert _served(ws)
    world.provider.handle_websocket.assert_awaited_once()


async def test_the_real_database_claim_has_one_winner(db_session):
    """The atomic UPDATE behind the one-shot rule, with the real database."""
    user, _ = await db_session.get_or_create_user_by_provider_id("wsh_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        "wsh_org", user.id
    )
    workflow = await db_session.create_workflow(
        "w", {"nodes": [], "edges": []}, user.id, org.id
    )
    run = await db_session.create_workflow_run("r", workflow.id, "plivo", user.id)

    results = await asyncio.gather(
        *(db_session.claim_initialized_workflow_run(run.id) for _ in range(6))
    )

    assert sorted(results) == [False] * 5 + [True]
    assert not await db_session.claim_initialized_workflow_run(run.id)


# --- what is written to the logs ------------------------------------------------


async def test_a_refused_connection_never_logs_the_token(world):
    captured = []
    sink = loguru_logger.add(lambda m: captured.append(str(m)), level="DEBUG")
    try:
        bad = _mint(run=43)
        await _connect(token=bad)
        await _connect(query={"token": bad})
    finally:
        loguru_logger.remove(sink)

    text = "\n".join(captured)
    assert text, "the refusal should be logged"
    assert bad not in text and bad.split(".")[1] not in text


def test_uvicorns_access_line_is_masked_by_the_log_intercept(capsys):
    from api import logging_config

    token = _mint()
    line = f'127.0.0.1:5 - "WebSocket /api/v1/telephony/ws/7/3/42/{token}" [accepted]'
    masked = logging_config._redact_query_secrets(line)
    assert token not in masked and "/api/v1/telephony/ws/7/3/42/[REDACTED]" in masked

    ari = f"GET /api/v1/telephony/ws/ari?workflow_id=7&token={token} HTTP/1.1"
    assert token not in logging_config._redact_query_secrets(ari)

    handler = logging_config.InterceptHandler()
    seen = []
    sink = loguru_logger.add(lambda m: seen.append(str(m)), level="DEBUG")
    try:
        record = logging.LogRecord(
            "uvicorn.access", logging.INFO, "", 0, line, None, None
        )
        handler.emit(record)
    finally:
        loguru_logger.remove(sink)
    assert seen and token not in "".join(seen)


# --- legitimate stream setup ------------------------------------------------------


def _plivo():
    return PlivoProvider(
        {
            "auth_id": "MAXXXXXXXXXXXXXXXXXX",
            "auth_token": "t",
            "application_id": "app",
            "from_numbers": [],
        }
    )


async def test_plivo_stream_setup_hands_the_carrier_a_url_that_authenticates():
    url = ws_auth.build_media_ws_url("wss://api.example.test", 7, 3, 42)
    response = await _plivo().start_inbound_stream(
        websocket_url=url,
        workflow_run_id=42,
        normalized_data=SimpleNamespace(),
        backend_endpoint="https://api.example.test",
    )
    body = response.body.decode()
    assert f"<Stream " in body and url in body

    path = url.removeprefix("wss://api.example.test/api/v1/telephony/ws/")
    wf, org, run, token = path.split("/")
    assert (wf, org, run) == ("7", "3", "42")
    assert ws_auth.verify_ws_token(int(wf), int(org), int(run), token)
    assert not ws_auth.verify_ws_token(int(wf), int(org), 43, token)


async def test_plivo_outbound_answer_xml_carries_the_same_kind_of_url(monkeypatch):
    monkeypatch.setattr(
        "api.services.telephony.providers.plivo.provider.get_backend_endpoints",
        AsyncMock(return_value=("https://api.example.test", "wss://api.example.test")),
    )
    xml = await _plivo().get_webhook_response(7, 3, 42)
    token = xml.split("/api/v1/telephony/ws/7/3/42/")[1].split("<")[0]
    assert ws_auth.verify_ws_token(7, 3, 42, token)


def test_every_provider_builds_its_media_url_through_the_signer():
    """A provider that inlines the URL would skip the token and stay open."""
    import pathlib
    import re

    root = (
        pathlib.Path(__file__).resolve().parents[2]
        / "services"
        / "telephony"
        / "providers"
    )
    inlined = []
    for path in root.glob("*/provider.py"):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if (
                re.search(r"""f["'].*/api/v1/telephony/ws/""", line)
                and "build_media_ws_url" not in line
            ):
                inlined.append(f"{path.parent.name}:{number}")
    assert inlined == []


def test_the_dispatcher_signs_the_url_it_gives_the_carrier():
    import inspect

    source = inspect.getsource(telephony_routes.handle_inbound_run)
    assert "ws_auth.build_media_ws_url" in source and "start_inbound_stream" in source


def test_sequential_run_ids_do_not_help_a_guesser():
    tokens = {_mint(run=r) for r in range(1000, 1050)}
    assert len(tokens) == 50  # a different token per run
    assert not any(ws_auth.verify_ws_token(7, 3, 1051, t) for t in tokens)


# --- through the real route and a real WebSocket client ---------------------------


@pytest.fixture
def route_client(world):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(telephony_routes.router, prefix="/api/v1")
    return TestClient(app)


def _close_code(client, url):
    from starlette.websockets import WebSocketDisconnect

    try:
        with client.websocket_connect(url) as ws:
            message = ws.receive()
    except WebSocketDisconnect as exc:
        return exc.code
    return message.get("code") if message.get("type") == "websocket.close" else None


def test_the_route_refuses_an_expired_token_and_touches_nothing(
    route_client, world, monkeypatch
):
    url = f"/api/v1/telephony/ws/7/3/42/{_mint()}"
    monkeypatch.setattr(ws_auth.time, "time", lambda: NOW + TTL + 10)

    assert _close_code(route_client, url) == 4401
    _untouched(world)


def test_the_route_refuses_a_run_id_guess_without_a_token(route_client, world):
    for run in (41, 42, 43):
        assert _close_code(route_client, f"/api/v1/telephony/ws/7/3/{run}") == 4401
    _untouched(world)


def test_the_route_serves_the_real_call_once_and_refuses_a_replay(route_client, world):
    url = f"/api/v1/telephony/ws/7/3/42/{_mint()}"

    first = _close_code(route_client, url)
    second = _close_code(route_client, url)

    assert first != 4401 and second == 4409
    world.provider.handle_websocket.assert_awaited_once()
