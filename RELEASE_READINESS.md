# Release readiness and roadmap completion

Date: 2026-10-25. Branch `feat/rebrand-ringent`, nothing committed, pushed or deployed.
Every status below is one of: **IMPLEMENTED** (code or config present), **LOCAL VERIFIED**
(automated tests or a repeatable benchmark ran and passed here), **STAGING VERIFIED**
(observed in a real staging environment: nothing is, today), **PARTIAL**, **BLOCKED**,
**FAIL**. They are not interchangeable.

## Decision

**Ready for staging validation. Not ready for production.**

Why staging, not production: no real carrier, speech, language-model or speech-synthesis
provider has been exercised in this work; the provider contracts the new security checks
depend on (Telnyx `client_state`, Cloudonix query-string and field names, Cloudonix
`X-CX-APIKey` value) are unconfirmed; the production database's `max_connections` and the
replica counts are unknown; and the one multi-call load test that could be run (mocked providers, laptop, callers on the same machine) shows a tail of slow first replies from 10 concurrent calls up, with an unexplained cause.
No defect that lets an unauthenticated caller control a call is known to remain in the
routes reviewed (the three transfer-result routes and the Cloudonix inbound check were
fixed), but only a real call can show that the fixes do not also refuse legitimate traffic.

## Roadmap matrix

| # | Area | Implemented | Local verified | Staging verified | Status |
|---|---|---|---|---|---|
| 1 | Codebase audit and call-flow document | Yes: this file plus `DEVELOPER_GUIDE.md` (architecture, lifecycles) | n/a | n/a | PASS — IMPLEMENTED |
| 2 | Performance baseline | `scripts/bench_local.py` (offline) | Yes: numbers below | No | PASS — LOCAL VERIFIED (infrastructure and VAD only; no STT/LLM/TTS) |
| 3 | Real-time voice pipeline | Silero session reuse (earlier phase), spawn helper | Shared VAD session independence; 274 upstream Pipecat tests (output transport, frame queue, interruptible frames, pipeline, VAD, STT/TTS services, turn control, task manager) and the repo's cancellation/mute tests pass; 36 WebRTC calls through the real pipeline with mocked AI completed, 0 left active | No | PARTIAL (input queues unbounded by design; tail latency under 10+ calls unexplained) |
| 4 | STT | No change | No | No | BLOCKED (no provider credentials; not benchmarked) |
| 5 | LLM | No change | No | No | BLOCKED (same) |
| 6 | TTS | No change (long-lived stream timeout kept) | No | No | BLOCKED (same) |
| 7 | Telephony and call handling | Twilio, Telnyx, Cloudonix transfer-result auth; Cloudonix inbound check enforced; proxy trust | Yes | No | PARTIAL (live behaviour unverified) |
| 8 | Python async and concurrency | `api/utils/background_tasks.py` used at 12 fire-and-forget sites; shutdown hook | Yes (5 tests; 493 affected-area tests) | No | PASS — LOCAL VERIFIED |
| 9 | Database and caching | Earlier phases (pool, claims, query reduction); budget check in preflight | Pool saturation measured; claim races tested on Postgres and Redis | No | PARTIAL (max_connections of staging/production unknown) |
| 10 | Reliability and security | See "Security changes" (now also log redaction of presigned URLs and signed-URL leaks) | Yes | No | PARTIAL (live provider behaviour unverified) |
| 11 | Infrastructure and cost | Wildcard proxy trust removed; preflight; `scripts/cost_estimate.py` (no built-in prices) | Compose/Helm/nginx validated by tests; estimator arithmetic tested | No | PARTIAL (cost figures: BLOCKED, no verified pricing or measured usage) |
| 12 | Load testing and final verification | Local benchmark; `loadtest/` harness now runs against a local process (`--pid`) | 1/5/10/20 concurrent WebRTC calls with mocked AI, plus the checks under "Validation" | No | PASS — LOCAL VERIFIED for what ran (one machine, one worker, mocked providers); real-provider and server-sized load: BLOCKED |

## Call flow (inbound), with where to look

