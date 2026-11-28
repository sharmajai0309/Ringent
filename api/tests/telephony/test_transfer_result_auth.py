"""The Twilio transfer status callback must be signed, scoped to its transfer and idempotent.

``POST /api/v1/telephony/transfer-result/{transfer_id}`` is the StatusCallback Twilio calls
for the destination leg of a plain (no introduction) transfer. Whatever it publishes decides
what the waiting agent does to a live call, so it only acts on a request that carries the
owning organization's Twilio signature. Everything here is local: in-memory Redis, fake
workflow lookups, a made-up Twilio auth token, no network.
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from loguru import logger
from twilio.request_validator import RequestValidator

from api.routes import telephony as telephony_routes
from api.services.telephony.call_transfer_manager import CallTransferManager
from api.services.telephony.providers.twilio import routes as twilio_routes
from api.services.telephony.providers.twilio.provider import TwilioProvider
from api.services.telephony.transfer_event_protocol import (
    TransferContext,
    TransferEvent,
    TransferEventType,
)

PATH = "/api/v1/telephony/transfer-result/tx-1"
SECRET = "test-secret"
ANSWERED = {"CallSid": "CA-destination", "CallStatus": "in-progress"}
FAILED = {"CallSid": "CA-destination", "CallStatus": "no-answer"}


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.published = []

    async def setex(self, key, ttl, value):
        self.values[key] = value

    async def get(self, key):
        return self.values.get(key)

    async def delete(self, *keys):
        for key in keys:
            self.values.pop(key, None)

    async def publish(self, channel, data):
        self.published.append((channel, json.loads(data)))

    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True


def make_context(**changes) -> TransferContext:
    values = dict(
        transfer_id="tx-1",
        call_sid="CA-destination",
        target_number="+15555550123",
        tool_uuid="tool-1",
        original_call_sid="CA-caller",
        conference_name="transfer-CA-caller",
        initiated_at=0,
        workflow_run_id=42,
    )
    values.update(changes)
    return TransferContext(**values)


@pytest.fixture
async def transfer(monkeypatch):
    redis = MemoryRedis()
    manager = CallTransferManager(redis_client=redis)
    await manager.store_transfer_context(make_context())
    provider = TwilioProvider(
        {
            "account_sid": "AC-test",
            "auth_token": SECRET,
            "from_numbers": ["+15555550111"],
        }
    )
    lookups = SimpleNamespace(
        run=AsyncMock(return_value=SimpleNamespace(workflow_id=3)),
        workflow=AsyncMock(return_value=SimpleNamespace(organization_id=7)),
        provider=AsyncMock(return_value=provider),
    )
    monkeypatch.setattr(
        twilio_routes, "get_call_transfer_manager", AsyncMock(return_value=manager)
    )
    monkeypatch.setattr(twilio_routes.db_client, "get_workflow_run_by_id", lookups.run)
    monkeypatch.setattr(twilio_routes.db_client, "get_workflow_by_id", lookups.workflow)
    monkeypatch.setattr(
        twilio_routes, "get_telephony_provider_for_run", lookups.provider
    )
    app = FastAPI()
    app.include_router(telephony_routes.router, prefix="/api/v1")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://api.example.com"
    ) as client:
        yield SimpleNamespace(
            client=client, manager=manager, redis=redis, lookups=lookups
        )


async def post(client, data, *, secret=SECRET, signed=True, signature=None):
    headers = {}
    if signature is not None:
        headers["X-Twilio-Signature"] = signature
    elif signed:
        headers["X-Twilio-Signature"] = RequestValidator(secret).compute_signature(
            "https://api.example.com" + PATH, data
        )
    return await client.post(PATH, data=data, headers=headers)


def stored_result(redis):
    raw = redis.values.get("transfer:result:tx-1")
    return json.loads(raw) if raw else None


# --- who may call it ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_request_without_a_signature_changes_nothing(transfer):
    response = await post(transfer.client, ANSWERED, signed=False)
    assert response.status_code == 401
    assert not transfer.redis.published
    assert stored_result(transfer.redis) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("signature", ["", "garbage", "A" * 28, "=" * 28, "x" * 5000])
async def test_a_malformed_signature_is_rejected(transfer, signature):
    response = await post(transfer.client, ANSWERED, signature=signature)
    assert response.status_code == 401
    assert not transfer.redis.published
    assert stored_result(transfer.redis) is None


@pytest.mark.asyncio
async def test_another_organizations_signature_is_rejected(transfer):
    response = await post(transfer.client, ANSWERED, secret="another-org-secret")
    assert response.status_code == 401
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_a_signature_made_for_a_different_transfer_is_rejected(transfer):
    other = RequestValidator(SECRET).compute_signature(
        "https://api.example.com/api/v1/telephony/transfer-result/tx-2", ANSWERED
    )
    response = await post(transfer.client, ANSWERED, signature=other)
    assert response.status_code == 401
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_a_signed_body_cannot_be_edited_to_change_the_outcome(transfer):
    signed_for_failure = RequestValidator(SECRET).compute_signature(
        "https://api.example.com" + PATH, FAILED
    )
    response = await post(transfer.client, ANSWERED, signature=signed_for_failure)
    assert response.status_code == 401
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_the_organization_comes_from_the_stored_transfer_not_the_request(
    transfer,
):
    forged = {**ANSWERED, "AccountSid": "AC-attacker", "OrganizationId": "999"}
    response = await post(transfer.client, forged)
    assert response.status_code == 200
    transfer.lookups.run.assert_awaited_once_with(
        42
    )  # the run recorded with the transfer
    assert transfer.lookups.provider.call_args.args[1] == 7  # its agent's organization


@pytest.mark.asyncio
async def test_a_provider_that_is_not_twilio_cannot_authenticate_it(transfer):
    transfer.lookups.provider.return_value = SimpleNamespace(
        PROVIDER_NAME="telnyx", verify_inbound_signature=AsyncMock(return_value=True)
    )
    response = await post(transfer.client, ANSWERED, signed=False)
    assert response.status_code == 401
    assert not transfer.redis.published


# --- which transfer it may touch --------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_unknown_or_expired_transfer_is_not_found_and_publishes_nothing(
    transfer,
):
    await transfer.manager.remove_transfer_context("tx-1")
    response = await post(transfer.client, ANSWERED)
    assert response.status_code == 404
    assert not transfer.redis.published
    transfer.lookups.provider.assert_not_awaited()  # nothing is looked up for an id nobody holds


@pytest.mark.asyncio
async def test_a_transfer_whose_run_is_gone_is_not_found(transfer):
    transfer.lookups.run.return_value = None
    response = await post(transfer.client, ANSWERED)
    assert response.status_code == 404
    assert not transfer.redis.published


@pytest.mark.asyncio
@pytest.mark.parametrize("call_sid", ["CA-someone-else", "CA-caller"])
async def test_only_the_destination_leg_can_report_the_outcome(transfer, call_sid):
    response = await post(
        transfer.client, {"CallSid": call_sid, "CallStatus": "in-progress"}
    )
    assert response.status_code == 403
    assert not transfer.redis.published
    assert stored_result(transfer.redis) is None


@pytest.mark.asyncio
async def test_a_transfer_that_uses_introduction_callbacks_cannot_finish_here(transfer):
    await transfer.manager.store_transfer_context(
        make_context(introduction_audio_url="https://example.com/clip?token=x")
    )
    response = await post(transfer.client, ANSWERED)
    assert response.status_code == 404
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_the_first_callback_may_arrive_before_the_call_sid_is_recorded(transfer):
    await transfer.manager.store_transfer_context(make_context(call_sid=None))
    response = await post(transfer.client, ANSWERED)  # still signed by the owner
    assert response.status_code == 200
    assert stored_result(transfer.redis)["type"] == "destination_answered"


# --- what a valid callback does ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_valid_answer_publishes_one_answered_event_from_the_stored_record(
    transfer,
):
    response = await post(transfer.client, ANSWERED)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"  # the response contract is unchanged
    assert body["result"]["action"] == "destination_answered"
    assert body["result"]["conference_id"] == "transfer-CA-caller"
    event = stored_result(transfer.redis)
    assert event["type"] == "destination_answered"
    assert event["transfer_call_sid"] == "CA-destination"
    assert event["original_call_sid"] == "CA-caller"
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,reason",
    [("no-answer", "no_answer"), ("busy", "busy"), ("failed", "call_failed")],
)
async def test_a_valid_failure_publishes_a_failed_event(transfer, status, reason):
    response = await post(
        transfer.client, {"CallSid": "CA-destination", "CallStatus": status}
    )
    assert response.status_code == 200
    assert response.json()["result"]["reason"] == reason
    assert stored_result(transfer.redis)["type"] == "transfer_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["queued", "initiated", "ringing", "completed", ""])
async def test_intermediate_statuses_publish_nothing(transfer, status):
    response = await post(
        transfer.client, {"CallSid": "CA-destination", "CallStatus": status}
    )
    assert response.status_code == 200
    assert response.json() == {"status": "pending"}
    assert not transfer.redis.published


@pytest.mark.asyncio
async def test_a_waiting_agent_that_subscribes_late_still_gets_the_answer(transfer):
    await post(transfer.client, ANSWERED)
    event = await transfer.manager.get_transfer_result("tx-1")
    assert event.type == TransferEventType.DESTINATION_ANSWERED


# --- repeats, races and attempts to rewrite the outcome ---------------------------------------------


@pytest.mark.asyncio
async def test_a_repeated_answer_is_accepted_but_published_once(transfer):
    codes = [(await post(transfer.client, ANSWERED)).status_code for _ in range(3)]
    assert codes == [200, 200, 200]
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_simultaneous_duplicates_are_published_once(transfer):
    responses = await asyncio.gather(
        *(post(transfer.client, ANSWERED) for _ in range(8))
    )
    assert {r.status_code for r in responses} == {200}
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_a_late_signed_failure_cannot_undo_an_answer(transfer):
    await post(transfer.client, ANSWERED)
    response = await post(transfer.client, FAILED)
    assert response.status_code == 200
    assert stored_result(transfer.redis)["type"] == "destination_answered"
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_a_repeated_failure_is_published_once(transfer):
    for _ in range(3):
        await post(transfer.client, FAILED)
    assert len(transfer.redis.published) == 1


@pytest.mark.asyncio
async def test_an_outcome_the_agent_already_decided_is_not_replaced(transfer):
    await transfer.manager.publish_transfer_event(
        TransferEvent(
            type=TransferEventType.TRANSFER_FAILED,
            transfer_id="tx-1",
            original_call_sid="CA-caller",
            reason="timeout",
        ),
        only_if_pending=True,
    )
    await post(transfer.client, ANSWERED)
    assert stored_result(transfer.redis)["type"] == "transfer_failed"
    assert len(transfer.redis.published) == 1  # only the agent's own timeout


@pytest.mark.asyncio
async def test_rejected_requests_never_touch_the_stored_outcome(transfer):
    await post(transfer.client, FAILED)
    before = dict(transfer.redis.values)
    attempts = [
        post(transfer.client, ANSWERED, signed=False),
        post(transfer.client, ANSWERED, secret="wrong"),
        post(transfer.client, {"CallSid": "CA-x", "CallStatus": "in-progress"}),
    ]
    assert [(await a).status_code for a in attempts] == [401, 401, 403]
    assert transfer.redis.values == before
    assert len(transfer.redis.published) == 1


# --- nothing beyond the transfer event ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_callback_touches_only_transfer_keys_and_no_database_write(transfer):
    """Billing, quota, webhooks and background jobs are not reachable from this handler."""
    for data in (ANSWERED, ANSWERED, FAILED):
        await post(transfer.client, data)
    assert {key.split(":")[0] for key in transfer.redis.values} == {"transfer"}
    # the only database access is the two read-only lookups that find the organization
    transfer.lookups.run.assert_awaited()
    transfer.lookups.workflow.assert_awaited()


# --- logs ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rejections_log_neither_the_signature_nor_the_body(transfer):
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        await post(transfer.client, ANSWERED, signature="SIGNATURE-SENTINEL")
        await post(transfer.client, {**ANSWERED, "To": "+15555550199"}, signed=False)
    finally:
        logger.remove(sink)
    text = "".join(str(line) for line in lines)
    assert "SIGNATURE-SENTINEL" not in text
    assert "+15555550199" not in text
    assert SECRET not in text
