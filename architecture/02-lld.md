# 02. Low-level design

How the backend is built. Paths are relative to the repository root. The rules a contributor must follow are
in `DEVELOPER_GUIDE.md`; this document explains the structure behind them.

## 1. Layering

```mermaid
flowchart TB
    subgraph Edge["Adapters (api/routes/)"]
        R1["REST routers<br/>/api/v1/..."]
        R2["WebSocket endpoints<br/>media, signaling"]
        R3["Carrier webhook routes<br/>(also per provider: providers/*/routes.py)"]
    end
    subgraph Domain["Domain and runtime (api/services/)"]
        S1["workflow, workflow_generator"]
        S2["telephony, call_concurrency, campaign"]
        S3["pipecat (live runtime), integrations"]
        S4["billing, quota, compliance, observability"]
    end
    subgraph Data["Persistence (api/db/)"]
        D1["*_client.py mixins on one db_client"]
        D2["models.py, alembic/"]
    end
    subgraph Async["Background (api/tasks/)"]
        T1["ARQ WorkerSettings: jobs and cron"]
    end
    Edge --> Domain --> Data
    Async --> Domain
    Domain -.->|enqueue| Async
```

Rules that follow from the layering:

- Routes adapt HTTP and WebSocket to domain calls: parse, authorize, call a service, shape the response.
- Only `api/db/` builds SQL. Everything else calls `db_client` methods, always with an explicit organization id
  for tenant-owned data.
- Services hold domain rules and the live call runtime. A route never reaches into another route.
- Anything slow, retryable or not tied to a live call runs as an ARQ job, which must tolerate running twice.

### Process types (same code base)

| Process | Entry point | Notes |
|---|---|---|
| API | `uvicorn api.app:app` | One or more workers; each runs live calls in-process |
| ARQ worker | `python -m arq api.tasks.arq.WorkerSettings` | `max_jobs = 10` per worker |
| Campaign orchestrator | `python -m api.services.campaign.campaign_orchestrator` | One instance |
| ARI manager | `python -m api.services.telephony.ari_manager` | Optional; Asterisk bridge |
| Migrations | `alembic upgrade head` (`scripts/run_migrate.sh`, compose `ringent-init`, Helm `migrate-job`) | Runs before new code serves |

### API application lifecycle (`api/app.py`)

Startup: validate security settings (`require_strong_session_secret`, `require_telephony_ws_auth` refuse to
start a reachable deployment without strong secrets), pool log and optional warm-up, Silero session preload
(off the event loop), worker sync manager, call-event delivery, metrics, event-loop lag gauge.
Shutdown: cancel fire-and-forget tasks (`api/utils/background_tasks.cancel_all`, 5 s bound), stop event
delivery and the sync manager, close the speech cache and the shared HTTP session.

## 2. Telephony provider abstraction

```mermaid
classDiagram
    class TelephonyProvider {
        <<abstract>>
        +PROVIDER_NAME
        +initiate_call(to, webhook_url, run_id, ...) CallInitiationResult
        +get_webhook_response(workflow_id, org_id, run_id) str
        +verify_inbound_signature(url, data, headers, body) bool
        +parse_inbound_webhook(data) NormalizedInboundData
        +start_inbound_stream(...) Response
        +handle_websocket(...)
        +transfer_call(destination, transfer_id, conference_name) dict
        +supports_transfers() bool
        +parse_status_callback(data) dict
        +get_call_cost(call_id) dict
        +validate_config() bool
    }
    class ProviderSpec {
        name
        provider_cls
        config_loader
        transport_factory
        transport_sample_rate
        config_request_cls
        ui_metadata
    }
    class Registry {
        register(spec)
        all_specs()
    }
    TelephonyProvider <|-- PlivoProvider
    TelephonyProvider <|-- TwilioProvider
    TelephonyProvider <|-- TelnyxProvider
    TelephonyProvider <|-- CloudonixProvider
    TelephonyProvider <|-- VonageProvider
    TelephonyProvider <|-- ExotelProvider
    TelephonyProvider <|-- VobizProvider
    TelephonyProvider <|-- AriProvider
    ProviderSpec --> TelephonyProvider
    Registry o-- ProviderSpec
```

