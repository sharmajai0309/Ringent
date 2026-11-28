"""The Cloudonix transfer callback must carry a transfer-bound token and be idempotent.

``POST /api/v1/telephony/cloudonix/transfer-result/{transfer_id}`` is the ``callback`` of
the transfer's destination call. Cloudonix does not sign it, so the URL given to Cloudonix
carries a short-lived HMAC token bound to that transfer, and the route publishes only what
the stored transfer allows. Everything here is local: in-memory Redis (plus the dev stack's
real Redis for the concurrency check), made-up secrets, no network.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from loguru import logger

from api import constants
from api.services.telephony import ws_auth
from api.services.telephony.call_transfer_manager import CallTransferManager
from api.services.telephony.providers.cloudonix import provider as provider_module
from api.services.telephony.providers.cloudonix import routes
from api.services.telephony.providers.cloudonix.provider import CloudonixProvider
from api.services.telephony.transfer_event_protocol import (
    TransferContext,
    TransferEvent,
    TransferEventType,
    TransferRedisChannels,
)

SECRET = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
T0 = 1_800_000_000.0
TTL = ws_auth.TRANSFER_TOKEN_TTL_SECONDS
SESSION_TOKEN = "DESTINATION-SESSION-SENTINEL"
CALLER = "caller-session"
ANSWERED = {"StatusCallbackEvent": "participant-join", "Session": "forged-session"}
BUSY = {"status": "busy", "Session": "forged-session"}


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", SECRET)


# --- the token itself ------------------------------------------------------------------------


def test_a_token_is_an_expiry_and_a_mac_bound_to_provider_and_transfer():
    token = ws_auth.mint_transfer_callback_token("cloudonix", "tx-1", now=T0)
    expiry, dot, mac = token.partition(".")
    assert dot and expiry == str(int(T0) + TTL) and len(mac) == 64
    assert ws_auth.verify_transfer_callback_token("cloudonix", "tx-1", token, now=T0)
    assert not ws_auth.verify_transfer_callback_token(
        "cloudonix", "tx-2", token, now=T0
    )
    assert not ws_auth.verify_transfer_callback_token("telnyx", "tx-1", token, now=T0)


def test_the_lifetime_is_bounded_and_covers_a_transfer():
    assert 300 <= TTL <= 3600  # the transfer record itself lives 5 minutes


def test_valid_until_the_expiry_second_and_not_after():
    token = ws_auth.mint_transfer_callback_token("cloudonix", "tx-1", now=T0)
    check = ws_auth.verify_transfer_callback_token
    assert check("cloudonix", "tx-1", token, now=T0 + TTL)
    assert not check("cloudonix", "tx-1", token, now=T0 + TTL + 1)


def test_an_edited_expiry_is_refused():
    token = ws_auth.mint_transfer_callback_token("cloudonix", "tx-1", now=T0)
    _, _, mac = token.partition(".")
    for expiry in (int(T0) + TTL + 3600, int(T0) + 10):
        forged = f"{expiry}.{mac}"
        assert not ws_auth.verify_transfer_callback_token(
            "cloudonix", "tx-1", forged, now=T0
        )


@pytest.mark.parametrize(
    "token",
    [
        None,
        "",
        "garbage",
        ".",
        "123.",
        ".abc",
        "abc.def",
        "1800000600." + "g" * 64,
        "1800000600." + "a" * 63,
        "1800000600." + "A" * 64,
        "9" * 13 + "." + "a" * 64,
        "1800000600." + "a" * 64 + ".extra",
        "x" * 5000,
        "ünïcode.token",
    ],
)
def test_malformed_tokens_are_refused_without_raising(token):
    assert not ws_auth.verify_transfer_callback_token(
        "cloudonix", "tx-1", token, now=T0
    )


def test_a_media_or_events_token_cannot_stand_in():
    media = ws_auth.mint_ws_token(7, 3, 42, now=T0)
    events = ws_auth.mint_events_token(42, now=T0)
    for token in (media, events):
        assert not ws_auth.verify_transfer_callback_token(
            "cloudonix", "42", token, now=T0
        )
    transfer = ws_auth.mint_transfer_callback_token("cloudonix", "42", now=T0)
    assert not ws_auth.verify_events_token(42, transfer, now=T0)
    assert not ws_auth.verify_ws_token(7, 3, 42, transfer, now=T0)


def test_rotating_the_secret_invalidates_tokens(monkeypatch):
    token = ws_auth.mint_transfer_callback_token("cloudonix", "tx-1", now=T0)
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", "another-secret-" * 4)
    assert not ws_auth.verify_transfer_callback_token(
        "cloudonix", "tx-1", token, now=T0
    )


def test_without_a_secret_nothing_is_minted_or_verified(monkeypatch):
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", None)
    assert ws_auth.mint_transfer_callback_token("cloudonix", "tx-1") is None
    assert not ws_auth.verify_transfer_callback_token("cloudonix", "tx-1", "1.a")


# --- dialing ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_dial_gives_cloudonix_the_token_in_both_places_and_logs_no_token(
    monkeypatch,
):
    captured = {}

    class Response:
        status = 200

        async def text(self):
            return "{}"

        async def json(self):
            return {"token": SESSION_TOKEN}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class Session:
        def post(self, url, json=None, headers=None):
            captured["payload"] = json
            return Response()

    @asynccontextmanager
    async def shared_session(*args, **kwargs):
        yield Session()

    monkeypatch.setattr(provider_module, "shared_session", shared_session)
    monkeypatch.setattr(
        provider_module,
        "get_backend_endpoints",
        AsyncMock(return_value=("https://api.example.com", "")),
    )
    provider = CloudonixProvider(
        {
            "bearer_token": "bearer-sentinel",
            "domain_id": "friendly-name.cloudonix.net",
            "from_numbers": ["+15551230001"],
        }
    )
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        result = await provider.transfer_call("+15551230002", "tx-1", "conference-1")
    finally:
        logger.remove(sink)
    callback = captured["payload"]["callback"]
    base, _, token = callback.partition("?token=")
    assert (
        base
        == "https://api.example.com/api/v1/telephony/cloudonix/transfer-result/tx-1"
    )
    assert ws_auth.verify_transfer_callback_token("cloudonix", "tx-1", token)
    assert f'statusCallback="{callback}"' in captured["payload"]["cxml"]
    assert "&" not in callback and '"' not in callback  # safe inside the attribute
    assert result["call_sid"] == SESSION_TOKEN
    text = "".join(str(line) for line in lines)
    for sentinel in (token, SESSION_TOKEN, "+15551230002", "bearer-sentinel"):
        assert sentinel not in text


@pytest.mark.asyncio
async def test_the_dial_without_a_secret_keeps_the_plain_url(monkeypatch):
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", None)
    captured = {}

    class Response:
        status = 200

        async def text(self):
            return "{}"

        async def json(self):
            return {"token": SESSION_TOKEN}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class Session:
        def post(self, url, json=None, headers=None):
            captured["payload"] = json
            return Response()

    @asynccontextmanager
    async def shared_session(*args, **kwargs):
        yield Session()

    monkeypatch.setattr(provider_module, "shared_session", shared_session)
    monkeypatch.setattr(
        provider_module,
        "get_backend_endpoints",
        AsyncMock(return_value=("https://api.example.com", "")),
    )
    provider = CloudonixProvider(
        {
            "bearer_token": "b",
            "domain_id": "friendly-name.cloudonix.net",
            "from_numbers": ["+15551230001"],
        }
    )
    await provider.transfer_call("+15551230002", "tx-1", "conference-1")
    assert "?" not in captured["payload"]["callback"]


# --- the route ------------------------------------------------------------------------------------


class MemoryRedis:
    """Enough of Redis for the transfer manager; every call yields to other tasks."""

    def __init__(self):
        self.values = {}
        self.published = []

    async def setex(self, key, ttl, value):
        await asyncio.sleep(0)
        self.values[key] = value

    async def get(self, key):
        await asyncio.sleep(0)
        return self.values.get(key)

    async def delete(self, *keys):
        await asyncio.sleep(0)
        for key in keys:
            self.values.pop(key, None)

    async def publish(self, channel, data):
        await asyncio.sleep(0)
        self.published.append((channel, json.loads(data)))

    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.values:
            await asyncio.sleep(0)
            return None
        self.values[key] = value
        await asyncio.sleep(0)
        return True


def make_context(transfer_id="tx-1", **changes) -> TransferContext:
    values = dict(
        transfer_id=transfer_id,
        call_sid=SESSION_TOKEN,
        target_number="+15551230002",
        tool_uuid="tool-1",
        original_call_sid=CALLER,
        conference_name="transfer-caller",
        initiated_at=0,
        workflow_run_id=42,
    )
    values.update(changes)
    return TransferContext(**values)


async def wire(monkeypatch, redis, transfer_id="tx-1"):
    manager = CallTransferManager(redis_client=redis)
    await manager.store_transfer_context(make_context(transfer_id))
    provider = CloudonixProvider(
        {
            "bearer_token": "b",
            "domain_id": "friendly-name.cloudonix.net",
            "from_numbers": ["+15551230001"],
        }
    )
    lookups = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(workflow_id=3)),
        workflow=AsyncMock(return_value=SimpleNamespace(organization_id=7)),
        provider=AsyncMock(return_value=provider),
    )
    monkeypatch.setattr(
        routes, "get_call_transfer_manager", AsyncMock(return_value=manager)
    )
    monkeypatch.setattr(routes.db_client, "get_workflow_run_by_id", lookups.run)
    monkeypatch.setattr(routes.db_client, "get_workflow_by_id", lookups.workflow)
    monkeypatch.setattr(routes, "get_telephony_provider_for_run", lookups.provider)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1/telephony")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="https://api.example.com",
    ) as client:
        yield SimpleNamespace(
            client=client,
            manager=manager,
            redis=redis,
            lookups=lookups,
            transfer_id=transfer_id,
        )


@pytest.fixture
async def transfer(monkeypatch):
    async for wired in wire(monkeypatch, MemoryRedis()):
        yield wired


@pytest.fixture
async def live(monkeypatch):
    """The same wiring against the real Redis of the local dev stack, if it is running."""
    import os
    import uuid

    import redis.asyncio as aioredis

    client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    try:
        await client.ping()
    except Exception:
        await client.aclose()
        pytest.skip("no Redis reachable at REDIS_URL")
    transfer_id = f"tx-live-{uuid.uuid4().hex[:12]}"
    try:
        async for wired in wire(monkeypatch, client, transfer_id):
            yield wired
    finally:
        keys = [k async for k in client.scan_iter(f"*{transfer_id}*")]
        keys.append(TransferRedisChannels.transfer_context_by_call_sid_key(CALLER))
        await client.delete(*keys)
        await client.aclose()


def url(transfer_id="tx-1", token="valid"):
    path = f"/api/v1/telephony/cloudonix/transfer-result/{transfer_id}"
    if token == "valid":
        token = ws_auth.mint_transfer_callback_token("cloudonix", transfer_id)
    return path if token is None else f"{path}?token={token}"


async def post(client, data, *, target=None, as_form=False, **kw):
    target = target or url(**kw)
    if as_form:
        return await client.post(target, data=data)
    return await client.post(target, json=data)


def stored_result(redis, transfer_id="tx-1"):
    raw = redis.values.get(f"transfer:result:{transfer_id}")
    return json.loads(raw) if raw else None


# --- who may call it ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_callback_without_the_token_does_nothing(transfer):
    before = dict(transfer.redis.values)
    response = await post(transfer.client, ANSWERED, token=None)
    assert response.status_code == 404
    assert transfer.redis.values == before
    assert not transfer.redis.published
    transfer.lookups.run.assert_not_awaited()  # not even a lookup for a stranger


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "token",
    ["", "garbage", "1.a", "x" * 300, "1800000600." + "a" * 64, "%00"],
)
async def test_a_malformed_token_is_rejected(transfer, token):
    response = await post(transfer.client, ANSWERED, token=token)
    assert response.status_code == 404
    assert not transfer.redis.published
    transfer.lookups.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_token_for_another_transfer_is_rejected(transfer):
    other = ws_auth.mint_transfer_callback_token("cloudonix", "tx-2")
    response = await post(transfer.client, ANSWERED, token=other)
    assert response.status_code == 404
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_a_token_minted_for_another_provider_is_rejected(transfer):
    other = ws_auth.mint_transfer_callback_token("telnyx", "tx-1")
    assert (await post(transfer.client, ANSWERED, token=other)).status_code == 404
    events = ws_auth.mint_events_token("tx-1")
    assert (await post(transfer.client, ANSWERED, token=events)).status_code == 404
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_an_expired_token_is_rejected(transfer, monkeypatch):
    token = ws_auth.mint_transfer_callback_token("cloudonix", "tx-1")
    real = ws_auth.time.time
    monkeypatch.setattr(ws_auth.time, "time", lambda: real() + TTL + 5)
    assert (await post(transfer.client, ANSWERED, token=token)).status_code == 404
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_every_rejection_looks_the_same(transfer):
    bodies = {
        (await post(transfer.client, ANSWERED, token=None)).text,
        (await post(transfer.client, ANSWERED, token="garbage")).text,
        (
            await post(
                transfer.client,
                ANSWERED,
                token=ws_auth.mint_transfer_callback_token("cloudonix", "tx-2"),
            )
        ).text,
    }
    assert len(bodies) == 1


@pytest.mark.asyncio
async def test_a_deployment_without_a_secret_is_the_local_dev_case(
    transfer, monkeypatch
):
    """Reachable deployments cannot start without the secret (require_telephony_ws_auth)."""
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", None)
    assert (await post(transfer.client, ANSWERED, token=None)).status_code == 200


# --- which transfer it may touch ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_authentic_callback_for_a_vanished_transfer_is_ignored(transfer):
    await transfer.manager.remove_transfer_context("tx-1")
    response = await post(transfer.client, ANSWERED)
    assert response.status_code == 200  # the earlier contract for a late callback
    assert response.json() == {"status": "ignored", "reason": "unknown_transfer"}
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_a_transfer_that_belongs_to_another_provider_is_refused(transfer):
    transfer.lookups.provider.return_value = SimpleNamespace(PROVIDER_NAME="telnyx")
    assert (await post(transfer.client, ANSWERED)).status_code == 404
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_a_transfer_whose_run_or_agent_is_gone_is_refused(transfer):
    transfer.lookups.run.return_value = None
    assert (await post(transfer.client, ANSWERED)).status_code == 404
    transfer.lookups.run.return_value = SimpleNamespace(workflow_id=3)
    transfer.lookups.workflow.return_value = None
    assert (await post(transfer.client, ANSWERED)).status_code == 404
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_the_organization_comes_from_the_stored_transfer(transfer):
    forged = {**ANSWERED, "domain": "other.cloudonix.net", "OrganizationId": "999"}
    assert (await post(transfer.client, forged)).status_code == 200
    transfer.lookups.run.assert_awaited_once_with(42)
    assert transfer.lookups.provider.call_args.args[1] == 7


# --- what a valid callback does --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_valid_answer_publishes_one_event_built_from_the_stored_transfer(
    transfer,
):
    response = await post(transfer.client, ANSWERED)
    assert response.status_code == 200
    assert response.json() == {"status": "completed"}  # contract unchanged
    event = stored_result(transfer.redis)
    assert event["type"] == "destination_answered"
    assert event["original_call_sid"] == CALLER
    assert event["conference_name"] == "transfer-caller"
    assert (
        event["transfer_call_sid"] == SESSION_TOKEN
    )  # not the "forged-session" in the body
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status",
    ["busy", "noanswer", "cancel", "nocredit", "error", "congestion", "failed", "BUSY"],
)
async def test_a_valid_terminal_failure_publishes_a_failed_event(transfer, status):
    assert (await post(transfer.client, {"status": status})).status_code == 200
    event = stored_result(transfer.redis)
    assert event["type"] == "transfer_failed"
    assert event["reason"] == status.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["ringing", "processing", "connected", "", "weird"])
async def test_intermediate_statuses_publish_nothing_and_look_nothing_up(
    transfer, status
):
    response = await post(transfer.client, {"status": status})
    assert response.json() == {"status": "pending"}
    assert not transfer.redis.published
    transfer.lookups.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_form_encoded_and_list_bodies_still_work(transfer):
    assert (await post(transfer.client, ANSWERED, as_form=True)).status_code == 200
    assert stored_result(transfer.redis)["type"] == "destination_answered"
    await transfer.manager.remove_transfer_context("tx-1")
    await transfer.manager.store_transfer_context(make_context())
    await transfer.redis.delete("transfer:result:tx-1")
    assert (await post(transfer.client, [BUSY])).status_code == 200
    assert stored_result(transfer.redis)["reason"] == "busy"


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["not json", "{", '"text"', "123"])
async def test_an_authentic_but_unusable_body_is_a_400_not_a_crash(transfer, raw):
    response = await transfer.client.post(
        url(), content=raw, headers={"content-type": "application/json"}
    )
    assert response.status_code == 400
    assert not transfer.redis.published


# --- repeats, races and attempts to rewrite the outcome ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_repeated_answer_is_accepted_and_published_once(transfer):
    codes = [(await post(transfer.client, ANSWERED)).status_code for _ in range(4)]
    assert codes == [200] * 4
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("round_", range(25))
async def test_simultaneous_duplicates_publish_once(transfer, round_):
    """25 rounds x 8 simultaneous duplicates: one outcome each round."""
    responses = await asyncio.gather(
        *(post(transfer.client, ANSWERED) for _ in range(8))
    )
    assert {r.status_code for r in responses} == {200}
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_a_late_failure_cannot_undo_an_answer(transfer):
    await post(transfer.client, ANSWERED)
    await post(transfer.client, BUSY)
    assert stored_result(transfer.redis)["type"] == "destination_answered"
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_a_late_answer_cannot_revive_a_failed_transfer(transfer):
    await post(transfer.client, BUSY)
    await post(transfer.client, ANSWERED)
    assert stored_result(transfer.redis)["type"] == "transfer_failed"
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_a_failure_the_agent_decided_is_kept(transfer):
    await transfer.manager.publish_transfer_event(
        TransferEvent(
            type=TransferEventType.TRANSFER_FAILED,
            transfer_id="tx-1",
            original_call_sid=CALLER,
            reason="timeout",
        ),
        only_if_pending=True,
    )
    await post(transfer.client, ANSWERED)
    assert stored_result(transfer.redis)["reason"] == "timeout"


@pytest.mark.asyncio
async def test_rejected_requests_leave_the_stored_state_alone(transfer):
    await post(transfer.client, BUSY)
    before = dict(transfer.redis.values)
    for kwargs in ({"token": None}, {"token": "bad"}):
        assert (await post(transfer.client, ANSWERED, **kwargs)).status_code == 404
    assert transfer.redis.values == before
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_real_redis_simultaneous_duplicates_publish_once(live):
    """Atomicity comes from Redis SET NX, so check it there: 5 rounds x 20 duplicates."""
    redis = await live.manager._get_redis()
    target = url(live.transfer_id)
    for _ in range(5):
        await redis.delete(*[k async for k in redis.scan_iter(f"*{live.transfer_id}*")])
        await live.manager.store_transfer_context(make_context(live.transfer_id))
        seen = []
        channel = TransferRedisChannels.transfer_events(live.transfer_id)
        pubsub = redis.pubsub()
        await pubsub.subscribe(channel)
        responses = await asyncio.gather(
            *(post(live.client, ANSWERED, target=target) for _ in range(20))
        )
        assert {r.status_code for r in responses} == {200}
        await asyncio.sleep(0.2)
        while (message := await pubsub.get_message(timeout=0.05)) is not None:
            if message["type"] == "message":
                seen.append(message["data"])
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()
        assert len(seen) == 1


# --- logs ------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_logs_never_carry_the_token_the_session_or_a_long_status(transfer):
    token = ws_auth.mint_transfer_callback_token("cloudonix", "tx-1")
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        await post(transfer.client, ANSWERED, token="rejected-token-sentinel")
        await post(transfer.client, {**ANSWERED, "Session": SESSION_TOKEN})
        await post(transfer.client, {"status": "z" * 500}, target=url(token=token))
    finally:
        logger.remove(sink)
    # The server's own lines. (The httpx test client logs the URL it called; uvicorn's
    # access line is masked by the stdlib intercept, which ws_auth.redact_token covers.)
    text = "".join(
        str(line)
        for line in lines
        if not line.record["message"].startswith("HTTP Request:")
    )
    assert "conferenceStatus=participant-join" in text  # the filter kept something
    assert token not in text
    assert "rejected-token-sentinel" not in text
    assert SESSION_TOKEN not in text
    assert "z" * 50 not in text
    assert "conferenceStatus=participant-join" in text  # still diagnosable


# --- request cancellation ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_cancelled_request_leaves_nothing_half_done_and_a_retry_works(transfer):
    """The route holds no claim, so cancelling it mid-publish cannot strand the transfer."""
    entered = asyncio.Event()
    real_publish = transfer.manager.publish_transfer_event

    async def stuck(*args, **kwargs):
        entered.set()
        await asyncio.sleep(30)

    transfer.manager.publish_transfer_event = stuck
    request = asyncio.create_task(post(transfer.client, ANSWERED))
    await asyncio.wait_for(entered.wait(), 5)
    request.cancel()
    await asyncio.gather(request, return_exceptions=True)
    assert stored_result(transfer.redis) is None
    assert not transfer.redis.published

    transfer.manager.publish_transfer_event = real_publish
    assert (await post(transfer.client, ANSWERED)).status_code == 200
    assert stored_result(transfer.redis)["type"] == "destination_answered"
    assert len(transfer.redis.published) == 1


# --- the command this transfer sends to Cloudonix: moving the caller -------------------------------------------------


@pytest.mark.asyncio
async def test_moving_the_caller_is_tried_once_even_when_the_outcome_is_unknown(
    monkeypatch,
):
    """A timeout on the session switch is not retried; the transfer context is dropped."""
    from api.services.http_client import ProviderHttpTimeout
    from api.services.telephony.providers.cloudonix import strategies

    attempts = []

    class Session:
        def post(self, *args, **kwargs):
            attempts.append(kwargs.get("json"))
            raise ProviderHttpTimeout("cloudonix", "action", "read")

    @asynccontextmanager
    async def shared_session(*args, **kwargs):
        yield Session()

    strategy = strategies.CloudonixConferenceStrategy()
    cleanup = AsyncMock()
    monkeypatch.setattr(strategies, "shared_session", shared_session)
    monkeypatch.setattr(
        strategy,
        "_find_transfer_context_for_call",
        AsyncMock(return_value=make_context()),
    )
    monkeypatch.setattr(strategy, "_cleanup_transfer_context", cleanup)
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        done = await strategy.execute_transfer(
            {
                "call_sid": CALLER,
                "account_sid": "domain",
                "auth_token": "bearer-sentinel",
            }
        )
    finally:
        logger.remove(sink)
    assert done is False
    assert len(attempts) == 1
    cleanup.assert_awaited_once_with("tx-1")
    text = "".join(str(line) for line in lines)
    assert CALLER not in text
    assert "bearer-sentinel" not in text


@pytest.mark.asyncio
async def test_the_caller_that_is_moved_is_the_one_stored_with_the_transfer(
    monkeypatch,
):
    from api.services.telephony.providers.cloudonix import strategies

    seen = []

    class Response:
        status = 200

        async def text(self):
            return ""

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class Session:
        def post(self, url, json=None, headers=None):
            seen.append((url, json))
            return Response()

    @asynccontextmanager
    async def shared_session(*args, **kwargs):
        yield Session()

    strategy = strategies.CloudonixConferenceStrategy()
    monkeypatch.setattr(strategies, "shared_session", shared_session)
    monkeypatch.setattr(
        strategy,
        "_find_transfer_context_for_call",
        AsyncMock(return_value=make_context()),
    )
    monkeypatch.setattr(strategy, "_cleanup_transfer_context", AsyncMock())
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        assert await strategy.execute_transfer(
            {"call_sid": "media-call-sid", "account_sid": "domain", "auth_token": "t"}
        )
    finally:
        logger.remove(sink)
    ((url, payload),) = seen
    assert url.endswith(f"/sessions/{CALLER}/application")  # from the stored transfer
    assert "transfer-caller" in payload["cxml"]
    assert CALLER not in "".join(str(line) for line in lines)
