# ruff: noqa: F401, F811  (fixtures imported from a sibling test module are used by name)
"""A redelivered inbound webhook must not start a second call.

Goes through the real ``/inbound/run`` dispatcher and the real database. Only the
signature check, the stream hand-over and the Redis slot calls are replaced, and
the slot calls are counted. Concurrent requests share the test transaction, so DB
operations take turns here; the contest for the unique key between real
connections is proven in ``test_inbound_idempotency_db.py``.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import Response
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import text

from api import constants
from api.routes import telephony as telephony_routes
from api.services.call_concurrency import CallConcurrencyLimitError
from api.services.observability import active_calls, metrics, voice_metrics
from api.services.telephony import inbound_idempotency
from api.services.telephony.providers.plivo.provider import PlivoProvider
from api.services.telephony.providers.telnyx.provider import TelnyxProvider
from api.tests.telephony.test_inbound_dispatch_business import (
    AUTH_ID,
    HEADERS,
    _agent,
    _number,
    fake_edges,
)
from api.tests.test_smb_agent import _make_user


@pytest.fixture
async def serialized_db(db_session):
    """Let concurrent requests take turns on the one shared test connection."""
    lock = asyncio.Lock()
    inner = db_session.async_session

    class Turn:
        def __init__(self):
            self._cm = inner()

        async def __aenter__(self):
            await lock.acquire()
            return await self._cm.__aenter__()

        async def __aexit__(self, *exc):
            try:
                return await self._cm.__aexit__(*exc)
            finally:
                lock.release()

    # Restored here, not through monkeypatch: that fixture is torn down after
    # db_session and would put the closed test session back on the shared client.
    db_session.async_session = lambda: Turn()
    yield db_session
    db_session.async_session = inner


@pytest.fixture
def slots(monkeypatch):
    """Count slot calls; each call returns its own slot object."""
    seen = SimpleNamespace(acquired=0, released=0, bound=0, hold=None, error=None)

    async def acquire(*a, **k):
        seen.acquired += 1
        if seen.hold is not None:
            await seen.hold.wait()
        if seen.error is not None:
            raise seen.error
        return f"slot-{seen.acquired}"

    async def bind(*a, **k):
        seen.bound += 1

    async def release(*a, **k):
        seen.released += 1

    for name, fn in (
        ("acquire_org_slot", acquire),
        ("bind_workflow_run", bind),
        ("release_slot", release),
        ("release_workflow_run_slot", release),
    ):
        monkeypatch.setattr(telephony_routes.call_concurrency, name, fn)
    return seen


@pytest.fixture
def quota(monkeypatch):
    seen = SimpleNamespace(calls=0, allow=True)

    async def authorize(**kwargs):
        seen.calls += 1
        return SimpleNamespace(has_quota=seen.allow, error_message="no minutes left")

    monkeypatch.setattr(telephony_routes, "authorize_workflow_run_start", authorize)
    return seen


@pytest.fixture
def runtime(monkeypatch):
    metrics.stop()
    monkeypatch.setattr(active_calls, "_active_run_ids", set())
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", True)
    metrics.start()
    yield metrics.get_runtime()
    metrics.stop()


@pytest.fixture(autouse=True)
def quick_waits(monkeypatch):
    monkeypatch.setattr(constants, "INBOUND_DUPLICATE_WAIT_SECONDS", 0.4)


async def hook(client, call_uuid="uuid-1", to="+918012345678", caller="+919999911111"):
    return await client.post(
        "/api/v1/telephony/inbound/run",
        data={
            "CallUUID": call_uuid,
            "From": caller,
            "To": to,
            "Direction": "inbound",
            "AuthID": AUTH_ID,
        },
        headers=HEADERS,
    )


def run_of(response) -> int:
    assert response.text.startswith("STREAM run="), response.text
    return int(response.text.removeprefix("STREAM run="))


async def count(db, sql, **params):
    async with db.async_session() as session:
        return (await session.execute(text(sql), params)).scalar_one()


async def runs_for(db, workflow_id):
    return await count(
        db, "SELECT count(*) FROM workflow_runs WHERE workflow_id=:w", w=workflow_id
    )


async def claims_for(db, workflow_id):
    return await count(
        db,
        "SELECT count(*) FROM inbound_call_claims WHERE workflow_id=:w",
        w=workflow_id,
    )


async def a_number(db, test_client_factory_user_key):
    user = await _make_user(db, test_client_factory_user_key)
    workflow_id = await _agent(db, user)
    await _number(db, user, workflow_id=workflow_id)
    return user, workflow_id


def outcome(runtime, name):
    return sum(
        s.value
        for family in text_string_to_metric_families(runtime.render().decode())
        for s in family.samples
        if s.name == "ringent_inbound_idempotency_total"
        and s.labels.get("outcome") == name
    )


# --- the happy path and the duplicate -------------------------------------------------


async def test_the_first_delivery_makes_one_run_one_slot_one_claim(
    test_client_factory, db_session, fake_edges, slots, quota
):
    user, workflow_id = await a_number(db_session, "idem_first")
    async with test_client_factory(user) as client:
        response = await hook(client)

    run_of(response)
    assert (slots.acquired, slots.bound, quota.calls) == (1, 1, 1)
    assert await runs_for(db_session, workflow_id) == 1
    assert await claims_for(db_session, workflow_id) == 1


async def test_a_redelivery_gets_the_same_run_with_fresh_instructions_and_allocates_nothing(
    test_client_factory, db_session, fake_edges, slots, quota
):
    user, workflow_id = await a_number(db_session, "idem_seq")
    async with test_client_factory(user) as client:
        first = await hook(client)
        again = await hook(client)
        third = await hook(client)

    assert run_of(first) == run_of(again) == run_of(third)
    assert fake_edges == [run_of(first)] * 3  # instructions were rebuilt each time
    assert (slots.acquired, slots.bound, quota.calls) == (1, 1, 1)
    assert await runs_for(db_session, workflow_id) == 1


async def test_a_replayed_response_carries_a_freshly_signed_media_url(
    test_client_factory, db_session, slots, quota, monkeypatch
):
    urls = []

    async def stream(self, *, websocket_url, workflow_run_id, **k):
        urls.append(websocket_url)
        return Response(
            content=f"STREAM run={workflow_run_id}", media_type="application/xml"
        )

    async def valid(self, *a, **k):
        return True

    monkeypatch.setattr(PlivoProvider, "verify_inbound_signature", valid)
    monkeypatch.setattr(PlivoProvider, "start_inbound_stream", stream)
    from api.services.telephony import ws_auth

    real_mint = ws_auth.mint_ws_token
    minted = []

    def later_each_time(wf, org, run, *, now=None):
        minted.append(run)
        return real_mint(wf, org, run, now=1_800_000_000.0 + 100 * len(minted))

    monkeypatch.setattr(ws_auth, "mint_ws_token", later_each_time)
    monkeypatch.setattr(
        constants,
        "TELEPHONY_WS_TOKEN_SECRET",
        "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    )

    user, _ = await a_number(db_session, "idem_fresh")
    async with test_client_factory(user) as client:
        await hook(client)
        await hook(client)

    assert len(urls) == 2 and urls[0] != urls[1]  # a new expiry, not the stored URL
    assert urls[0].rsplit("/", 1)[0] == urls[1].rsplit("/", 1)[0]  # same run


async def test_many_concurrent_identical_webhooks_make_exactly_one_run(
    test_client_factory, serialized_db, fake_edges, slots, quota, runtime
):
    user, workflow_id = await a_number(serialized_db, "idem_many")
    async with test_client_factory(user) as client:
        responses = await asyncio.gather(*(hook(client) for _ in range(24)))

    assert len({run_of(r) for r in responses}) == 1
    assert (slots.acquired, slots.bound, quota.calls) == (1, 1, 1)
    assert await runs_for(serialized_db, workflow_id) == 1
    assert await claims_for(serialized_db, workflow_id) == 1
    assert outcome(runtime, "first") == 1
    assert outcome(runtime, "duplicate_replayed") == 23


async def test_different_calls_from_one_caller_are_different_calls(
    test_client_factory, db_session, fake_edges, slots, quota
):
    user, workflow_id = await a_number(db_session, "idem_two")
    async with test_client_factory(user) as client:
        one = await hook(client, call_uuid="A-1")
        two = await hook(client, call_uuid="A-2")

    assert run_of(one) != run_of(two)
    assert slots.acquired == 2 and quota.calls == 2
    assert await runs_for(db_session, workflow_id) == 2


# --- no usable id ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad", ["", "   ", "has space", "x" * 300, "bad\nid", "a;drop"]
)
async def test_a_call_without_a_usable_id_proceeds_undeduplicated_and_is_counted(
    test_client_factory, db_session, fake_edges, slots, quota, runtime, bad
):
    user, workflow_id = await a_number(db_session, "idem_noid")
    async with test_client_factory(user) as client:
        one = await hook(client, call_uuid=bad)
        two = await hook(client, call_uuid=bad)

    # it works as it always did; the missing protection is visible, not silent
    assert run_of(one) != run_of(two)
    assert await claims_for(db_session, workflow_id) == 0
    assert outcome(runtime, "no_identity") == 2


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("CA123", "CA123"),
        ("  CA123  ", "CA123"),
        ("v3:AgAAAAN8-abc_DEF==", "v3:AgAAAAN8-abc_DEF=="),
        (
            "0b2c1a3e-6f4d-4e7a-9c0a-1d2e3f4a5b6c",
            "0b2c1a3e-6f4d-4e7a-9c0a-1d2e3f4a5b6c",
        ),
        (None, None),
        ("", None),
        ("a b", None),
        ("é", None),
        ("x" * 201, None),
    ],
)
def test_the_call_id_is_normalized_but_never_guessed(raw, expected):
    assert inbound_idempotency.normalize_call_id(raw) == expected


# --- refusing a forged request ----------------------------------------------------------------------


async def test_a_request_with_a_bad_signature_claims_and_creates_nothing(
    test_client_factory, db_session, fake_edges, slots, quota, monkeypatch
):
    async def invalid(self, *a, **k):
        return False

    monkeypatch.setattr(PlivoProvider, "verify_inbound_signature", invalid)
    user, workflow_id = await a_number(db_session, "idem_sig")
    async with test_client_factory(user) as client:
        response = await hook(client, call_uuid="forged-1")

    assert "STREAM" not in response.text
    assert await claims_for(db_session, workflow_id) == 0
    assert await runs_for(db_session, workflow_id) == 0
    assert slots.acquired == 0 and quota.calls == 0


async def test_a_forged_request_cannot_use_up_a_real_calls_identity(
    test_client_factory, db_session, fake_edges, slots, quota, monkeypatch
):
    user, workflow_id = await a_number(db_session, "idem_forge")
    async with test_client_factory(user) as client:
        calls = {"n": 0}

        async def only_the_second_is_real(self, *a, **k):
            calls["n"] += 1
            return calls["n"] == 2

        monkeypatch.setattr(
            PlivoProvider, "verify_inbound_signature", only_the_second_is_real
        )
        forged = await hook(client, call_uuid="CALL-X")
        real = await hook(client, call_uuid="CALL-X")

    assert "STREAM" not in forged.text
    run_of(real)  # the genuine delivery still started the call


# --- the first request is still working ---------------------------------------------------------------


async def test_a_duplicate_while_the_first_is_still_working_is_told_to_try_again(
    test_client_factory, serialized_db, fake_edges, slots, quota, runtime
):
    slots.hold = asyncio.Event()
    user, workflow_id = await a_number(serialized_db, "idem_busy")
    async with test_client_factory(user) as client:
        first = asyncio.create_task(hook(client))
        while slots.acquired < 1:
            await asyncio.sleep(0.02)

        duplicate = await hook(client)  # the first is parked inside the slot call
        assert duplicate.status_code == 503
        assert duplicate.headers["retry-after"] == "1"
        assert slots.acquired == 1  # the duplicate did not take a second slot
        assert await runs_for(serialized_db, workflow_id) == 0

        slots.hold.set()
        original = await first
        later = await hook(client)  # now the call exists: it is simply replayed

    assert run_of(original) == run_of(later)
    assert await runs_for(serialized_db, workflow_id) == 1
    assert outcome(runtime, "duplicate_processing") == 1


async def test_a_duplicate_that_waits_long_enough_gets_the_real_answer(
    test_client_factory, serialized_db, fake_edges, slots, quota, monkeypatch
):
    monkeypatch.setattr(constants, "INBOUND_DUPLICATE_WAIT_SECONDS", 5.0)
    slots.hold = asyncio.Event()
    user, _ = await a_number(serialized_db, "idem_wait")
    async with test_client_factory(user) as client:
        first = asyncio.create_task(hook(client))
        while slots.acquired < 1:
            await asyncio.sleep(0.02)
        second = asyncio.create_task(hook(client))
        await asyncio.sleep(0.3)
        slots.hold.set()
        one, two = await asyncio.gather(first, second)

    assert run_of(one) == run_of(two)


# --- the first request died --------------------------------------------------------------------------------


async def test_a_claim_whose_owner_died_is_recovered_after_its_lease_without_a_second_run(
    test_client_factory, db_session, fake_edges, slots, quota
):
    user, workflow_id = await a_number(db_session, "idem_dead")
    await (
        db_session.claim_inbound_call(  # a request that claimed, then the process died
            organization_id=user.selected_organization_id,
            provider="plivo",
            external_call_id="uuid-1",
            workflow_id=workflow_id,
            lease_seconds=30,
        )
    )
    async with test_client_factory(user) as client:
        within_lease = await hook(client)
        assert within_lease.status_code == 503  # still believed to be working
        assert await runs_for(db_session, workflow_id) == 0

        async with db_session.async_session() as session:
            await session.execute(
                text(
                    "UPDATE inbound_call_claims SET updated_at = now() - interval '2 hours'"
                )
            )
            await session.commit()
        recovered = await hook(client)
        replay = await hook(client)

    assert run_of(recovered) == run_of(replay)
    assert await runs_for(db_session, workflow_id) == 1
    assert slots.acquired == 1


async def test_a_crash_after_the_run_exists_still_yields_one_run(
    test_client_factory, db_session, fake_edges, slots, quota, monkeypatch
):
    user, workflow_id = await a_number(db_session, "idem_crash")

    async def dies(self, **k):
        raise RuntimeError("process died while building the response")

    monkeypatch.setattr(PlivoProvider, "start_inbound_stream", dies)
    async with test_client_factory(user) as client:
        first = await hook(client)
    assert "STREAM" not in first.text
    assert slots.released == 1  # the slot went back

    async def works(self, *, websocket_url, workflow_run_id, **k):
        return Response(
            content=f"STREAM run={workflow_run_id}", media_type="application/xml"
        )

    monkeypatch.setattr(PlivoProvider, "start_inbound_stream", works)
    async with test_client_factory(user) as client:
        again = await hook(client)

    # the failed attempt is final: no replacement call is started for a redelivery
    assert "STREAM" not in again.text
    assert await runs_for(db_session, workflow_id) == 1
    assert slots.acquired == 1


# --- the other systems ---------------------------------------------------------------------------------------


async def test_a_busy_line_is_remembered_and_not_retried_for_a_redelivery(
    test_client_factory, db_session, fake_edges, slots, quota, runtime
):
    slots.error = CallConcurrencyLimitError(
        organization_id=1, source="inbound:plivo", wait_time=0, max_concurrent=1
    )
    user, workflow_id = await a_number(db_session, "idem_limit")
    async with test_client_factory(user) as client:
        first = await hook(client)
        slots.error = None  # a slot is free now, but this delivery is a repeat
        again = await hook(client)

    assert "STREAM" not in first.text and again.text == first.text  # same refusal
    assert slots.acquired == 1
    assert await runs_for(db_session, workflow_id) == 0
    assert outcome(runtime, "duplicate_rejected") == 1


async def test_a_redis_outage_while_taking_the_slot_is_final_for_that_delivery(
    test_client_factory, db_session, fake_edges, slots, quota
):
    slots.error = ConnectionError("redis is down")
    user, workflow_id = await a_number(db_session, "idem_redis")
    async with test_client_factory(user) as client:
        first = await hook(client)
        slots.error = None
        again = await hook(client)

    assert "STREAM" not in first.text and "STREAM" not in again.text
    assert slots.acquired == 1
    assert await runs_for(db_session, workflow_id) == 0
    row = await count(
        db_session,
        "SELECT count(*) FROM inbound_call_claims WHERE state='failed' AND workflow_id=:w",
        w=workflow_id,
    )
    assert row == 1


async def test_a_refusal_for_quota_is_replayed_without_charging_twice(
    test_client_factory, db_session, fake_edges, slots, quota
):
    quota.allow = False
    user, workflow_id = await a_number(db_session, "idem_quota")
    async with test_client_factory(user) as client:
        first = await hook(client)
        quota.allow = True  # topped up, but the delivery is the same call
        again = await hook(client)

    assert "STREAM" not in first.text and again.text == first.text
    assert quota.calls == 1  # authorized once, not once per delivery
    assert slots.acquired == 1


async def test_redelivery_after_the_call_is_connected_starts_nothing(
    test_client_factory, db_session, fake_edges, slots, quota
):
    user, workflow_id = await a_number(db_session, "idem_live")
    async with test_client_factory(user) as client:
        first = await hook(client)
        await db_session.claim_initialized_workflow_run(
            run_of(first)
        )  # media socket won
        again = await hook(client)

    assert "STREAM" not in again.text
    assert fake_edges == [run_of(first)]  # no second instruction set was built
    assert await runs_for(db_session, workflow_id) == 1
    assert slots.acquired == 1


async def test_the_same_call_id_for_a_different_agent_is_refused(
    test_client_factory, db_session, fake_edges, slots, quota, runtime
):
    user, workflow_id = await a_number(db_session, "idem_conflict")
    other = await _agent(db_session, user, name="Another Salon")
    async with test_client_factory(user) as client:
        first = await hook(client)
        await _number(db_session, user, address="+918099999911", workflow_id=other)
        second = await hook(client, to="+918099999911")

    run_of(first)
    assert "STREAM" not in second.text
    assert outcome(runtime, "conflict") == 1
    assert await runs_for(db_session, other) == 0


# --- provider differences ---------------------------------------------------------------------------------------


def test_only_telnyx_treats_the_inbound_stream_as_a_command():
    assert TelnyxProvider.inbound_stream_is_a_command is True
    assert PlivoProvider.inbound_stream_is_a_command is False


async def test_a_redelivery_for_a_command_style_provider_is_acknowledged_not_re_run(
    db_session, runtime
):
    user = await _make_user(db_session, "idem_cmd")
    org = user.selected_organization_id
    workflow_id = await _agent(db_session, user)
    run = await db_session.create_workflow_run("r", workflow_id, "telnyx", user.id)
    claim, _ = await db_session.claim_inbound_call(
        organization_id=org,
        provider="telnyx",
        external_call_id="v3:abc",
        workflow_id=workflow_id,
        lease_seconds=30,
    )
    async with db_session.async_session() as session:
        await session.execute(
            text(
                "UPDATE inbound_call_claims SET state='run_created', workflow_run_id=:r WHERE id=:c"
            ),
            {"r": run.id, "c": claim.id},
        )
        await session.commit()
    claim = await db_session.get_inbound_call_claim(claim.id)
    provider = SimpleNamespace(
        inbound_stream_is_a_command=True, start_inbound_stream=AsyncMock()
    )

    response = await inbound_idempotency.duplicate_response(
        claim=claim,
        provider_class=SimpleNamespace(PROVIDER_NAME="telnyx"),
        provider_instance=provider,
        normalized_data=SimpleNamespace(),
        workflow_id=workflow_id,
        organization_id=org,
    )

    assert response.status_code == 200 and response.body == b'{"status":"ok"}'
    provider.start_inbound_stream.assert_not_awaited()  # the call is not answered twice
    assert outcome(runtime, "duplicate_acknowledged") == 1


async def test_two_carriers_with_the_same_call_id_do_not_share_a_call(db_session):
    user = await _make_user(db_session, "idem_iso")
    org = user.selected_organization_id
    workflow_id = await _agent(db_session, user)
    plivo = SimpleNamespace(call_id="SAME-ID")
    twilio = SimpleNamespace(call_id="SAME-ID")
    a = await inbound_idempotency.begin(
        organization_id=org,
        provider="plivo",
        normalized_data=plivo,
        workflow_id=workflow_id,
    )
    b = await inbound_idempotency.begin(
        organization_id=org,
        provider="twilio",
        normalized_data=twilio,
        workflow_id=workflow_id,
    )
    again = await inbound_idempotency.begin(
        organization_id=org,
        provider="plivo",
        normalized_data=plivo,
        workflow_id=workflow_id,
    )
    assert (a.kind, b.kind, again.kind) == ("owner", "owner", "duplicate")


# --- privacy and bounded labels ----------------------------------------------------------------------------------------


async def test_idempotency_metrics_carry_only_a_bounded_outcome_and_provider(
    test_client_factory, db_session, fake_edges, slots, quota, runtime
):
    user, _ = await a_number(db_session, "idem_labels")
    async with test_client_factory(user) as client:
        await hook(client, call_uuid="SECRET-CALL-ID-123")
        await hook(client, call_uuid="SECRET-CALL-ID-123")
    voice_metrics.record_inbound_idempotency("made up", "+919876543210")

    labels = set()
    values = []
    for family in text_string_to_metric_families(runtime.render().decode()):
        for s in family.samples:
            if s.name == "ringent_inbound_idempotency_total":
                labels |= set(s.labels)
                values += list(s.labels.values())
    assert labels == {"outcome", "provider"}
    joined = " ".join(values)
    assert "SECRET-CALL-ID" not in joined and "9876" not in joined
    assert "other" in values  # the unknown outcome and provider were bounded


# --- the legacy per-workflow URL goes through the same guard ------------------------------------------------------------


async def legacy_hook(client, workflow_id, call_uuid="legacy-1"):
    return await client.post(
        f"/api/v1/telephony/inbound/{workflow_id}",
        data={
            "CallUUID": call_uuid,
            "From": "+919999911111",
            "To": "+918012345678",
            "Direction": "inbound",
            "AuthID": AUTH_ID,
        },
        headers=HEADERS,
    )


async def test_the_legacy_inbound_url_is_idempotent_too(
    test_client_factory, db_session, fake_edges, slots, quota
):
    user, workflow_id = await a_number(db_session, "idem_legacy")
    async with test_client_factory(user) as client:
        first = await legacy_hook(client, workflow_id)
        again = await legacy_hook(client, workflow_id)
        other = await legacy_hook(client, workflow_id, call_uuid="legacy-2")

    assert run_of(first) == run_of(again) != run_of(other)
    assert slots.acquired == 2 and quota.calls == 2
    assert await runs_for(db_session, workflow_id) == 2
    assert await claims_for(db_session, workflow_id) == 2


async def test_the_legacy_url_remembers_a_busy_line(
    test_client_factory, db_session, fake_edges, slots, quota
):
    slots.error = CallConcurrencyLimitError(
        organization_id=1, source="inbound_legacy:plivo", wait_time=0, max_concurrent=1
    )
    user, workflow_id = await a_number(db_session, "idem_legacy_busy")
    async with test_client_factory(user) as client:
        first = await legacy_hook(client, workflow_id)
        slots.error = None
        again = await legacy_hook(client, workflow_id)

    assert "STREAM" not in first.text and again.text == first.text
    assert slots.acquired == 1
