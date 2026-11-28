"""Call-lifecycle, interruption, tool and provider-error metrics.

Everything here is deterministic: frames carry explicit timestamps, the clock is
patched where a wall-clock difference is measured, and no provider is called.
"""

import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ClientConnectedFrame,
    ErrorFrame,
    FunctionCallCancelFrame,
    FunctionCallInProgressFrame,
    FunctionCallResultFrame,
    InterruptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import FramePushed
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils.errors import ErrorCategory
from prometheus_client.parser import text_string_to_metric_families

from api.errors.telephony_errors import TelephonyError
from api.services.observability import active_calls, loop_lag, metrics, voice_metrics
from api.services.observability.pipeline_metrics import (
    VoiceMetricsObserver,
    attach_pipeline_metrics,
)
from api.services.workflow.pipecat_engine import PipecatEngine

SEC = 1_000_000_000


@pytest.fixture
def runtime(monkeypatch):
    metrics.stop()
    monkeypatch.setattr(active_calls, "_active_run_ids", set())
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", True)
    monkeypatch.setattr(voice_metrics, "_SETUP_STARTED", {})
    metrics.start()
    yield metrics.get_runtime()
    metrics.stop()


def families(runtime):
    return {
        family.name: family
        for family in text_string_to_metric_families(runtime.render().decode())
    }


def samples(runtime, name, **labels):
    return [
        sample
        for family in text_string_to_metric_families(runtime.render().decode())
        for sample in family.samples
        if sample.name == name
        and all(sample.labels.get(key) == value for key, value in labels.items())
    ]


def value(runtime, name, **labels):
    found = samples(runtime, name, **labels)
    assert len(found) == 1, found
    return found[0].value


def count(runtime, name, **labels):
    return sum(sample.value for sample in samples(runtime, name, **labels))


def push(frame, at_seconds, direction=FrameDirection.DOWNSTREAM):
    return FramePushed(
        source=SimpleNamespace(name="source"),
        destination=SimpleNamespace(name="destination"),
        frame=frame,
        direction=direction,
        timestamp=int(at_seconds * SEC),
    )


def observer(runtime):
    return VoiceMetricsObserver(runtime, "voice")


# --- disabled ------------------------------------------------------------------


def test_every_recorder_is_a_noop_while_metrics_are_off(monkeypatch):
    metrics.stop()
    monkeypatch.setattr(metrics, "ENABLE_PROMETHEUS_METRICS", False)
    monkeypatch.setattr(voice_metrics, "_SETUP_STARTED", {})
    voice_metrics.record_event("run_created", "plivo", "inbound")
    voice_metrics.record_rejection("media_socket", "unauthorized")
    voice_metrics.record_termination("user_hangup")
    voice_metrics.record_setup_stage("inbound_webhook", 0.1, "plivo", "inbound")
    voice_metrics.mark_media_accepted(1, "plivo", "inbound")
    voice_metrics.record_media_connected(SimpleNamespace(id=1), "plivo", 0.0)
    voice_metrics.observe_pipeline_ready(1)
    assert voice_metrics._SETUP_STARTED == {}  # nothing is tracked for nothing


# --- bounded labels --------------------------------------------------------------


def test_events_use_only_known_names_and_bounded_labels(runtime):
    voice_metrics.record_event("run_created", "plivo", "inbound")
    voice_metrics.record_event(
        "run_created", "PLIVO", SimpleNamespace(value="outbound")
    )
    voice_metrics.record_event("made_up_event", "plivo", "inbound")  # dropped
    voice_metrics.record_event("run_created", "+919876543210", "sideways")
    assert count(runtime, "ringent_call_events_total", event="made_up_event") == 0
    assert (
        value(
            runtime,
            "ringent_call_events_total",
            event="run_created",
            provider="plivo",
            direction="inbound",
        )
        == 1
    )
    assert (
        value(
            runtime,
            "ringent_call_events_total",
            event="run_created",
            provider="plivo",
            direction="outbound",
        )
        == 1
    )
    # A phone number or an odd direction can never become a label value.
    assert (
        value(
            runtime,
            "ringent_call_events_total",
            event="run_created",
            provider="other",
            direction="unknown",
        )
        == 1
    )