- Each provider is a package under `api/services/telephony/providers/<name>/` with `provider.py`,
  `transport.py`, optional `routes.py`, `serializers.py`, `strategies.py`. It registers a `ProviderSpec`
  (`api/services/telephony/registry.py`) at import; `factory.py` builds a provider from a stored
  configuration; provider routers are mounted by `api/routes/telephony.py::_mount_provider_routers`.
- The provider owns its **signature or credential check** (`verify_inbound_signature`), media transport and
  transfer mechanics. Central code never branches on provider name.
- Transfer hang-up and join mechanics that differ per carrier live in `strategies.py`
  (`TransferStrategy`, `HangupStrategy`).

### Provider differences that matter

| Provider | Inbound authentication | Transfer outcome arrives via | Notes |
|---|---|---|---|
| Plivo | `X-Plivo-Signature-V3` + nonce, HMAC-SHA256 over URL + sorted params | `plivo/transfer-result/{id}` (signed) | Application holds the answer URL; number must link to it |
| Twilio | `X-Twilio-Signature` over the URL and form | `transfer-result/{id}` (generic route, signed) or `twilio/transfer-status/{id}` (introduction flow, signed) | |
| Telnyx | Ed25519 over `<timestamp>|<raw body>`, key from the configuration | `telnyx/transfer-result/{id}` (signed, bound by `client_state`) | Events URL also carries an expiring token |
| Cloudonix | `X-CX-APIKey` compared to the stored bearer token | `cloudonix/transfer-result/{id}?token=` (transfer-bound token) | Callbacks are not signed by the carrier |
| Vonage, Exotel, Vobiz | Provider-specific, see each `provider.py` | Provider-specific | Not exercised live |
| Asterisk ARI | Own WebSocket client, no webhook | ARI events through the manager | Optional external PBX write-back |

## 3. The live voice pipeline

`api/services/pipecat/run_pipeline.py::run_pipeline_telephony` builds one Pipecat pipeline per call from
`service_factory.py` (`create_stt_service`, `create_llm_service`, `create_tts_service`, and realtime variants),
the provider transport, an audio configuration derived from the provider's wire sample rate, and the
workflow engine.

```mermaid
flowchart LR
    In["Transport input<br/>carrier audio frames"] --> VAD["VAD analyzer<br/>Silero, shared model session,<br/>one worker thread per call"]
    VAD --> STT["Speech-to-text service"]
    STT --> UAgg["User aggregator<br/>turn start/stop strategies"]
    UAgg --> Eng["PipecatEngine<br/>workflow graph, tools,<br/>variable extraction"]
    Eng --> LLM["Language model service"]
    LLM --> TTS["Speech synthesis service<br/>(+ TTS cache)"]
    TTS --> Out["Transport output<br/>audio to carrier"]
    Eng --> Mon["call monitor, answer supervisor,<br/>termination funnel, usage metrics"]
```

Design points:

- **Turn taking** is configured by pairs of strategies: start (`VADUserTurnStartStrategy`,
  `TranscriptionUserTurnStartStrategy`, `MinWordsUserTurnStartStrategy`, `ExternalUserTurnStartStrategy`) and
  stop (`SpeechTimeoutUserTurnStopStrategy`, `TurnAnalyzerUserTurnStopStrategy`, `ExternalUserTurnStopStrategy`).
  The workflow's `user_speech_timeout` setting tunes how fast the agent replies.
- **Interruption** is handled in the pipeline by the start strategy; muting while the bot speaks is a
  configurable behaviour (see `api/tests/test_user_muting_during_bot_speech.py`).
- **VAD**: a single ONNX session per process (`pipecat/src/pipecat/audio/vad/silero.py`, `preload_silero_session`);
  each analyzer keeps its own recurrent state and runs inference in its own one-thread executor, off the
  event loop. Measured: building an analyzer costs about 0.1 ms instead of about 25 ms (local).
