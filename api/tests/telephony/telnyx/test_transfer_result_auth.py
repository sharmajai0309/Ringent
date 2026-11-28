"""The Telnyx transfer-result webhook must be signed, bound to its transfer and at-most-once.

``POST /api/v1/telephony/telnyx/transfer-result/{transfer_id}`` receives the Ed25519-signed
Call Control events of a transfer's destination leg (the dial sets it as ``webhook_url``).
Its two side effects, creating a conference and hanging up the caller, use the
organization's Telnyx API key. Everything here is local: real Ed25519 signatures made with
throwaway keys, an in-memory Redis whose operations yield to the event loop so races are
real, mocked Telnyx commands. No network, no carrier.
"""

import asyncio
import base64
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import nacl.signing
import pytest
from fastapi import FastAPI
from loguru import logger

from api.services.http_client import ProviderHttpTimeout
from api.services.telephony.call_transfer_manager import CallTransferManager
from api.services.telephony.providers.telnyx import provider as provider_module
from api.services.telephony.providers.telnyx import routes
from api.services.telephony.providers.telnyx.provider import (
    TelnyxProvider,
    transfer_client_state,
)
from api.services.telephony.transfer_event_protocol import (
    TransferContext,
    TransferRedisChannels,
)

PATH = "/api/v1/telephony/telnyx/transfer-result/tx-1"
DESTINATION_LEG = "leg-destination"
CALLER_LEG = "leg-caller"
API_KEY = "KEY-SENTINEL-not-real"
DESTINATION_NUMBER = "+15551239999"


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
        # no await between the test and the write: like Redis, one atomic step
        if nx and key in self.values:
            await asyncio.sleep(0)
            return None
        self.values[key] = value
        await asyncio.sleep(0)
        return True


def keypair():
    signing = nacl.signing.SigningKey.generate()
    return signing, base64.b64encode(bytes(signing.verify_key)).decode()


ORG_KEY, ORG_PUBLIC = keypair()
OTHER_KEY, _ = keypair()


def sign(body: str, key=ORG_KEY, timestamp=None) -> dict:
    stamp = str(int(time.time()) if timestamp is None else timestamp)
    signature = key.sign(f"{stamp}|{body}".encode()).signature
    return {
        "telnyx-signature-ed25519": base64.b64encode(signature).decode(),
        "telnyx-timestamp": stamp,
    }


def event(event_type, *, transfer_id="tx-1", **payload) -> str:
    payload.setdefault("call_control_id", DESTINATION_LEG)
    payload.setdefault("client_state", transfer_client_state(transfer_id))
    payload.setdefault("to", DESTINATION_NUMBER)
    return json.dumps(
        {"data": {"event_type": event_type, "payload": payload}}, separators=(",", ":")
    )


def make_context(**changes) -> TransferContext:
    values = dict(
        transfer_id="tx-1",
        call_sid=DESTINATION_LEG,
        target_number=DESTINATION_NUMBER,
        tool_uuid="tool-1",
        original_call_sid=CALLER_LEG,
        conference_name="transfer-caller",
        initiated_at=0,
        workflow_run_id=42,
    )
    values.update(changes)
    return TransferContext(**values)


async def wire(monkeypatch, redis, transfer_id="tx-1"):
    manager = CallTransferManager(redis_client=redis)
    await manager.store_transfer_context(make_context(transfer_id=transfer_id))
    provider = TelnyxProvider(
        {
            "api_key": API_KEY,
            "connection_id": "conn-1",
            "webhook_public_key": ORG_PUBLIC,
            "from_numbers": ["+15551230002"],
        }
    )
    commands = SimpleNamespace(
        conference=AsyncMock(return_value="conf-1"), hangup=AsyncMock(return_value=True)
    )

    async def create_conference(**kwargs):
        await asyncio.sleep(0.005)  # widen the window in which a duplicate could race
        return await commands.conference(**kwargs)

    monkeypatch.setattr(provider, "create_conference", create_conference)

    class FakeHangup:
        async def execute_hangup(self, context):
            return await commands.hangup(context)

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
    monkeypatch.setattr(routes, "TelnyxHangupStrategy", FakeHangup)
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
            commands=commands,
            lookups=lookups,
            provider=provider,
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
            wired.transfer_id = transfer_id
            yield wired
    finally:
        keys = [k async for k in client.scan_iter(f"*{transfer_id}*")]
        keys.append(TransferRedisChannels.transfer_context_by_call_sid_key(CALLER_LEG))
        await client.delete(*keys)
        await client.aclose()


