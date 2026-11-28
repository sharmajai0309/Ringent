"""Opt-in, process-local OpenTelemetry metrics exposed for Prometheus scraping.

The SDK aggregates observations in memory; recording never performs network I/O.
Each worker must be scraped directly. This provider is independent of the global
tracer provider used to route conversation traces to Langfuse.
"""

import math
from threading import Lock

from opentelemetry.metrics import Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource

from api.constants import ENABLE_PROMETHEUS_METRICS
from api.services.observability import loop_lag
from api.services.observability.active_calls import active_call_count

LATENCY_BUCKETS = (
    0.025,
    0.05,
    0.1,
    0.2,
    0.3,
    0.5,
    0.75,
    1,
    1.5,
    2,
    3,
    5,
    10,
    20,
    30,
    60,
)


# Setup stages run from tens of milliseconds (a webhook) to many seconds (an
# outbound call that rings), so they get the wide range already used above.
# Interruption and tool latencies are short; the low buckets matter there.
# Database waits are usually under a millisecond; the tail is what matters.
DB_BUCKETS = (
    0.0005,
    0.001,
    0.002,
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1,
    2.5,
    5,
    10,
    30,
)
FAST_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 2, 5, 10, 30)


def _db_pool_observations(_options):
    """Connection counts straight off the SQLAlchemy pool; no I/O, no locks held."""
    # Imported here: the db client builds its engine at import time.
    from api.db import db_client

    pool = getattr(getattr(db_client, "engine", None), "pool", None)
    if pool is None or not hasattr(pool, "checkedout"):
        return []
    try:
        checked_out = pool.checkedout()
        size = pool.size()
        overflow = max(pool.overflow(), 0)
        return [
            Observation(checked_out, {"state": "in_use"}),
            Observation(pool.checkedin(), {"state": "idle"}),
            Observation(size + overflow, {"state": "open"}),
            Observation(size + getattr(pool, "_max_overflow", 0), {"state": "limit"}),
        ]
    except Exception:  # noqa: BLE001 - a scrape must never fail on a pool detail
        return []


def _http_pool_observations(_options):
    # Imported here: http_client imports this module for get_runtime.
    from api.services import http_client

    return [
        Observation(count, {"state": state})
        for count, state in http_client.pool_observations()
    ]


def _loop_lag_observations(_options):
    lag = loop_lag.stats()
    if not lag["samples"]:
        return []
    return [
        Observation(lag["p95_ms"] / 1000, {"quantile": "0.95"}),
        Observation(lag["max_ms"] / 1000, {"quantile": "max"}),
    ]


