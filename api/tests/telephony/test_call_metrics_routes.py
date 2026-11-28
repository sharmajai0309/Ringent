# ruff: noqa: F811  (fixtures imported from the sibling test modules are used by name)
"""Call-lifecycle metrics through the real inbound dispatcher and the media socket.

The dispatcher runs against the real database (only the signature check, the
stream hand-over and the Redis counter are replaced, as in the dispatch tests);
the media socket runs against the fake world of the WebSocket hardening tests.
"""

import pytest
from prometheus_client.parser import text_string_to_metric_families

from api.routes import telephony as telephony_routes
from api.services.observability import active_calls, metrics, voice_metrics
from api.services.telephony.providers.plivo.provider import PlivoProvider
from api.tests.telephony.test_inbound_dispatch_business import (  # noqa: F401
    _agent,
    _call,
    _number,
    _run_id,
    fake_edges,
)
from api.tests.telephony.test_ws_auth_hardening import (  # noqa: F401
    NOW,
    _connect,
    _mint,
    clock_and_secret,
    world,
)
from api.tests.test_smb_agent import _make_user


@pytest.fixture
def runtime(monkeypatch):
    metrics.stop()
    monkeypatch.setattr(active_calls, "_active_run_ids", set())
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", True)
    monkeypatch.setattr(voice_metrics, "_SETUP_STARTED", {})
    metrics.start()
    yield metrics.get_runtime()
    metrics.stop()


def total(runtime, name, **labels):
    return sum(
        sample.value
        for family in text_string_to_metric_families(runtime.render().decode())
        for sample in family.samples
        if sample.name == name
        and all(sample.labels.get(k) == v for k, v in labels.items())
    )


def event(runtime, name, **labels):
    return total(runtime, "ringent_call_events_total", event=name, **labels)


def refused(runtime, stage, reason):
    return total(runtime, "ringent_call_rejections_total", stage=stage, reason=reason)


# --- /inbound/run ----------------------------------------------------------------


async def test_an_answered_call_counts_each_step_and_times_the_webhook(
    runtime, test_client_factory, db_session, fake_edges
):
    user = await _make_user(db_session, "met_ok")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)

    async with test_client_factory(user) as client:
        _run_id(await _call(client, "+918012345678"))

    for step in ("inbound_received", "run_created", "stream_sent"):
        assert event(runtime, step, provider="plivo", direction="inbound") == 1, step
    assert (
        total(
            runtime,
            "ringent_call_setup_latency_seconds_count",
            stage="inbound_webhook",
            provider="plivo",
        )
        == 1
    )
    assert total(runtime, "ringent_call_rejections_total") == 0


async def test_a_number_that_is_not_set_up_is_counted_as_refused_with_its_reason(
    runtime, test_client_factory, db_session, fake_edges
):
    user = await _make_user(db_session, "met_unknown")
    async with test_client_factory(user) as client:
        await _call(client, "+918099999999")

    assert refused(runtime, "inbound_webhook", "phone_number_not_configured") == 1
    assert event(runtime, "run_created") == 0
    assert event(runtime, "stream_sent") == 0
    assert not total(
        runtime, "ringent_call_setup_latency_seconds_count", stage="inbound_webhook"
    )


async def test_an_archived_agent_is_counted_as_refused(
    runtime, test_client_factory, db_session, fake_edges
):
    user = await _make_user(db_session, "met_arch")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)
    await db_session.update_workflow_status(
        workflow_id, "archived", user.selected_organization_id
    )
    async with test_client_factory(user) as client:
        await _call(client, "+918012345678")

    assert refused(runtime, "inbound_webhook", "workflow_not_found") == 1
    assert event(runtime, "run_created") == 0


async def test_a_busy_account_is_counted_as_refused_before_a_run_exists(
    runtime, test_client_factory, db_session, fake_edges, monkeypatch
):
    async def busy(*a, **k):
        raise telephony_routes.CallConcurrencyLimitError(
            organization_id=1, source="inbound:plivo", wait_time=0, max_concurrent=1
        )

    monkeypatch.setattr(telephony_routes.call_concurrency, "acquire_org_slot", busy)
    user = await _make_user(db_session, "met_busy")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)
    async with test_client_factory(user) as client:
        await _call(client, "+918012345678")

    assert refused(runtime, "inbound_webhook", "concurrent_call_limit") == 1
    assert event(runtime, "run_created") == 0