async def post(client, body: str, headers=None, path=PATH):
    return await client.post(
        path,
        content=body,
        headers={"content-type": "application/json", **(headers or {})},
    )


async def signed(client, body, **kw):
    return await post(client, body, sign(body, **kw))


def no_commands(transfer):
    transfer.commands.conference.assert_not_awaited()
    transfer.commands.hangup.assert_not_awaited()


def stored_result(redis):
    raw = redis.values.get("transfer:result:tx-1")
    return json.loads(raw) if raw else None


ANSWERED = event("call.answered")
HANGUP = event("call.hangup", hangup_cause="busy")


# --- who may call it ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_unsigned_request_does_nothing(transfer):
    before = dict(transfer.redis.values)
    response = await post(transfer.client, ANSWERED)
    assert response.status_code == 404
    no_commands(transfer)
    assert transfer.redis.values == before
    assert not transfer.redis.published


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "signature",
    ["", "not base64 !!", base64.b64encode(b"short").decode(), "A" * 5000],
)
async def test_a_malformed_signature_is_rejected(transfer, signature):
    headers = {
        "telnyx-signature-ed25519": signature,
        "telnyx-timestamp": str(int(time.time())),
    }
    response = await post(transfer.client, ANSWERED, headers)
    assert response.status_code == 404
    no_commands(transfer)
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_a_signature_from_another_key_is_rejected(transfer):
    # another organization's webhook key (or an attacker's) cannot authorize this one
    response = await signed(transfer.client, ANSWERED, key=OTHER_KEY)
    assert response.status_code == 404
    no_commands(transfer)
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_the_key_comes_from_the_stored_transfer_not_the_request(transfer):
    body = event("call.answered", connection_id="conn-attacker", account="acct-x")
    response = await signed(transfer.client, body)
    assert response.status_code == 200
    transfer.lookups.run.assert_awaited_once_with(
        42
    )  # the run recorded with the transfer
    assert transfer.lookups.provider.call_args.args[1] == 7  # its agent's organization


@pytest.mark.asyncio
async def test_a_body_changed_after_signing_is_rejected(transfer):
    headers = sign(HANGUP)
    response = await post(transfer.client, ANSWERED, headers)  # signed for the hangup
    assert response.status_code == 404
    no_commands(transfer)
    assert not transfer.redis.published


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", [-301, -3600, 301, 3600])
async def test_a_stale_or_future_timestamp_is_rejected(transfer, offset):
    response = await signed(
        transfer.client, ANSWERED, timestamp=int(time.time()) + offset
    )
    assert response.status_code == 404
    no_commands(transfer)


@pytest.mark.asyncio
async def test_a_timestamp_inside_the_window_is_accepted(transfer):
    response = await signed(transfer.client, ANSWERED, timestamp=int(time.time()) - 250)
    assert response.status_code == 200
    transfer.commands.conference.assert_awaited_once()


@pytest.mark.asyncio
async def test_pre_answer_events_also_need_a_signature(transfer):
    for kind in ("call.initiated", "call.bridging", "streaming.started"):
        assert (await post(transfer.client, event(kind))).status_code == 404
        response = await signed(transfer.client, event(kind))
        assert response.status_code == 200
        assert response.json() == {"status": "pending"}
    no_commands(transfer)
    assert not transfer.redis.published


# --- which transfer it may touch --------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_unknown_or_expired_transfer_is_not_found(transfer):
    await transfer.manager.remove_transfer_context("tx-1")
    response = await signed(transfer.client, ANSWERED)
    assert response.status_code == 404
    transfer.lookups.provider.assert_not_awaited()
    no_commands(transfer)


@pytest.mark.asyncio
async def test_a_transfer_that_belongs_to_another_provider_is_not_found(transfer):
    transfer.lookups.provider.return_value = SimpleNamespace(
        api_key=API_KEY, verify_inbound_signature=AsyncMock(return_value=True)
    )
    response = await signed(transfer.client, ANSWERED)
    assert response.status_code == 404
    no_commands(transfer)


@pytest.mark.asyncio
async def test_an_error_does_not_say_why(transfer):
    bodies = {
        (await post(transfer.client, ANSWERED)).text,
        (await signed(transfer.client, ANSWERED, key=OTHER_KEY)).text,
        (
            await signed(
                transfer.client,
                event("call.answered", client_state="x", call_control_id="other"),
            )
        ).text,
    }
    await transfer.manager.remove_transfer_context("tx-1")
    bodies.add((await signed(transfer.client, ANSWERED)).text)
    assert len(bodies) == 1