class RuntimeMetrics:
    def __init__(self):
        # Only load the exporter when the feature is enabled.
        from opentelemetry.exporter.prometheus import PrometheusMetricReader
        from prometheus_client import CollectorRegistry

        self.registry = CollectorRegistry()
        self._scrape_lock = Lock()
        reader = PrometheusMetricReader(
            registry=self.registry, disable_target_info=True, scope_info_enabled=False
        )
        self.provider = MeterProvider(
            metric_readers=[reader],
            resource=Resource.create({"service.name": "ringent-api"}),
            views=[
                View(
                    instrument_name="ringent_ai_latency",
                    aggregation=ExplicitBucketHistogramAggregation(LATENCY_BUCKETS),
                ),
                View(
                    instrument_name="ringent_response_latency",
                    aggregation=ExplicitBucketHistogramAggregation(LATENCY_BUCKETS),
                ),
                View(
                    instrument_name="ringent_call_setup_latency",
                    aggregation=ExplicitBucketHistogramAggregation(LATENCY_BUCKETS),
                ),
                View(
                    instrument_name="ringent_interruption_latency",
                    aggregation=ExplicitBucketHistogramAggregation(FAST_BUCKETS),
                ),
                View(
                    instrument_name="ringent_db_pool_wait",
                    aggregation=ExplicitBucketHistogramAggregation(DB_BUCKETS),
                ),
                View(
                    instrument_name="ringent_db_connection_hold",
                    aggregation=ExplicitBucketHistogramAggregation(LATENCY_BUCKETS),
                ),
                View(
                    instrument_name="ringent_db_query_duration",
                    aggregation=ExplicitBucketHistogramAggregation(DB_BUCKETS),
                ),
                View(
                    instrument_name="ringent_provider_http_duration",
                    aggregation=ExplicitBucketHistogramAggregation(LATENCY_BUCKETS),
                ),
                View(
                    instrument_name="ringent_tool_duration",
                    aggregation=ExplicitBucketHistogramAggregation(LATENCY_BUCKETS),
                ),
            ],
        )
        meter = self.provider.get_meter("ringent.observability")
        meter.create_observable_gauge(
            "ringent_active_calls",
            callbacks=[lambda _options: [Observation(active_call_count())]],
            description=(
                "Voice pipelines running in this worker, including setup and teardown"
            ),
        )
        self.ai_latency = meter.create_histogram(
            "ringent_ai_latency",
            unit="s",
            description="Pipecat service response latency",
        )
        self.response_latency = meter.create_histogram(
            "ringent_response_latency",
            unit="s",
            description="Time from user silence until the bot starts speaking",
        )
        meter.create_observable_gauge(
            "ringent_event_loop_lag",
            callbacks=[_loop_lag_observations],
            unit="s",
            description=(
                "Event-loop wake-up delay over the last ~60 s (quantile=0.95 or max)"
            ),
        )
        meter.create_observable_gauge(
            "ringent_db_pool_connections",
            callbacks=[_db_pool_observations],
            description=(
                "Database pool connections by state: in_use, idle, open, limit"
            ),
        )
        meter.create_observable_gauge(
            "ringent_provider_http_pool_connections",
            callbacks=[_http_pool_observations],
            description="Provider REST connections in use and the pool limit (best effort)",
        )
        self.db_pool_wait = meter.create_histogram(
            "ringent_db_pool_wait",
            unit="s",
            description=(
                "Time to get a database connection (queueing behind a full pool or "
                "opening a new one)"
            ),
        )
        self.db_connection_hold = meter.create_histogram(
            "ringent_db_connection_hold",
            unit="s",
            description="How long a checked-out database connection was held",
        )
        self.db_query_duration = meter.create_histogram(
            "ringent_db_query_duration",
            unit="s",
            description="Statement execution time by verb (select, insert, update, delete, other)",
        )
        self.db_pool_events = meter.create_counter(
            "ringent_db_pool_events",
            description="Pool events: connect, invalidate, checkout_timeout",
        )
        self.provider_http_requests = meter.create_counter(
            "ringent_provider_http_requests",
            description="Provider REST requests by provider, deadline policy and outcome",
        )
        self.provider_http_duration = meter.create_histogram(
            "ringent_provider_http_duration",
            unit="s",
            description="Provider REST request duration, including the body read",
        )
        self.provider_http_sessions = meter.create_counter(
            "ringent_provider_http_sessions",
            description="Shared provider HTTP sessions created (one per event loop)",
        )
        self.call_setup_latency = meter.create_histogram(
            "ringent_call_setup_latency",
            unit="s",
            description="Call setup time by stage (see docs/developer/observability.mdx)",
        )
        self.interruption_latency = meter.create_histogram(
            "ringent_interruption_latency",
            unit="s",
            description=(
                "Caller starts speaking over the bot until the output transport "
                "stops the bot's audio"
            ),
        )
        self.kb_events = meter.create_counter(
            "ringent_kb_events",
            description="Knowledge base ingestion, retrieval and security events (labels are bounded)",
        )
        self.kb_retrieval_duration = meter.create_histogram(
            "ringent_kb_retrieval_duration",
            unit="s",
            description="Knowledge base retrieval time by stage",
        )
        self.tool_duration = meter.create_histogram(
            "ringent_tool_duration",
            unit="s",
            description="Function-call execution time, from start to result",
        )
        self.call_events = meter.create_counter(
            "ringent_call_events",
            description="Call lifecycle events by provider and direction",
        )
        self.call_rejections = meter.create_counter(
            "ringent_call_rejections",
            description="Calls or media connections refused, by stage and bounded reason",
        )
        self.inbound_idempotency = meter.create_counter(
            "ringent_inbound_idempotency",
            description="Inbound webhook claim outcomes (first, duplicate kinds, no identity, errors)",
        )
        self.call_terminations = meter.create_counter(
            "ringent_call_terminations",
            description="Calls ended, by bounded reason and outcome",
        )
        self.provider_errors = meter.create_counter(
            "ringent_provider_errors",
            description="Errors reported by STT, LLM and TTS services, by category",
        )
        self.tts_cache_events = meter.create_counter(
            "ringent_tts_cache_events", description="TTS cache outcomes"
        )
        self.tts_cache_latency = meter.create_histogram(
            "ringent_tts_cache_latency",
            unit="s",
            description="TTS cache operation duration",
        )
        self.tts_cache_audio_bytes = meter.create_histogram(
            "ringent_tts_cache_audio_bytes",
            unit="By",
            description="Admitted PCM size",
        )
        self.tts_cache_evictions = meter.create_counter(
            "ringent_tts_cache_evictions",
            description="Entries evicted to admit a new one",
        )
        self.tts_cache_avoided_characters = meter.create_counter(
            "ringent_tts_cache_avoided_characters",
            description="Synthesis characters served from cache",
        )
        self.tts_cache_replay_seconds = meter.create_histogram(
            "ringent_tts_cache_replay_seconds",
            unit="s",
            description="Cached audio duration",
        )

    def render(self) -> bytes:
        from prometheus_client import generate_latest

        # Exporter collection and serialization share internal state.
        with self._scrape_lock:
            return generate_latest(self.registry)

    def shutdown(self) -> None:
        self.provider.shutdown()


_runtime: RuntimeMetrics | None = None


def start() -> None:
    """Initialize once per API worker, after fork, from its lifespan."""
    global _runtime
    if _runtime is None and ENABLE_PROMETHEUS_METRICS:
        _runtime = RuntimeMetrics()


def stop() -> None:
    global _runtime
    runtime, _runtime = _runtime, None
    if runtime is not None:
        runtime.shutdown()


def get_runtime() -> RuntimeMetrics | None:
    return _runtime


def valid_duration(seconds: float) -> bool:
    return math.isfinite(seconds) and seconds >= 0