1. Carrier POSTs `/api/v1/telephony/inbound/run` → `handle_inbound_run` (`api/routes/telephony.py`). The provider is detected (`_detect_provider`), the organization and number resolved (`_resolve_inbound_telephony_config`), the signature verified by the matched configuration (`_validate_inbound_request` → `provider.verify_inbound_signature`).
2. Durable idempotency: `inbound_idempotency.begin` (`api/services/telephony/inbound_idempotency.py`) claims `(organization, provider, call id)` in `inbound_call_claims`; a duplicate gets `duplicate_response` and takes no slot, run or quota.
3. Concurrency slot (`api/services/call_concurrency`), workflow run created (`_create_inbound_workflow_run`), quota (`authorize_workflow_run_start`), answer instructions with an expiring run-bound media URL (`ws_auth.build_media_ws_url`).
4. Carrier opens the media socket → `websocket_endpoint` → `_handle_telephony_websocket`: the token is verified before any database read, the run is claimed once.
5. Pipeline: `run_pipeline_telephony` (`api/services/pipecat/run_pipeline.py`) builds the Pipecat pipeline from `service_factory.py` (`create_stt_service`, `create_llm_service`, `create_tts_service`). Per call, a Silero analyzer shares one process-wide ONNX session and keeps its own state (`pipecat/src/pipecat/audio/vad/silero.py`); inference runs in a one-thread executor per analyzer, off the event loop (`vad_analyzer.analyze_audio`).
6. Events and teardown: `api/services/pipecat/event_handlers.py` (start, error, completion, usage), `voice_metrics` timers, slot release.
7. Transfers: the tool (`pipecat_engine_custom_tools.py`) stores a transfer in Redis, dials through the provider, and waits on the transfer events; each provider's `transfer-result` route authenticates and publishes one outcome (first wins).
8. Outbound is the mirror: `initiate_call` → provider `initiate_call` → the carrier answer URL → the same media path.

## Measured baseline (local, offline)

Command: `set -a; . api/.env.test; set +a; python scripts/bench_local.py --json out.json`.
Machine: macOS 27.0.1 arm64, 8 CPUs, Python 3.13.1, onnxruntime 1.24.4, SQLAlchemy 2.0.43,
local Docker PostgreSQL 17 (`max_connections` 100) and Redis 7.4. Pool for the run: 5 +
10 overflow. Peak process RSS 280–312 MB (includes the imported application).
Providers: none contacted. These are not caller-heard latencies and not STT/LLM/TTS numbers.

| Measurement | n | p50 | p95 | p99 |
|---|---|---|---|---|
| Media token mint / verify | 20,000 each | 0.002 ms | 0.002 ms | 0.003 ms |
| Silero analyzer construction, shared session (now) | 30 | 0.07–0.12 ms | 0.11 ms | 0.29 ms |
| ONNX `InferenceSession` load (what each call paid before reuse) | 10 | 24.7–25.2 ms | 29.1 ms | n/a (n=10) |
| Silero `voice_confidence`, one 32 ms frame, one thread | 2,000 | 0.013 ms | 0.014 ms | 0.019 ms |
| Concurrent VAD analyzers (6 streams, shared session) match their solo outputs | 6 | identical | | |
| PostgreSQL `select 1` through the pool, sequential | 300 | 1.04 ms | 1.91 ms | 2.99 ms |
| Pool saturation, 20 ms held, 5 concurrent x4 | 20 | 211 ms | 230 ms | 230 ms |
| Pool saturation, 15 concurrent x4 (pool limit 15) | 60 | 194 ms | 239 ms | 239 ms |
| Pool saturation, 30 concurrent x4 (2x the limit) | 120 | 238 ms | 346 ms | 347 ms, 0 errors |
| Redis `SET NX EX` (the transfer claim) | 300 | 0.16 ms | 0.47 ms | 1.35 ms |
| 200 simultaneous `SET NX` on one key | 200 | exactly 1 winner | | |
| API path, Cloudonix transfer-result refused (no I/O), in-process | 300 | 0.15 ms | 0.17 ms | 0.31 ms |
| API path, Twilio transfer-result unknown id (one Redis read), in-process | 300 | 0.57 ms | 1.00 ms | 1.93 ms |
| Memory held by queued audio frames (real `InputAudioRawFrame`, 20 ms of 16 kHz mono) | 5,000 | 1,036 bytes/frame = 0.05 MB/s = ~31 MB per 10-minute stall of one call | | |
| Event-loop scheduling lag, 8 DB workers looping for 10 s | ~965 | 0.18 ms | 0.55–0.67 ms | 3.7–4.7 ms (max 22–33 ms) |