def test_rejection_reasons_are_a_closed_set(runtime):
    voice_metrics.record_rejection(
        "inbound_webhook", TelephonyError.QUOTA_EXCEEDED, "plivo"
    )
    voice_metrics.record_rejection("media_socket", "unauthorized")
    voice_metrics.record_rejection("media_socket", "Traceback: secret detail")
    voice_metrics.record_rejection("somewhere else", "unauthorized")
    assert (
        value(
            runtime,
            "ringent_call_rejections_total",
            stage="inbound_webhook",
            reason="quota_exceeded",
            provider="plivo",
        )
        == 1
    )
    assert (
        value(
            runtime,
            "ringent_call_rejections_total",
            stage="media_socket",
            reason="other",
        )
        == 1
    )
    assert (
        value(
            runtime,
            "ringent_call_rejections_total",
            stage="other",
            reason="unauthorized",
        )
        == 1
    )
    for sample in samples(runtime, "ringent_call_rejections_total"):
        assert "secret" not in "".join(sample.labels.values())


@pytest.mark.parametrize(
    "reason,outcome",
    [
        ("user_hangup", "completed"),
        ("end_call", "completed"),
        ("call_transferred", "completed"),
        ("pipeline_error", "failed"),
        ("unexpected_error", "failed"),
        ("call_duration_exceeded", "timed_out"),
        ("user_idle_max_duration_exceeded", "timed_out"),
        ("something we never named", "completed"),
    ],
)
def test_terminations_carry_a_bounded_reason_and_an_outcome(runtime, reason, outcome):
    voice_metrics.record_termination(reason)
    known = reason if reason != "something we never named" else "other"
    assert (
        value(runtime, "ringent_call_terminations_total", reason=known, outcome=outcome)
        == 1
    )


async def test_a_call_is_counted_as_ended_once_however_many_paths_end_it(runtime):
    engine = PipecatEngine.__new__(PipecatEngine)
    engine._call_disposed = False
    engine._gathered_context = {}
    engine._record_call_outcome = AsyncMock()
    engine._call_worker = SimpleNamespace(queue_frame=AsyncMock())

    await engine._end_call("user_hangup", abort_immediately=True)
    await engine._end_call("pipeline_error")  # a second path racing the first
    await engine._end_call("end_call")

    assert count(runtime, "ringent_call_terminations_total") == 1
    assert value(runtime, "ringent_call_terminations_total", reason="user_hangup") == 1
    engine._call_worker.queue_frame.assert_awaited_once()


# --- setup stages ----------------------------------------------------------------