- **Engine**: `api/services/workflow/pipecat_engine.py::PipecatEngine` walks `WorkflowGraph`
  (`workflow_graph.py`: `Node`, `Edge`). Each node supplies a prompt, optional tools and extraction
  variables; edges are model-callable transitions. Tools are registered by
  `pipecat_engine_custom_tools.py` (HTTP tools, MCP tools, transfer, calendar, end call). Context composition
  and summarization: `pipecat_engine_context_composer.py`, `pipecat_engine_context_summarizer.py`.
- **Lifecycle events** (start, error, completion, usage): `api/services/pipecat/event_handlers.py`.
  Fire-and-forget work such as analytics events goes through `spawn` so it cannot be garbage-collected.
- **Not bounded by design**: Pipecat's inbound audio queue is an unbounded `asyncio.Queue`. A stalled
  consumer accumulates about 1 KB per 20 ms frame (measured, 07). Bounding it would mean dropping audio or
  pushing back on the carrier socket and is an open decision.

### Other voice entry points

| Path | Route | Runtime |
|---|---|---|
| Carrier media socket | `api/routes/telephony.py::_handle_telephony_websocket` | `run_pipeline_telephony` |
| Browser voice | `api/routes/webrtc_signaling.py` | `run_pipeline_smallwebrtc`; peer connections are process-local |
| Agent-stream (carriers that open the WebSocket to Ringent, such as Cloudonix) | `api/routes/agent_stream.py` | Same pipeline; the session is checked with the provider (Cloudonix validates the call session with its API) and concurrency and quota are enforced before the pipeline starts |
| Text chat | `api/routes/workflow_text_chat.py` | `workflow_run_text_sessions` with a revision counter; ARQ closes idle sessions |
| Public embed | `api/routes/public_embed*.py` | Browser widget, origin and token checks |

## 4. State machines

### Workflow (agent) and its versions

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Draft: save
    Draft --> Published: validate + publish
    Published --> Draft: create or edit draft
    state "Active agent" as Active
    state "Deleted agent (archived)" as Deleted
    Active --> Deleted: Delete (type the name)
    Deleted --> Active: Restore (Settings)
    Deleted --> [*]: daily purge after DELETED_AGENT_RETENTION_DAYS
```

`workflows.status` is `active` or `archived`; `archived_at` is set on delete and cleared on restore. A run
reads its pinned `workflow_runs.definition_id`, never the editable draft.

### Run

```mermaid
stateDiagram-v2
    [*] --> initialized: run created
    initialized --> running: media socket accepted (atomic claim, single use)
    running --> completed: pipeline ends
    initialized --> completed: failed before connect (marked failed)
```

`workflow_runs.state`: `initialized`, `running`, `completed` (enum `WorkflowRunState`). The transition
`initialized` to `running` is one conditional UPDATE (`claim_initialized_workflow_run`), so a second
connection with the same token is refused across workers. Failure is recorded on the run
(`mark_workflow_run_failed`), not as a fourth state.

### Inbound call claim

```mermaid
stateDiagram-v2
    [*] --> claimed: first delivery wins (unique key)
    claimed --> run_created: run created
    claimed --> rejected: limit or quota refused
    claimed --> failed: setup failed
    claimed --> claimed: lease expired, one later delivery takes over
```

Key: `(organization_id, provider, external_call_id)`. Lease: `INBOUND_CLAIM_LEASE_SECONDS` (default 30 s).
A repeat gets: `run_created` → the instructions rebuilt for the same run; `rejected` → the same refusal;
`claimed` → `503` with `Retry-After`.

### Campaign and queued run

```mermaid
stateDiagram-v2
    [*] --> created
    created --> syncing: start (source sync job)
    syncing --> running
    running --> paused: pause
    paused --> running: resume
    running --> completed
    running --> failed