Before/after, only where a comparison was actually measured: loading a Silero model per call
cost ~25 ms of CPU on the call path; sharing the session costs ~0.1 ms (≈250x). Earlier
phases measured 17 → 13 SQL statements for a first inbound delivery and 12 → 10 for a
redelivery on the test harness (`test_inbound_query_budget.py`).
The earlier "148 ms" Silero figure from dev logs was not reproduced.

Limits: one machine, small samples for the ONNX load (n=10), pool numbers depend on the 20 ms
hold I chose, in-process ASGI skips the network and TLS, the lag test has only DB load.
Not measured at all: STT first-partial/final, LLM first token, TTS first chunk, WebSocket
audio delivery and backpressure, call setup/teardown end to end, many concurrent calls, memory
per call, CPU per call. The existing `loadtest/` harness (Docker image, aiortc, a mock model
server, GitHub Actions) measures several of these and was **not run** here.

## Security changes made in this roadmap (local verified)

- Twilio, Telnyx and Cloudonix transfer-result routes authenticate before acting (earlier phases; re-checked: tests pass).
- Cloudonix inbound `X-CX-APIKey` check now fails closed and no longer logs key tails (11 tests).
- Wildcard `FORWARDED_ALLOW_IPS` removed: Hostinger compose requires an explicit value, Helm refuses empty and any `*`, root compose defaults to private ranges only (tests in `test_deploy_config.py`).
- Session tokens masked in the Cloudonix conference strategy logs; Telnyx dial logs no longer carry full numbers.
- Fire-and-forget tasks are held and their failures logged (`spawn`); shutdown cancels them before the shared HTTP session closes.
- Plivo V3: the implementation was compared with the published algorithm and the official SDK's `construct_get_url`/`construct_post_url`/`get_signature_v3` as read through a page summarizer (not byte-for-byte): URL without fragment, merged and sorted query, `?` and `.` rules, POST parameters sorted and concatenated without separators, `url.nonce` signed with HMAC-SHA256, Base64, comma-separated signatures. No difference found. A signature made with the main-account token (`X-Plivo-Signature-Ma-V3`) is checked against the configured token, so it is accepted only when that is the main account's token. Not exercised with a real Plivo request.
- A campaign CSV download no longer puts the signed storage URL in logs or in the error returned to the user (httpx puts the URL in its exception text), and it has explicit timeouts (connect 5 s, read 60 s, write 10 s, pool 5 s) instead of httpx's default (7 tests). The webhook-delivery client already passed its timeout on every request, so it needed no change.
- httpx logged `HTTP Request: <method> <full URL>` at INFO for every call, and the log redaction only knew `token=` and `api_key=`. Presigned-storage signatures, credentials and webhook secrets in query strings reached the logs. httpx and httpcore now log at WARNING and above (`quiet_http_client_loggers`), and the redaction also covers `signature`, `credential`, `security-token` (with the `x-amz-` and `x-goog-` prefixes), `sig`, `secret`, `password`, `access_token` and `apikey` (24 tests in `test_logging_config.py`). A secret in a query parameter with any other name would still be written by whatever logs a full URL.

## Local multi-call load test (WebRTC path, mocked AI)

`loadtest/last-local-run.md` is the saved report. The API ran from source (one uvicorn worker) against an isolated database and Redis db 5 (both removed afterwards); the language model, speech-to-text and speech-synthesis were `loadtest/mock_ai.py`; callers were `loadtest/loadgen.py` (aiortc, the website-widget path) on the same laptop, speaking a clip made with macOS `say`. 30 s calls, one utterance every 8 s. Nothing paid or external was contacted.

| Concurrent calls | Success | First bot audio p50 / p95 | API CPU (plateau, % of one core) | RSS (plateau) | Event-loop lag p95 |
|---:|---:|---:|---:|---:|---:|
| 1 | 100% | 1.13 / 1.13 s | 20% | 120 MiB | 16 ms |
| 5 | 100% | 1.13 / 1.16 s | 48% | 146 MiB | 2 ms |
| 10 | 100% | 1.10 / 6.46 s | 85% | 235 MiB | 2 ms |
| 20 | 100% | 1.15 / 6.79 s | 171% | 170 MiB | 17 ms |