def test_accept_to_ready_is_measured_once_on_the_monotonic_clock(runtime, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(voice_metrics.time, "monotonic", lambda: clock[0])
    voice_metrics.mark_media_accepted(7, "plivo", "inbound")
    clock[0] = 100.75
    voice_metrics.observe_pipeline_ready(7)
    voice_metrics.observe_pipeline_ready(7)  # a repeat finds nothing to measure

    assert (
        value(
            runtime,
            "ringent_call_setup_latency_seconds_count",
            stage="media_accepted_to_pipeline_ready",
            provider="plivo",
            direction="inbound",
        )
        == 1
    )
    assert value(
        runtime,
        "ringent_call_setup_latency_seconds_sum",
        stage="media_accepted_to_pipeline_ready",
    ) == pytest.approx(0.75)
    assert value(runtime, "ringent_call_events_total", event="pipeline_ready") == 1
    assert voice_metrics._SETUP_STARTED == {}


def test_a_call_that_is_not_a_telephony_socket_has_no_setup_timing(runtime):
    voice_metrics.observe_pipeline_ready(99)  # e.g. a browser call
    assert not samples(runtime, "ringent_call_setup_latency_seconds_count")


def test_a_failed_setup_leaves_nothing_behind(runtime):
    voice_metrics.mark_media_accepted(5, "plivo", "inbound")
    voice_metrics.discard_setup(5)
    voice_metrics.discard_setup(5)
    assert voice_metrics._SETUP_STARTED == {}


def test_the_tracking_table_cannot_grow_without_bound(runtime, monkeypatch):
    monkeypatch.setattr(voice_metrics, "_MAX_TRACKED", 3)
    for run_id in range(10):
        voice_metrics.mark_media_accepted(run_id, "plivo", "inbound")
    assert len(voice_metrics._SETUP_STARTED) == 3


def test_run_created_to_connected_uses_the_stored_time_and_drops_a_skewed_clock(
    runtime,
):
    created = datetime.now(UTC) - timedelta(seconds=3)
    voice_metrics.record_media_connected(
        SimpleNamespace(id=1, call_type="inbound", created_at=created),
        "plivo",
        time.monotonic(),
    )
    future = datetime.now(UTC) + timedelta(seconds=30)  # a skewed clock
    voice_metrics.record_media_connected(
        SimpleNamespace(id=2, call_type="inbound", created_at=future),
        "plivo",
        time.monotonic(),
    )
    stage = "run_created_to_media_connected"
    assert (
        value(runtime, "ringent_call_setup_latency_seconds_count", stage=stage) == 1
    )  # the skewed run is not recorded as a fake zero
    assert (
        3 <= value(runtime, "ringent_call_setup_latency_seconds_sum", stage=stage) < 3.5
    )
    assert value(runtime, "ringent_call_events_total", event="media_connected") == 2


@pytest.mark.parametrize(
    "run",
    [
        SimpleNamespace(),  # a run missing every field
        SimpleNamespace(id=1, call_type=None, created_at=datetime(2026, 1, 1)),  # naive
        SimpleNamespace(id=1, call_type="inbound", created_at="yesterday"),
    ],
)
def test_odd_runs_cost_a_measurement_never_the_call(runtime, run):
    voice_metrics.record_media_connected(run, "plivo", time.monotonic())  # no raise


async def test_greeting_latency_is_the_existing_connect_to_first_speech_event(runtime):
    now = [10.0]
    latency = UserBotLatencyObserver(time_source=lambda: now[0])
    worker = SimpleNamespace(
        add_observer=lambda _o: None, user_bot_latency_observer=latency
    )
    attach_pipeline_metrics(worker, conversation_type="voice")
    await latency.on_push_frame(push(ClientConnectedFrame(), 0))
    now[0] = 10.9
    await latency.on_push_frame(push(BotStartedSpeakingFrame(), 0.9))
    await latency.cleanup()  # event handlers run as tasks; wait for them
    assert value(
        runtime,
        "ringent_call_setup_latency_seconds_sum",
        stage="client_connected_to_greeting",
    ) == pytest.approx(0.9)


# --- interruption ----------------------------------------------------------------


async def interrupt(obs, *, bot_start=0.0, vad=1.0, interruption=1.05, bot_stop=1.12):
    await obs.on_push_frame(push(BotStartedSpeakingFrame(), bot_start))
    await obs.on_push_frame(push(VADUserStartedSpeakingFrame(), vad))
    if interruption is not None:
        await obs.on_push_frame(push(InterruptionFrame(), interruption))
    if bot_stop is not None:
        await obs.on_push_frame(push(BotStoppedSpeakingFrame(), bot_stop))


async def test_interruption_runs_from_caller_speech_to_the_bot_audio_stopping(runtime):
    await interrupt(observer(runtime))
    assert count(runtime, "ringent_interruption_latency_seconds_count") == 1
    assert value(runtime, "ringent_interruption_latency_seconds_sum") == pytest.approx(
        0.12
    )
    # Short buckets exist: a 120 ms stop must land in the 0.2 s bucket, not 0.3+.
    assert value(runtime, "ringent_interruption_latency_seconds_bucket", le="0.2") == 1
    assert value(runtime, "ringent_interruption_latency_seconds_bucket", le="0.1") == 0


async def test_two_interruptions_in_a_call_are_two_observations(runtime):
    obs = observer(runtime)
    await interrupt(obs, vad=1.0, interruption=1.1, bot_stop=1.2)
    await interrupt(obs, bot_start=5.0, vad=6.0, interruption=6.1, bot_stop=6.4)
    assert count(runtime, "ringent_interruption_latency_seconds_count") == 2
    assert value(runtime, "ringent_interruption_latency_seconds_sum") == pytest.approx(
        0.6  # 0.2 s and 0.4 s
    )


async def test_the_bot_finishing_by_itself_is_not_an_interruption(runtime):
    obs = observer(runtime)
    await obs.on_push_frame(push(BotStartedSpeakingFrame(), 0))
    await obs.on_push_frame(push(BotStoppedSpeakingFrame(), 2))
    assert not samples(runtime, "ringent_interruption_latency_seconds_count")


async def test_a_caller_speaking_while_the_bot_is_silent_is_not_an_interruption(
    runtime,
):
    obs = observer(runtime)
    await obs.on_push_frame(push(VADUserStartedSpeakingFrame(), 1))
    await obs.on_push_frame(push(InterruptionFrame(), 1.05))
    await obs.on_push_frame(push(BotStoppedSpeakingFrame(), 1.2))
    assert not samples(runtime, "ringent_interruption_latency_seconds_count")


async def test_speech_over_a_bot_that_does_not_yield_is_not_counted_later(runtime):
    obs = observer(runtime)
    await obs.on_push_frame(push(BotStartedSpeakingFrame(), 0))
    await obs.on_push_frame(push(VADUserStartedSpeakingFrame(), 1))
    await obs.on_push_frame(push(VADUserStoppedSpeakingFrame(timestamp=2), 2))
    await obs.on_push_frame(push(BotStoppedSpeakingFrame(), 9))  # finished on its own
    assert not samples(runtime, "ringent_interruption_latency_seconds_count")


async def test_a_bot_that_ends_while_the_caller_talks_is_not_an_interruption(runtime):
    obs = observer(runtime)
    await obs.on_push_frame(push(BotStartedSpeakingFrame(), 0))
    await obs.on_push_frame(push(VADUserStartedSpeakingFrame(), 1))
    await obs.on_push_frame(push(BotStoppedSpeakingFrame(), 1.5))  # finished by itself
    assert not samples(runtime, "ringent_interruption_latency_seconds_count")


async def test_a_backwards_clock_is_not_exported(runtime):
    await interrupt(observer(runtime), vad=5.0, interruption=5.0, bot_stop=4.0)
    assert not samples(runtime, "ringent_interruption_latency_seconds_count")


async def test_upstream_copies_of_frames_are_ignored(runtime):
    obs = observer(runtime)
    up = FrameDirection.UPSTREAM
    await obs.on_push_frame(push(BotStartedSpeakingFrame(), 0, up))
    await obs.on_push_frame(push(VADUserStartedSpeakingFrame(), 1, up))
    await obs.on_push_frame(push(InterruptionFrame(), 1.05, up))
    await obs.on_push_frame(push(BotStoppedSpeakingFrame(), 1.2, up))
    assert not samples(runtime, "ringent_interruption_latency_seconds_count")


# --- tools -----------------------------------------------------------------------


def tool_start(call_id="c1", name="lookup_customer_5551234"):
    return FunctionCallInProgressFrame(
        function_name=name, tool_call_id=call_id, arguments={"phone": "+919876543210"}
    )


def tool_result(call_id="c1", name="lookup_customer_5551234"):
    return FunctionCallResultFrame(
        function_name=name,
        tool_call_id=call_id,
        arguments={"phone": "+919876543210"},
        result="secret result text",
    )


async def test_tool_duration_is_start_to_result_and_labels_never_name_the_tool(runtime):
    obs = observer(runtime)
    await obs.on_push_frame(push(tool_start(), 1.0))
    await obs.on_push_frame(push(tool_start(), 1.2))  # a later hop of the same frame
    await obs.on_push_frame(push(tool_result(), 3.5))
    await obs.on_push_frame(push(tool_result(), 4.0))  # a result seen twice
    assert count(runtime, "ringent_tool_duration_seconds_count") == 1
    assert value(runtime, "ringent_tool_duration_seconds_sum") == pytest.approx(2.5)
    flat = " ".join(
        v
        for s in samples(runtime, "ringent_tool_duration_seconds_count")
        for v in s.labels.values()
    )
    assert "5551234" not in flat and "9876" not in flat and "secret" not in flat


async def test_a_cancelled_tool_is_forgotten_not_measured(runtime):
    obs = observer(runtime)
    await obs.on_push_frame(push(tool_start(), 1.0))
    await obs.on_push_frame(
        push(FunctionCallCancelFrame(function_name="x", tool_call_id="c1"), 1.5)
    )
    await obs.on_push_frame(push(tool_result(), 9.0))
    assert not samples(runtime, "ringent_tool_duration_seconds_count")
    assert obs._tool_started == {}


async def test_parallel_tools_are_timed_separately(runtime):
    obs = observer(runtime)
    await obs.on_push_frame(push(tool_start("a"), 0))
    await obs.on_push_frame(push(tool_start("b"), 1))
    await obs.on_push_frame(push(tool_result("b"), 2))
    await obs.on_push_frame(push(tool_result("a"), 4))
    assert count(runtime, "ringent_tool_duration_seconds_count") == 2
    assert value(runtime, "ringent_tool_duration_seconds_sum") == pytest.approx(5)


async def test_open_tool_calls_are_bounded(runtime):
    obs = observer(runtime)
    for i in range(1000):
        await obs.on_push_frame(push(tool_start(f"id{i}"), 0))
    assert len(obs._tool_started) <= 256


# --- provider errors ---------------------------------------------------------------


def error_from(name, category, text="boom: api_key=sk-live-123 for +919876543210"):
    return ErrorFrame(
        error=text, processor=FrameProcessor(name=name), category=category
    )


async def test_provider_errors_are_counted_by_service_and_category_only(runtime):
    obs = observer(runtime)
    await obs.on_push_frame(
        push(
            error_from("DeepgramSTTService#4", ErrorCategory.RATE_LIMIT),
            1,
            FrameDirection.UPSTREAM,
        )
    )
    await obs.on_push_frame(
        push(
            error_from("call-123-custom-name", ErrorCategory.CONNECTIVITY),
            2,
            FrameDirection.UPSTREAM,
        )
    )
    await obs.on_push_frame(
        push(error_from("SarvamTTSService#2", None), 3, FrameDirection.UPSTREAM)
    )
    assert (
        value(
            runtime,
            "ringent_provider_errors_total",
            service="DeepgramSTTService",
            category="rate_limit",
            conversation_type="voice",
        )
        == 1
    )
    assert (
        value(
            runtime,
            "ringent_provider_errors_total",
            service="custom",
            category="connectivity",
        )
        == 1
    )
    assert (
        value(
            runtime,
            "ringent_provider_errors_total",
            service="SarvamTTSService",
            category="unknown",
        )
        == 1
    )
    for sample in samples(runtime, "ringent_provider_errors_total"):
        flat = " ".join(sample.labels.values())
        assert "sk-live" not in flat and "9876" not in flat and "boom" not in flat
        assert "#" not in flat and "call-123" not in flat


# --- gauges --------------------------------------------------------------------------


def test_event_loop_lag_is_exported_in_seconds_once_it_has_samples(
    runtime, monkeypatch
):
    monkeypatch.setattr(loop_lag, "_samples", [])
    assert "ringent_event_loop_lag_seconds" not in families(
        runtime
    )  # nothing measured yet
    monkeypatch.setattr(loop_lag, "_samples", [0.0, 5.0, 20.0, 40.0])
    assert value(
        runtime, "ringent_event_loop_lag_seconds", quantile="max"
    ) == pytest.approx(0.04)
    assert value(
        runtime, "ringent_event_loop_lag_seconds", quantile="0.95"
    ) == pytest.approx(0.04)


def test_db_pool_pressure_is_exported_from_the_real_engine(runtime):
    states = {
        s.labels["state"]: s.value
        for s in samples(runtime, "ringent_db_pool_connections")
    }
    assert set(states) == {"in_use", "idle", "open", "limit"}
    assert 0 <= states["in_use"] <= states["open"] <= states["limit"]


def test_a_broken_pool_never_fails_a_scrape(runtime, monkeypatch):
    import api.db as db_module

    monkeypatch.setattr(
        db_module.db_client,
        "engine",
        SimpleNamespace(pool=SimpleNamespace(checkedout=lambda: 1 / 0)),
    )
    assert runtime.render()  # renders; the pool family is simply absent
    assert not samples(runtime, "ringent_db_pool_connections")


# --- privacy and cost --------------------------------------------------------------------


async def test_no_series_carries_an_identifier_a_phone_number_or_free_text(runtime):
    run_id = 987654321
    phone = "+919876543210"
    voice_metrics.record_event("run_created", "plivo", "inbound")
    voice_metrics.record_rejection("media_socket", f"run {run_id} {phone}")
    voice_metrics.record_termination(f"hangup by {phone}")
    voice_metrics.mark_media_accepted(run_id, "plivo", "inbound")
    voice_metrics.observe_pipeline_ready(run_id)
    obs = observer(runtime)
    await interrupt(obs)
    await obs.on_push_frame(push(tool_start(), 0))
    await obs.on_push_frame(push(tool_result(), 1))
    await obs.on_push_frame(
        push(
            error_from("DeepgramSTTService#1", ErrorCategory.SERVER),
            1,
            FrameDirection.UPSTREAM,
        )
    )

    allowed_keys = {
        "event",
        "provider",
        "direction",
        "stage",
        "reason",
        "outcome",
        "service",
        "category",
        "conversation_type",
        "state",
        "quantile",
        "le",
        "model",
        "kind",
    }
    seen = 0
    for family in families(runtime).values():
        for sample in family.samples:
            seen += 1
            assert set(sample.labels) <= allowed_keys, sample
            text = " ".join(sample.labels.values())
            assert (
                str(run_id) not in text
                and "9876" not in text
                and "hangup by" not in text
            )
    assert seen > 20


def test_recording_is_cheap_enough_for_the_event_loop(runtime):
    start = time.perf_counter()
    for _ in range(2000):
        voice_metrics.record_event("run_created", "plivo", "inbound")
        voice_metrics.record_setup_stage("inbound_webhook", 0.05, "plivo", "inbound")
    per_call_ms = (time.perf_counter() - start) / 4000 * 1000
    assert per_call_ms < 1.0  # in-memory aggregation, no I/O: far below this


# --- dashboard ---------------------------------------------------------------------


async def test_every_dashboard_query_names_a_real_metric_and_real_labels(runtime):
    """Names and labels in the Grafana JSON match what a scrape really exports.

    This proves the queries are not typos or stale names. It does not prove the
    panels look right: that needs a live Grafana with data.
    """
    import json
    import pathlib
    import re

    obs = observer(runtime)
    runtime.ai_latency.record(
        0.2,
        {"service": "X", "kind": "ttfb", "model": "m", "conversation_type": "voice"},
    )
    runtime.response_latency.record(1.0, {"kind": "user_to_bot"})
    voice_metrics.record_event("run_created", "plivo", "inbound")
    voice_metrics.record_rejection("media_socket", "unauthorized")
    voice_metrics.record_termination("user_hangup")
    voice_metrics.record_setup_stage("inbound_webhook", 0.1, "plivo", "inbound")
    await interrupt(obs)
    await obs.on_push_frame(push(tool_start(), 0))
    await obs.on_push_frame(push(tool_result(), 1))
    await obs.on_push_frame(
        push(
            error_from("DeepgramSTTService#1", ErrorCategory.SERVER),
            1,
            FrameDirection.UPSTREAM,
        )
    )
    runtime.db_pool_wait.record(0.001)
    runtime.db_connection_hold.record(0.01)
    runtime.db_query_duration.record(0.001, {"operation": "select"})
    runtime.db_pool_events.add(1, {"event": "connect"})
    runtime.inbound_idempotency.add(1, {"outcome": "first", "provider": "plivo"})
    runtime.provider_http_requests.add(
        1, {"provider": "plivo", "policy": "short", "outcome": "ok"}
    )
    runtime.provider_http_duration.record(0.1, {"provider": "plivo", "policy": "short"})
    import api.services.observability.loop_lag as lag

    lag._samples[:] = [1.0, 2.0]

    exported: dict[str, set[str]] = {}
    for family in families(runtime).values():
        for sample in family.samples:
            exported.setdefault(sample.name, set()).update(sample.labels)

    path = (
        pathlib.Path(__file__).resolve().parents[2]
        / "deploy/observability/grafana/dashboards/ringent.json"
    )
    dashboard = json.loads(path.read_text())
    checked = 0
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            expr = target["expr"]
            names = set(re.findall(r"\bringent_[a-z_]+\b", expr))
            assert len(names) == 1, expr
            (name,) = names
            assert name in exported, f"{panel['title']}: {name} is not exported"
            used = set()
            for group in re.findall(r"by \(([^)]*)\)", expr):
                used |= {x.strip() for x in group.split(",")}
            for flt in re.findall(r"\{([^}]*)\}", expr):
                used |= set(re.findall(r"(\w+)\s*=", flt))
            used -= {"job", "le"}
            missing = used - exported[name]
            assert not missing, f"{panel['title']}: {name} has no label {missing}"
            checked += 1
    assert checked == sum(len(p["targets"]) for p in dashboard["panels"]) > 0


def test_the_protected_scrape_serves_the_new_families_and_still_refuses_strangers(
    runtime, monkeypatch
):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routes import main as main_routes

    monkeypatch.setattr("api.constants.RINGENT_DEVOPS_SECRET", "s3cret-value")
    voice_metrics.record_event("run_created", "plivo", "inbound")
    voice_metrics.record_termination("user_hangup")
    voice_metrics.record_rejection("media_socket", "unauthorized")
    app = FastAPI()
    app.add_api_route("/api/v1/metrics", main_routes.prometheus_metrics)
    with TestClient(app) as client:
        assert client.get("/api/v1/metrics").status_code == 403
        assert (
            client.get(
                "/api/v1/metrics", headers={"X-Ringent-Devops-Secret": "x"}
            ).status_code
            == 403
        )
        ok = client.get(
            "/api/v1/metrics", headers={"X-Ringent-Devops-Secret": "s3cret-value"}
        )
    assert ok.status_code == 200
    for name in (
        "ringent_call_events_total",
        "ringent_call_terminations_total",
        "ringent_call_rejections_total",
        "ringent_db_pool_connections",
    ):
        assert name in ok.text, name
    assert "s3cret-value" not in ok.text