@pytest.mark.asyncio
async def test_a_genuine_event_for_another_call_is_rejected(transfer):
    """The signature does not cover the URL, so a replayed event must not be taken."""
    other = event("call.answered", call_control_id="leg-other", client_state="")
    before = dict(transfer.redis.values)
    response = await signed(transfer.client, other)
    assert response.status_code == 404
    no_commands(transfer)
    assert transfer.redis.values == before


@pytest.mark.asyncio
async def test_an_event_marked_for_another_transfer_is_rejected(transfer):
    other = event(
        "call.answered",
        call_control_id="leg-other",
        client_state=transfer_client_state("tx-2"),
    )
    assert (await signed(transfer.client, other)).status_code == 404
    no_commands(transfer)


@pytest.mark.asyncio
async def test_the_marker_binds_the_event_even_when_the_leg_id_changed(transfer):
    moved = event("call.answered", call_control_id="leg-destination-reissued")
    response = await signed(transfer.client, moved)
    assert response.status_code == 200
    kwargs = transfer.commands.conference.call_args.kwargs
    assert kwargs["seed_call_control_id"] == "leg-destination-reissued"
    context = await transfer.manager.get_transfer_context("tx-1")
    assert context.call_sid == "leg-destination-reissued"  # refreshed, as before


@pytest.mark.asyncio
async def test_the_recorded_leg_binds_a_transfer_dialed_without_the_marker(transfer):
    plain = event("call.answered", client_state=None)
    assert (await signed(transfer.client, plain)).status_code == 200


@pytest.mark.asyncio
async def test_without_any_binding_nothing_is_accepted(transfer):
    await transfer.manager.store_transfer_context(make_context(call_sid=None))
    plain = event("call.answered", client_state=None)
    assert (await signed(transfer.client, plain)).status_code == 404
    no_commands(transfer)


@pytest.mark.asyncio
async def test_the_caller_leg_cannot_be_named_by_the_request(transfer):
    await transfer.manager.store_transfer_context(make_context(conference_id="conf-1"))
    body = event(
        "call.hangup",
        hangup_cause="normal_clearing",
        original_call_sid="leg-someone-else",
        caller_call_control_id="leg-someone-else",
        call_control_id_to_hang_up="leg-someone-else",
    )
    response = await signed(transfer.client, body)
    assert response.status_code == 200
    (context,) = transfer.commands.hangup.call_args.args
    assert context["call_control_id"] == CALLER_LEG  # from the stored transfer
    assert context["api_key"] == API_KEY


# --- what a valid event does ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_valid_answer_seeds_one_conference_and_publishes_one_answer(transfer):
    response = await signed(transfer.client, ANSWERED)
    assert response.status_code == 200
    assert response.json() == {"status": "success"}  # contract unchanged
    transfer.commands.conference.assert_awaited_once_with(
        seed_call_control_id=DESTINATION_LEG, name="transfer-caller"
    )
    assert stored_result(transfer.redis)["type"] == "destination_answered"
    assert len(transfer.redis.published) == 1
    context = await transfer.manager.get_transfer_context("tx-1")
    assert context.conference_id == "conf-1"


@pytest.mark.asyncio
async def test_a_pre_answer_hangup_publishes_a_failure_and_sends_no_command(transfer):
    response = await signed(transfer.client, HANGUP)
    assert response.status_code == 200
    assert stored_result(transfer.redis)["reason"] == "busy"
    no_commands(transfer)


@pytest.mark.asyncio
async def test_a_post_answer_hangup_hangs_up_the_caller_once_and_ends_the_transfer(
    transfer,
):
    await transfer.manager.store_transfer_context(make_context(conference_id="conf-1"))
    response = await signed(transfer.client, event("call.hangup"))
    assert response.status_code == 200
    transfer.commands.hangup.assert_awaited_once()
    assert await transfer.manager.get_transfer_context("tx-1") is None
    assert not transfer.redis.published