A first run of the same stages: p95 1.1 / 1.2 / 6.4 / 2.1 s (so the tail moves between runs). In every stage the median stayed at 1.1 s; the slow part is one call at 10 concurrent and three at 20 (2.8, 6.8 and 7.0 s). Against the harness's own pass line (>=99% success, loop lag p95 < 100 ms, first-audio p95 < 3 s), 1 and 5 pass and 10 and 20 do not, on the first-audio tail alone. The event loop was not the bottleneck (lag stayed under 20 ms), the callers share the CPU, and the cause of the tail was not established. After the runs: 0 active calls, no concurrency keys left in Redis, 0 ERROR lines in the API log. The 513 warnings were per-call: "No video transceiver", "Media stream error while reading the audio", "Failed to write audio frame", "Data channel not established" (the generator opens no data channel), and 2 from the seed step's template generation against the mock.
Limits: RSS on macOS leaves out compressed memory, so memory is a lower bound and the "RAM per call" slope in the saved report should be ignored; 20 calls is the largest stage; the mock answers faster and more regularly than real providers; no TLS, no carrier leg, no telephony media socket (this is the browser WebRTC path, not the carrier path).

## Findings not fixed (with reasons)

- Pipecat's input audio queue (`transports/base_input.py`, `_audio_in_queue`) and most frame queues are unbounded `asyncio.Queue()`s. A consumer that stalls lets audio accumulate. Measured with real `InputAudioRawFrame` objects (`bench_queue_memory`, 5,000 frames): 1,036 bytes per queued 20 ms frame, so ~0.05 MB per second and ~31 MB for a 10-minute stall of one call (20 such calls: ~620 MB). Bounding it means either dropping audio or pushing backpressure into the carrier socket; both change upstream framework behaviour and were deliberately not done. Needs a design and a load test.
- `ui/node_modules` on this machine is stale: it has `eslint-config-next` 15.3.3 while `package.json` requires ^16.4.2, which is why `npm run lint` failed here. The repo's lint is fine (clean install passes); run `cd ui && npm ci`.
- Telnyx conference creation and caller hangup are at-most-once, not exactly-once; an ambiguous timeout is reported as failure and not retried.
- STT/LLM/TTS: no optimization was attempted. Without provider credentials there is no baseline to improve on, and changing prompts, segmentation or turn detection blind would risk the quality the work must not lose.

## Staging validation and operator actions

See `STAGING_VALIDATION.md` (preflight, per-provider steps, results table: all NOT RUN).
Operator inputs still required: the real proxy address/CIDR (`FORWARDED_ALLOW_IPS`,
`web.forwardedAllowIps`); the Postgres `max_connections` and the maximum replica counts of
each environment (run the preflight with `--max-web-replicas`); carrier staging accounts,
numbers and a test budget; confirmation that Cloudonix keeps `?token=` and sends the key
stored as `bearer_token`; that Telnyx echoes `client_state`.

## Cost

No figure is given: no verified provider pricing is available here and no real usage was measured.
`scripts/cost_estimate.py` turns your own numbers into an estimate (calls per day, minutes per call,
carrier and speech-to-text price per minute, speech-synthesis price per 1,000 characters, language-model
prices per million tokens and tokens per minute). It ships no prices and refuses to run without
every input; its output is labelled an estimate and repeats the inputs (14 tests). Measured usage
per minute (tokens, characters) can only come from a staging or production run with real providers.

## Validation executed

