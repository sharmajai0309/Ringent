"""The Telnyx call-events token: bounded lifetime, bound to one run, one of two checks.

Before, the token was an HMAC of the run id alone and never expired. It now carries
an expiry long enough to outlast a call and the late events and retries that follow
it. These tests pin that lifetime, what is rejected, and that a legitimate repeated
event is still accepted: the token is not single-use, because Telnyx sends every
event for a call to one URL.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from api import constants
from api.schemas.workflow_configurations import MAX_CALL_DURATION_SECONDS
from api.services.telephony import ws_auth
from api.services.telephony.providers.telnyx.provider import TelnyxProvider
from api.services.telephony.providers.telnyx.routes import handle_telnyx_events

SECRET = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
T0 = 1_800_000_000.0
TTL = ws_auth.EVENTS_TOKEN_TTL_SECONDS


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", SECRET)


# --- the token itself ------------------------------------------------------------------


def test_a_token_is_an_expiry_and_a_mac_bound_to_the_run():
    token = ws_auth.mint_events_token(42, now=T0)
    expiry, dot, mac = token.partition(".")
    assert dot and expiry == str(int(T0) + TTL) and len(mac) == 64
    assert ws_auth.verify_events_token(42, token, now=T0)
    assert not ws_auth.verify_events_token(43, token, now=T0)  # another run


def test_the_lifetime_outlasts_the_longest_call_with_room_for_late_events():
    # a call can last MAX_CALL_DURATION_SECONDS; allow ringing before it and the
    # recording / hangup events and retries after it, twice over
    assert TTL >= 2 * (MAX_CALL_DURATION_SECONDS + 600)
    assert TTL <= 6 * 60 * 60  # and it is still bounded


def test_events_for_one_call_keep_working_throughout_the_call_and_after():
    token = ws_auth.mint_events_token(42, now=T0)
    for elapsed in (
        0,
        30,
        600,
        MAX_CALL_DURATION_SECONDS,
        MAX_CALL_DURATION_SECONDS + 900,
        3600,
    ):
        assert ws_auth.verify_events_token(42, token, now=T0 + elapsed), elapsed


def test_the_token_stops_working_after_its_lifetime():
    token = ws_auth.mint_events_token(42, now=T0)
    assert ws_auth.verify_events_token(42, token, now=T0 + TTL)  # the last second
    assert not ws_auth.verify_events_token(42, token, now=T0 + TTL + 1)
    assert not ws_auth.verify_events_token(42, token, now=T0 + 10 * TTL)


def test_a_token_cannot_be_given_a_longer_life_by_editing_its_expiry():
    token = ws_auth.mint_events_token(42, now=T0)
    _, _, mac = token.partition(".")
    assert not ws_auth.verify_events_token(42, f"{int(T0) + TTL + 3600}.{mac}", now=T0)
    # a token minted for a distant expiry is refused even with a correct MAC
    far = ws_auth.mint_events_token(42, now=T0 + 5 * TTL)
    assert not ws_auth.verify_events_token(42, far, now=T0)


def test_a_wrong_secret_or_a_rotated_secret_invalidates_tokens(monkeypatch):
    token = ws_auth.mint_events_token(42, now=T0)
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", "another-secret-" * 4)
    assert not ws_auth.verify_events_token(42, token, now=T0)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "",
        "x",
        "1",
        ".",
        "1.",
        ".abc",
        "abc.def",
        "-5." + "a" * 64,
        "1e9." + "a" * 64,
        "９９." + "a" * 64,
        "9" * 40 + "." + "a" * 64,
        "1800007200." + "A" * 64,
        "1800007200." + "a" * 63,
        "1800007200." + "a" * 65,
        "z" * 5000,
        "1800007200.é" + "a" * 63,
    ],
)
def test_malformed_tokens_are_refused_and_never_raise(bad):
    assert ws_auth.verify_events_token(42, bad, now=T0) is False


def test_the_earlier_non_expiring_form_is_refused():
    import hashlib
    import hmac

    legacy = hmac.new(SECRET.encode(), b"telnyx-events:42", hashlib.sha256).hexdigest()
    assert len(legacy) == 64
    assert not ws_auth.verify_events_token(42, legacy, now=T0)


def test_events_and_media_tokens_cannot_stand_in_for_each_other():
    events = ws_auth.mint_events_token(42, now=T0)
    media = ws_auth.mint_ws_token(7, 3, 42, now=T0)
    assert not ws_auth.verify_events_token(42, media, now=T0)
    assert not ws_auth.verify_ws_token(7, 3, 42, events, now=T0)


def test_nothing_is_minted_or_accepted_without_a_secret(monkeypatch):
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", None)
    assert ws_auth.mint_events_token(42, now=T0) is None
    assert not ws_auth.verify_events_token(42, f"{int(T0) + TTL}." + "a" * 64, now=T0)


# --- on the route ------------------------------------------------------------------------


def _body() -> str:
    return json.dumps(
        {
            "data": {
                "record_type": "event",
                "event_type": "call.hangup",
                "payload": {
                    "call_control_id": "cc-1",
                    "hangup_cause": "normal_clearing",
                },
            }
        },
        separators=(",", ":"),
    )


def _request(query: bytes) -> Request:
    body = _body()

    async def receive():
        return {"type": "http.request", "body": body.encode(), "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/telephony/telnyx/events/123",
            "headers": [(b"content-type", b"application/json")],
            "query_string": query,
        },
        receive,
    )


async def post(token: str | None, *, signature_valid: bool = True, run_id: int = 123):
    """One delivery to the events route. Returns (exception, db, status_processor)."""
    provider = TelnyxProvider(
        {"api_key": "k", "connection_id": "c", "from_numbers": ["+15551230001"]}
    )
    db = MagicMock()
    db.get_workflow_run_by_id = AsyncMock(return_value=SimpleNamespace(workflow_id=7))
    db.get_workflow_by_id = AsyncMock(return_value=SimpleNamespace(organization_id=11))
    query = f"token={token}".encode() if token is not None else b""
    with (
        patch("api.services.telephony.providers.telnyx.routes.db_client", db),
        patch(
            "api.services.telephony.providers.telnyx.routes.get_telephony_provider_for_run",
            new_callable=AsyncMock,
            return_value=provider,
        ),
        patch.object(
            provider,
            "verify_inbound_signature",
            new_callable=AsyncMock,
            return_value=signature_valid,
        ),
        patch(
            "api.services.telephony.providers.telnyx.routes._process_status_update",
            new_callable=AsyncMock,
        ) as process,
    ):
        exc = None
        try:
            await handle_telnyx_events(_request(query), workflow_run_id=run_id)
        except HTTPException as raised:
            exc = raised
    return exc, db, process


async def test_a_valid_token_with_a_valid_signature_is_processed():
    exc, db, process = await post(ws_auth.mint_events_token(123))
    assert exc is None
    process.assert_awaited_once()


async def test_a_repeated_delivery_is_accepted_each_time_the_token_is_not_single_use():
    token = ws_auth.mint_events_token(123)
    for _ in range(3):  # a retry of the same event, or the next event of the same call
        exc, db, process = await post(token)
        assert exc is None
        process.assert_awaited_once()


@pytest.mark.parametrize(
    "case", ["expired", "other_run", "legacy", "media", "tampered", "missing"]
)
async def test_an_unusable_token_is_refused_before_any_lookup_and_nothing_is_processed(
    case, monkeypatch
):
    if case == "expired":
        token = ws_auth.mint_events_token(123, now=T0)
        monkeypatch.setattr(ws_auth.time, "time", lambda: T0 + TTL + 5)
    elif case == "other_run":
        token = ws_auth.mint_events_token(124)
    elif case == "legacy":
        import hashlib
        import hmac

        token = hmac.new(
            SECRET.encode(), b"telnyx-events:123", hashlib.sha256
        ).hexdigest()
    elif case == "media":
        token = ws_auth.mint_ws_token(7, 3, 123)
    elif case == "tampered":
        good = ws_auth.mint_events_token(123)
        token = good[:-1] + ("0" if good[-1] != "0" else "1")
    else:
        token = None
    exc, db, process = await post(token)
    assert (
        exc is not None
        and exc.status_code == 404
        and exc.detail == "Workflow run not found"
    )
    db.get_workflow_run_by_id.assert_not_awaited()  # constant work on the reject path
    process.assert_not_awaited()


async def test_a_valid_token_is_not_enough_without_telnyxs_signature():
    exc, db, process = await post(ws_auth.mint_events_token(123), signature_valid=False)
    db.get_workflow_run_by_id.assert_awaited_once()  # it passed the first check
    assert exc is not None and exc.status_code == 404  # and stopped at the second
    process.assert_not_awaited()


async def test_the_rejection_log_never_contains_the_token(caplog):
    from loguru import logger

    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level="DEBUG")
    token = ws_auth.mint_events_token(124)  # a token for another run
    try:
        await post(token)
    finally:
        logger.remove(sink)
    text = "".join(lines)
    assert token not in text and token.split(".")[1] not in text
    assert "token_present=True" in text


# --- the URLs the provider hands to Telnyx ---------------------------------------------------


async def test_both_url_builders_embed_a_token_in_the_new_form():
    provider = TelnyxProvider(
        {"api_key": "k", "connection_id": "c", "from_numbers": ["+15551230001"]}
    )
    sent = {}

    async def answer(self, **kwargs):
        sent.update(kwargs)

    with (
        patch.object(TelnyxProvider, "answer_and_stream", answer),
    ):
        await provider.start_inbound_stream(
            websocket_url="wss://x/ws",
            workflow_run_id=321,
            normalized_data=SimpleNamespace(call_id="cc-1"),
            backend_endpoint="https://api.test",
        )
    url = sent["webhook_url"]
    assert url.startswith("https://api.test/api/v1/telephony/telnyx/events/321?token=")
    token = url.split("token=", 1)[1]
    expiry, _, mac = token.partition(".")
    assert expiry.isdigit() and len(mac) == 64
    assert ws_auth.verify_events_token(321, token)