# --- repeats, races, out-of-order events ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_repeated_delivery_sends_the_command_once(transfer):
    codes = [(await signed(transfer.client, ANSWERED)).status_code for _ in range(4)]
    assert codes == [200] * 4
    transfer.commands.conference.assert_awaited_once()
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("round_", range(25))
async def test_simultaneous_deliveries_have_one_winner(transfer, round_):
    """25 rounds x 8 simultaneous duplicates = 200 requests, one conference each round."""
    responses = await asyncio.gather(
        *(signed(transfer.client, ANSWERED) for _ in range(8))
    )
    assert {r.status_code for r in responses} == {200}
    assert transfer.commands.conference.await_count == 1
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("round_", range(10))
async def test_simultaneous_caller_hangups_have_one_winner(transfer, round_):
    await transfer.manager.store_transfer_context(make_context(conference_id="conf-1"))
    responses = await asyncio.gather(
        *(signed(transfer.client, event("call.hangup")) for _ in range(8))
    )
    assert {r.status_code for r in responses} <= {200, 404}  # 404: context already gone
    assert transfer.commands.hangup.await_count == 1


@pytest.mark.asyncio
async def test_an_answer_after_the_agent_gave_up_builds_no_conference(transfer):
    from api.services.telephony.transfer_event_protocol import (
        TransferEvent,
        TransferEventType,
    )

    await transfer.manager.publish_transfer_event(
        TransferEvent(
            type=TransferEventType.TRANSFER_FAILED,
            transfer_id="tx-1",
            original_call_sid=CALLER_LEG,
            reason="timeout",
        ),
        only_if_pending=True,
    )
    response = await signed(transfer.client, ANSWERED)
    assert response.status_code == 200
    no_commands(transfer)
    assert stored_result(transfer.redis)["type"] == "transfer_failed"


@pytest.mark.asyncio
async def test_a_late_failure_cannot_replace_an_answer(transfer):
    from api.services.telephony.transfer_event_protocol import (
        TransferEvent,
        TransferEventType,
    )

    # An answer recorded while this delivery was in flight (the context has no
    # conference yet, so the hangup takes the pre-answer path).
    await transfer.manager.publish_transfer_event(
        TransferEvent(
            type=TransferEventType.DESTINATION_ANSWERED,
            transfer_id="tx-1",
            original_call_sid=CALLER_LEG,
        )
    )
    response = await signed(transfer.client, HANGUP)
    assert response.status_code == 200
    assert stored_result(transfer.redis)["type"] == "destination_answered"
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_rejected_requests_leave_the_stored_state_alone(transfer):
    await signed(transfer.client, ANSWERED)
    before = dict(transfer.redis.values)
    attempts = [
        post(transfer.client, HANGUP),
        signed(transfer.client, HANGUP, key=OTHER_KEY),
        signed(
            transfer.client, event("call.hangup", call_control_id="x", client_state="")
        ),
    ]
    assert {(await a).status_code for a in attempts} == {404}
    assert transfer.redis.values == before
    assert transfer.commands.hangup.await_count == 0


# --- failures: at most once, never retried ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_conference_is_reported_and_never_retried(transfer):
    transfer.commands.conference.return_value = None
    first = await signed(transfer.client, ANSWERED)
    again = await signed(transfer.client, ANSWERED)
    assert first.status_code == again.status_code == 200
    assert transfer.commands.conference.await_count == 1  # the claim is kept
    result = stored_result(transfer.redis)
    assert result["type"] == "transfer_failed"
    assert result["reason"] == "conference_create_failed"
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_a_timeout_after_the_conference_request_is_not_retried(
    transfer, monkeypatch
):
    """The real create_conference turns a timeout into None: the outcome is unknown."""
    sent = []

    class Session:
        def post(self, *args, **kwargs):
            sent.append(kwargs.get("json"))
            raise ProviderHttpTimeout("telnyx", "action", "read")

    @asynccontextmanager
    async def shared_session(*args, **kwargs):
        yield Session()

    monkeypatch.undo()  # use the real method, with the network replaced
    monkeypatch.setattr(provider_module, "shared_session", shared_session)
    monkeypatch.setattr(
        routes, "get_call_transfer_manager", AsyncMock(return_value=transfer.manager)
    )
    monkeypatch.setattr(
        routes.db_client, "get_workflow_run_by_id", transfer.lookups.run
    )
    monkeypatch.setattr(
        routes.db_client, "get_workflow_by_id", transfer.lookups.workflow
    )
    transfer.lookups.provider.return_value = TelnyxProvider(
        {
            "api_key": API_KEY,
            "connection_id": "conn-1",
            "webhook_public_key": ORG_PUBLIC,
            "from_numbers": ["+15551230002"],
        }
    )
    monkeypatch.setattr(
        routes, "get_telephony_provider_for_run", transfer.lookups.provider
    )
    for _ in range(3):
        assert (await signed(transfer.client, ANSWERED)).status_code == 200
    assert len(sent) == 1
    assert stored_result(transfer.redis)["reason"] == "conference_create_failed"