| Check | Command | Result |
|---|---|---|
| Backend suite | `set -a; . api/.env.test; set +a; PATH=$PATH:/usr/local/bin python -m pytest api/tests -q -p no:cacheprovider` | **5900 passed, 2 skipped, 0 failed** (7m03s). Docker-gated tests (Helm render, compose render, nginx lab, fresh-database migration) ran because Docker was reachable. Two earlier runs this roadmap had failures caused by my own changes (`spawn` passing `name=None` to a `create_task` wrapper): fixed in `spawn`, tests unchanged |
| Ruff | `ruff format --check api scripts/bench_local.py scripts/staging_preflight.py scripts/cost_estimate.py`; `ruff check --select I,F401,F821 ...` | 991 files already formatted; all checks passed. (`loadtest/` is not covered by the repo's ruff run and has an old import-order finding of its own) |
| Migrations | backend suite (one head, fresh database reaches the schema) and `alembic upgrade head` on an empty database during the load test | passed; head `b7d3e9f1c2a4` |
| Helm, compose, nginx | `test_deploy_config.py`, `test_nginx_token_logging.py` inside the suite | passed |
| Upstream Pipecat tests | `cd pipecat; python -m pytest tests/test_base_output_transport.py tests/test_frame_processor.py tests/test_frame_queue.py tests/test_frames_interruptible.py tests/test_idle_frame_processor.py tests/test_pipeline.py tests/test_silero_vad.py tests/test_stt_service.py tests/test_task_manager.py tests/test_tts_interruptible_service.py tests/test_turn_start_vad_state.py tests/test_user_idle_controller.py tests/test_user_turn_controller.py tests/test_user_turn_start_strategy.py tests/test_user_turn_stop_strategy.py tests/test_vad_controller.py tests/test_base_smart_turn_buffer.py tests/test_deepgram_stt.py tests/test_deepgram_tts.py tests/test_cartesia_stt.py tests/test_cartesia_tts.py` (plus `test_base_input_transport.py` and `test_vad_processor.py`, 10 passed, run separately) | 274 passed. They use the submodule as modified (including `silero.py`). Provider services are exercised with the framework's own fakes, not live providers |
| UI (clean `npm ci` from the lockfile, in a scratch copy) | `npm run lint` / `npx tsc --noEmit` / `npx vitest run` / `NODE_OPTIONS=--max-old-space-size=6144 npm run build` | lint: no warnings or errors (exit 0); tsc exit 0; vitest 57 files, 265 tests passed (after supplying `docs/api-reference/openapi.json` where the test looks for it relative to `ui/`); build exit 0. With the stale `ui/node_modules` of this machine: lint fails (outdated `eslint-config-next`), tsc and vitest pass; build with Node's default heap runs out of memory |
| Local benchmark | `python scripts/bench_local.py` | ran three times (one before the VAD-frame and queue additions); numbers above. Timings vary between runs on this laptop when other work is running (for example `select 1` p50 1.0 ms vs 1.9 ms), so only same-condition runs are comparable |
| Local multi-call load test | `loadtest/run.py --pid` (see section above) | 1/5/10/20 concurrent calls, 100% success, tail latency finding |
| Staging preflight | `python scripts/staging_preflight.py` | run only against the local dev stack to prove the tool; FAILs there are expected (local OSS mode, no secret). **Not a staging result** |
| Cost estimator | `api/tests/test_cost_estimate.py` | 14 passed (arithmetic only; no prices) |

Providers: Plivo, Twilio, Telnyx, Cloudonix, Vonage, Exotel, Vobiz and ARI were tested only with
mocks and local fixtures. None was tested in real staging. STT, LLM and TTS providers were not
called at all.

## Working tree

Branch `feat/rebrand-ringent`, everything committed and pushed (HEAD `5cd9a2e5`), and the
`pipecat` submodule has its `src/pipecat/audio/vad/silero.py` change committed (`edcd4780e`) and on the submodule's `origin/main`; the parent repo's pointer commit `2c88f48f` and the rest of this work (`5cd9a2e5`) are pushed on `feat/rebrand-ringent`, not merged into the parent `main`. Nothing was
committed, pushed or deployed. Files created or edited by this consolidated roadmap:
`api/utils/background_tasks.py` (new), its use in `api/services/pipecat/event_handlers.py`,
`api/services/pipecat/run_pipeline.py`, `api/services/telephony/ari_manager.py`,
`api/services/filesystem/local.py`; `api/app.py` (shutdown hook);
`api/services/telephony/providers/cloudonix/provider.py` (inbound check) and `strategies.py`
(log masking); `docker-compose.yaml`, `deploy/hostinger/docker-compose.yaml`,
`deploy/hostinger/.env.example`, `deploy/helm/ringent/values.yaml`,
`templates/_helpers.tpl`, `templates/web-deployment.yaml`, `examples/*.yaml`;
tests `test_background_tasks.py`, `telephony/cloudonix/test_inbound_verification.py`, and
additions to `test_deploy_config.py` and `test_nginx_token_logging.py`;
`scripts/bench_local.py`, `scripts/cost_estimate.py` (new); `api/services/campaign/sources/csv.py`, `api/logging_config.py` (log fixes) with `test_csv_source_download.py`, `test_logging_config.py`, `test_cost_estimate.py`; `loadtest/run.py`, `loadtest/requirements.txt`, `loadtest/last-local-run.md`; `UI`: nothing; this file; `PRODUCTION_CHECKLIST.md`; `CHANGELOG.md`. Everything else in the
tree is inherited from the earlier phases and was left as it was.