async def test_a_handover_failure_after_the_run_exists_is_not_counted_as_sent(
    runtime, test_client_factory, db_session, fake_edges, monkeypatch
):
    async def broken(self, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(PlivoProvider, "start_inbound_stream", broken)
    user = await _make_user(db_session, "met_broken")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)
    async with test_client_factory(user) as client:
        await _call(client, "+918012345678")

    assert event(runtime, "run_created") == 1
    assert event(runtime, "stream_sent") == 0
    assert refused(runtime, "inbound_webhook", "internal_error") == 1


# --- media socket ----------------------------------------------------------------


async def test_a_connected_call_is_counted_and_starts_the_ready_clock(runtime, world):
    world.get_run.return_value.call_type = "inbound"
    world.get_run.return_value.created_at = None
    await _connect(token=_mint())

    assert event(runtime, "media_connected", provider="plivo", direction="inbound") == 1
    # the fake provider never signals readiness, and the socket handler ended:
    # nothing may be left tracked for a call that is over
    assert voice_metrics._SETUP_STARTED == {}
    assert total(runtime, "ringent_call_rejections_total") == 0


async def test_a_ready_pipeline_is_timed_from_the_accept(runtime, world, monkeypatch):
    world.get_run.return_value.call_type = "inbound"
    world.get_run.return_value.created_at = None

    async def pipeline_comes_up(websocket, *ids):
        voice_metrics.observe_pipeline_ready(ids[-1])
        await websocket.close(code=1000)

    world.provider.handle_websocket.side_effect = pipeline_comes_up
    await _connect(token=_mint())

    assert event(runtime, "pipeline_ready", provider="plivo", direction="inbound") == 1
    assert (
        total(
            runtime,
            "ringent_call_setup_latency_seconds_count",
            stage="media_accepted_to_pipeline_ready",
        )
        == 1
    )


@pytest.mark.parametrize(
    "case,reason",
    [
        ("bad_token", "unauthorized"),
        ("no_run", "run_not_found"),
        ("no_workflow", "workflow_not_found"),
        ("wrong_workflow", "run_workflow_mismatch"),
        ("not_initialized", "run_not_available"),
        ("webrtc", "wrong_run_mode"),
        ("lost_claim", "run_not_available"),
    ],
)
async def test_every_way_the_media_socket_is_refused_is_counted_with_its_reason(
    runtime, world, case, reason
):
    run = world.get_run.return_value
    token = _mint()
    if case == "bad_token":
        token = "nope"
    elif case == "no_run":
        world.get_run.return_value = None
    elif case == "no_workflow":
        world.get_workflow.return_value = None
    elif case == "wrong_workflow":
        run.workflow_id = 99
    elif case == "not_initialized":
        run.state = "running"
    elif case == "webrtc":
        run.mode = "smallwebrtc"
        run.initial_context = {"provider": "smallwebrtc"}
    elif case == "lost_claim":
        world.claim.side_effect = None
        world.claim.return_value = False

    await _connect(token=token)

    assert refused(runtime, "media_socket", reason) == 1
    assert total(runtime, "ringent_call_rejections_total") == 1
    assert event(runtime, "media_connected") == 0
    world.provider.handle_websocket.assert_not_awaited()
    assert voice_metrics._SETUP_STARTED == {}


async def test_a_crash_while_starting_is_counted_and_nothing_stays_tracked(
    runtime, world
):
    world.provider.handle_websocket.side_effect = RuntimeError("boom")
    ws = await _connect(token=_mint())

    assert ws.closed_with == (1011, "Internal server error")
    assert refused(runtime, "media_socket", "internal_error") == 1
    assert voice_metrics._SETUP_STARTED == {}


async def test_the_call_is_served_exactly_as_before_when_metrics_are_off(
    world, monkeypatch
):
    metrics.stop()
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", False)
    ws = await _connect(token=_mint())
    assert ws.closed_with == (1000, "")  # served and closed normally
    world.provider.handle_websocket.assert_awaited_once()