@pytest.mark.asyncio
async def test_a_failed_hangup_command_is_not_repeated(transfer):
    await transfer.manager.store_transfer_context(make_context(conference_id="conf-1"))
    transfer.commands.hangup.return_value = False
    assert (await signed(transfer.client, event("call.hangup"))).status_code == 200
    # the transfer is over either way; a repeat finds nothing to act on
    assert (await signed(transfer.client, event("call.hangup"))).status_code == 404
    assert transfer.commands.hangup.await_count == 1


@pytest.mark.asyncio
async def test_an_error_while_hanging_up_is_not_retried_by_a_redelivery(transfer):
    await transfer.manager.store_transfer_context(make_context(conference_id="conf-1"))
    transfer.commands.hangup.side_effect = RuntimeError("provider exploded")
    assert (await signed(transfer.client, event("call.hangup"))).status_code == 500
    again = await signed(transfer.client, event("call.hangup"))
    assert again.status_code == 200  # claimed already: acknowledged, not repeated
    assert transfer.commands.hangup.await_count == 1


# --- dialing and logging ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_dial_carries_the_marker_and_logs_no_full_number(monkeypatch):
    captured = {}

    class Response:
        status = 200

        async def text(self):
            return json.dumps({"data": {"call_control_id": DESTINATION_LEG}})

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
    provider = TelnyxProvider(
        {
            "api_key": API_KEY,
            "connection_id": "conn-1",
            "webhook_public_key": ORG_PUBLIC,
            "from_numbers": ["+15551230002"],
        }
    )
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        await provider.transfer_call(DESTINATION_NUMBER, "tx-1", "transfer-caller")
    finally:
        logger.remove(sink)
    payload = captured["payload"]
    assert payload["client_state"] == transfer_client_state("tx-1")
    assert payload["webhook_url"].endswith("/telnyx/transfer-result/tx-1")
    text = "".join(str(line) for line in lines)
    assert DESTINATION_NUMBER not in text
    assert "+15551230002" not in text
    assert API_KEY not in text


@pytest.mark.asyncio
async def test_logs_never_carry_the_payload_or_secrets(transfer):
    body = event(
        "call.answered",
        **{"from": "+15551230002", "secret_field": "PAYLOAD-SENTINEL"},
    )
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        await post(transfer.client, body)  # rejected
        await signed(transfer.client, body, key=OTHER_KEY)  # rejected
        await signed(transfer.client, body)  # accepted
        await signed(transfer.client, event("call.hangup", hangup_cause="busy"))
    finally:
        logger.remove(sink)
    text = "".join(str(line) for line in lines)
    for sentinel in (
        "PAYLOAD-SENTINEL",
        DESTINATION_NUMBER,
        "+15551230002",
        API_KEY,
        ORG_PUBLIC,
        sign(body)["telnyx-signature-ed25519"][:20],
        transfer_client_state("tx-1"),
    ):
        assert sentinel not in text, sentinel
    assert "event_type=call.answered" in text  # still diagnosable


# --- the same guarantees against a real Redis ----------------------------------------------------------


@pytest.mark.asyncio
async def test_real_redis_simultaneous_answers_send_the_conference_command_once(live):
    """Atomicity comes from Redis SET NX, so check it there: 5 rounds x 20 duplicates."""
    redis = await live.manager._get_redis()
    body = event("call.answered", transfer_id=live.transfer_id)
    path = f"/api/v1/telephony/telnyx/transfer-result/{live.transfer_id}"
    for _ in range(5):
        # a fresh transfer each round: same id, nothing claimed or decided yet
        await redis.delete(
            *[key async for key in redis.scan_iter(f"*{live.transfer_id}*")]
        )
        await live.manager.store_transfer_context(
            make_context(transfer_id=live.transfer_id)
        )
        live.commands.conference.reset_mock()
        responses = await asyncio.gather(
            *(post(live.client, body, sign(body), path) for _ in range(20))
        )
        assert {r.status_code for r in responses} == {200}
        assert live.commands.conference.await_count == 1