```

`queued_runs.state`: `queued`, `processing`, `processed`, `failed`. The table is the durable authority; a
retry must not create two active calls for one contact.

### Transfer

```mermaid
stateDiagram-v2
    [*] --> Dialing: context stored (Redis, 5 min TTL)
    Dialing --> Answered: destination answered
    Dialing --> Failed: busy / no answer / timeout / caller hung up
    Answered --> [*]
    Failed --> [*]
```

The first terminal outcome wins: it is stored with `SET NX` (`transfer:result:{id}`) and published once;
later or repeated callbacks cannot replace it. One-time provider commands (Telnyx conference seed and caller
hang-up) are claimed in Redis (`transfer:step:{id}:{step}`) before they are sent and the claim is never
released, so an ambiguous outcome is reported and not retried.

## 5. Concurrency and capacity control

`api/services/call_concurrency/`: an organization has a limit (`DEFAULT_ORG_CONCURRENCY_LIMIT`, default 10,
overridable per organization). A slot is acquired in Redis before a run is created, bound to the run id, and
released at hang-up; slots expire on their own if a process dies. A fleet-wide mirror
(`concurrent_calls_fleet`) feeds the autoscaling metric (`/health/autoscale-metric`). A per-second sliding
window also limits call rate. Quota (`quota_service`) is checked after the run exists.

## 6. Cross-cutting infrastructure

| Concern | Module | Behaviour |
|---|---|---|
| Provider HTTP | `api/services/http_client.py` | One `aiohttp` session per event loop (cookies discarded), policies SHORT 10 s / ACTION 20 s / connect 3 s, `ProviderHttpTimeout` says whether the request may have been processed; metrics `ringent_provider_http_*` |
| Database pool | `api/db/base_client.py`, `pool_instrumentation.py` | `InstrumentedPool` times checkout wait; configurable `DB_POOL_*`; per-process budget |
| Idempotent inbound | `api/services/telephony/inbound_idempotency.py` | Order: begin claim, slot, run, quota, stream; failures settle the claim |
| Background tasks | `api/utils/background_tasks.py` | `spawn` keeps a strong reference and logs failures; cancelled at shutdown |
| Tokens | `api/services/telephony/ws_auth.py` | Media (`ws1`), Telnyx events (`telnyx-events2`, 2 h), transfer callback (`transfer-callback1`, 10 min); all HMAC over distinct prefixes |
| Logging | `api/logging_config.py` | loguru; query-string secret and phone-number redaction; httpx request logging off |
| Storage | `api/services/filesystem/*` | `BaseFileSystem` with MinIO, S3, local, null; `adelete_file` added for cleanup |
| Metrics | `api/services/observability/` | OpenTelemetry instruments, per process, `/api/v1/metrics` behind a secret |

## 7. Error handling and retry semantics

| Situation | Behaviour |
|---|---|
| Carrier repeats a webhook | Claim returns the earlier result; no second run, slot or quota use |
| Provider request times out after sending | Reported as outcome unknown (`<provider>-timeout-unknown-outcome`), marked not retryable, never retried automatically; the HTTP caller gets 504 with a message to check the call list |
| Provider request fails before sending (connect) | Reported as not sent; safe to retry by the user |
| ARQ job runs twice | Jobs persist status before and after non-idempotent I/O and use deterministic ids where needed |
| Lost job (worker restart, Redis flush) | Sweeps re-enqueue: webhook deliveries (5 min), unbilled completed runs (10 min), idle text chats |
| Dependent record missing | Callbacks answer 404 or a neutral hang-up, never a detailed error |

## 8. Extension points

- **New telephony provider**: package + `ProviderSpec` + import in `providers/__init__.py` + config schema
  union (`DEVELOPER_GUIDE.md` section 10). Authenticate callbacks before reading state.
- **New integration**: `api/services/integrations/<name>/` with `IntegrationPackageSpec`; secret fields listed in
  `sensitive_fields`.
- **New job**: add the coroutine, register it in `WorkerSettings.functions` or `cron_jobs`, make it duplicate-safe.
- **New setting**: read through `api/constants.py` with bounds (`_http_setting`), document in
  `docs/developer/environment-variables.mdx` and `api/.env.example`, pass through compose and Helm.
