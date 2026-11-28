# 07. Reliability and performance

Scope: what can fail, what the system does when it does, which deadlines and retry rules apply, how an operator sees
it, which numbers were measured and how far they can be trusted, and how to size an install. Labels follow the
[README](README.md): **Implemented**, **Tested**, **Measured (local)**, **Not verified live**, **Proposal**.

**Important limit of this whole document:** no real carrier call and no real speech or language-model provider has
ever been exercised (`STAGING_VALIDATION.md`: every result is NOT RUN). All latency numbers below are server-side
and local. None of them is "what the caller hears". Nothing here is an SLO that has been met; the SLO section is a
proposal.

## 1. Design stance

| Principle | How it shows in the code | Label |
|---|---|---|
| Never place a call twice because of a timeout | A provider timeout after a request was sent is reported as "outcome unknown, not retryable" (HTTP 504 on the test-call route). Provider REST requests are never retried automatically. | Implemented, Tested |
| A duplicate webhook must not start a second call | Durable claim `inbound_call_claims` (lease 30 s); the duplicate gets the same call back and takes no slot or quota. | Implemented, Tested |
| First outcome wins | Transfer results are decided once (Redis one-time claims); late or repeated callbacks change nothing. | Implemented, Tested |
| Fail closed at trust boundaries | Missing or wrong signature, key or token is refused; a production deployment without a strong media-token secret does not start. | Implemented, Tested |
| Shared state has an expiry | Concurrency slots, transfer keys, claims and run mappings all expire, so a crashed process cannot hold a resource forever. | Implemented |
| Nothing is dropped silently | Fire-and-forget tasks are kept alive and their failures logged; cancelled at shutdown before the shared HTTP session closes. | Implemented, Tested |
| Invalid configuration stops the process | `PROVIDER_HTTP_*`, `DB_POOL_*`, `INBOUND_*` values are range-checked at import. | Implemented, Tested |

## 2. Deadlines, retries and idempotency

### 2.1 Deadlines (all configurable, defaults shown)

| Call | Setting | Default | Range |
|---|---|---|---|
| Provider REST: connect | `PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS` | 3 s | 0.5 to 60 |
| Provider REST: lookups | `PROVIDER_HTTP_TIMEOUT_SECONDS` | 10 s | 1 to 120 |
| Provider REST: actions (place a call, transfer) | `PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS` | 20 s | 1 to 120 |
| Provider HTTP pool | `PROVIDER_HTTP_POOL_LIMIT` / `_PER_HOST` | 100 / 50 | 1 to 2000 |
| Database pool wait | `DB_POOL_TIMEOUT_SECONDS` | 30 s | 1 to 120 |
| Database pool size | `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | 5 / 10 | 1 to 100 / 0 to 200 |
| Pool connection recycle | `DB_POOL_RECYCLE_SECONDS` | off (-1) | -1 or 30 to 86400 |
| Warm connections at start | `DB_POOL_WARM_CONNECTIONS` | 0 | 0 to pool size |
| Inbound claim lease | `INBOUND_CLAIM_LEASE_SECONDS` | 30 s | 5 to 600 |
| Wait for an in-progress duplicate | `INBOUND_DUPLICATE_WAIT_SECONDS` | 3 s | 0 to 30 |
| Media socket token lifetime | `TELEPHONY_WS_TOKEN_TTL_SECONDS` | 300 s | 30 to 3600 |
| Deleted-agent retention | `DELETED_AGENT_RETENTION_DAYS` | 30 days | 1 to 365 |
| Campaign CSV download | fixed in code | connect 5, read 60, write 10, pool 5 (s) | n/a |
| Campaign claim timeout | `CAMPAIGN_PROCESSING_CLAIM_TIMEOUT_SECONDS` | 360 s | constant |

Redis (ARQ and the application client) retries on connection errors and timeouts (`retry_on_timeout`,
`retry_on_error` for connection and timeout errors, `api/tasks/arq.py`). **Implemented.**

### 2.1a Knowledge documents

A document job claims a queued document first, so a repeat job does nothing. Passages are replaced in one transaction. A job cut
off by its timeout marks the document failed; `sweep_stuck_knowledge_documents` (every 10 minutes) fails those whose job was lost (30 minutes
processing, 60 minutes queued), and `POST /knowledge-base/documents/{uuid}/reprocess` queues a failed one again. Delete takes a document out
of retrieval at once and keeps it for `DELETED_DOCUMENT_RETENTION_DAYS`, restorable. `purge_deleted_knowledge_documents` (daily) then
removes the file and then the row and passages; if storage refuses, the row stays with `purge_error`, listed by `GET /knowledge-base/deleted`, and the
next run tries again. A document whose update failed keeps serving its previous version on purpose. **Implemented; tested on a real database with storage faked.**

### 2.1b Writes to outside systems

`external_operations` records each write before it is sent. Protection is at-most-once. Outcomes: repeat returns the stored result; certain failure may be retried; no answer stays `uncertain` for
the rest of the run, including after a worker restart (a `started` row older than 5 minutes turns uncertain). Nothing clears an uncertain row automatically: a person checks the other system. Requires migration `d1a7c3e9f5b2`.
Tested on a real database with fake writers; never against real Cal.com, WhatsApp, a CRM or a remote MCP server.

### 2.2 Retry and idempotency matrix

| Operation | Retried automatically? | Duplicate-safe by | Residual risk |
|---|---|---|---|
| Inbound call webhook (carrier retries) | Carrier decides | `inbound_call_claims` + Redis slot; replay returns the original answer | Carrier retry rules per provider are **Not verified live** |
| Place an outbound call (provider REST) | No | Unknown outcome is surfaced to the user, not retried | User must check the call list before trying again |
| Media WebSocket connect | Carrier decides | Run is claimed once; token bound to one run and expires | Token rewritten by a proxy shows as close code 4401 |
| Transfer result callbacks | Carrier decides | Authenticated, first outcome wins, one-time command claims | Telnyx conference creation and caller hangup are at-most-once; an ambiguous timeout is reported as failure and not retried |
| Webhook delivery to customers | Yes, through ARQ and a 5-minute sweep | Delivery rows are re-enqueued when overdue | Customer endpoint must tolerate repeats |
| Billing of a finished call | Yes, 10-minute sweep | `sweep_unbilled_workflow_runs` picks completed runs that were never billed | Billing is reconciled, not exactly-once by construction; see 04 |
| Campaign dispatch | Yes (campaign retry config, circuit breaker) | Claims with a 360 s timeout; stale claims recovered every minute | A crash mid-dispatch can delay a lead, not duplicate it, because the claim must expire first |
| Deleted-agent purge | Yes (next day) | Per-agent row-locked transaction; storage delete failure leaves the row for the next run | A file that cannot be deleted blocks that agent's purge until it can |
| Speech and language provider calls | Inside each provider SDK | Not counted by Ringent | Reported as `category=connectivity` in `ringent_provider_errors_total` |

### 2.3 Background sweeps

| Job | Schedule | Repairs |
|---|---|---|
| `sweep_webhook_deliveries` | every 5 min (also at startup) | Delivery whose ARQ job was lost (worker restart, Redis flush) |
| `sweep_inactive_text_chat_sessions` | every `TEXT_CHAT_INACTIVITY_SWEEP_INTERVAL_MINUTES` (also at startup) | Text chats have no disconnect event; closes stale ones so transcript and integrations finish |
| `sweep_unbilled_workflow_runs` | every 10 min (also at startup) | Completed calls whose completion job was lost or failed to bill |
| `purge_deleted_workflows` | daily 03:15 | Agents past the restore window, with calls and recordings |
| Campaign stale check | every 60 s (orchestrator loop) | Stale campaign claims, stale dispatches |
| Concurrency stale cutoff | on every acquire and count | Slots older than 20 minutes (`stale_call_timeout = 1200`) |

ARQ runs at most 10 jobs at once per worker (`max_jobs = 10`). **Implemented.**

## 3. Failure modes and effects

```mermaid
flowchart TD
    F1["Redis down"] --> E1["New calls cannot take a slot;<br/>transfers cannot claim;<br/>ARQ jobs wait;<br/>autoscale metric answers 503 (not 0)"]
    F2["PostgreSQL down or pool exhausted"] --> E2["Webhooks and API fail;<br/>live calls continue until they need the DB;<br/>checkout_timeout counted"]
    F3["API worker crash"] --> E3["Live calls on it drop;<br/>slots expire after 20 min;<br/>carrier retries webhook"]
    F4["ARQ worker crash"] --> E4["Jobs lost; sweeps re-enqueue<br/>deliveries and billing"]
    F5["Provider slow or down"] --> E5["Deadline then 504 or provider error;<br/>no auto retry; circuit breaker for campaigns"]
    F6["Object storage down"] --> E6["Recordings and downloads fail;<br/>purge keeps the row and retries"]
```

| # | Failure | What the code does | What the user or operator sees | Recovery | Label |
|---|---|---|---|---|---|
| 1 | Redis unavailable | Slot acquire and transfer claims cannot proceed; `/health/autoscale-metric` answers **503**, not 0, so KEDA holds the current replica count instead of scaling down | Calls refused or fail at setup; autoscaler holds | Redis returns; slots expire on their own; pending ARQ jobs resume | Implemented, Tested (autoscale 503) |
| 2 | PostgreSQL unavailable | API routes fail; media socket verifies the token before any DB read, so a bad token never costs a query | 5xx; `ringent_db_pool_events_total{event="checkout_timeout"}` rises | Restore DB; pool reconnects (`invalidate` event counts dropped connections) | Implemented |
| 3 | Pool exhausted (load) | Callers queue up to `DB_POOL_TIMEOUT_SECONDS` | Latency rises; at 2x the pool limit a local test saw p99 347 ms and 0 errors (section 6) | Raise pool only after checking the connection budget (section 7) | Measured (local) |
| 4 | API worker killed | Live calls on that process end; Redis slot stays until released or 20-minute stale cutoff | Calls cut; `ringent_active_calls` drops | Carrier webhook retry on new calls; stale slot expires | Implemented |
| 5 | Rolling deploy | Old workers drain: poll `/health/active-calls` per worker, SIGTERM only at zero; Helm `terminationGracePeriodSeconds` 1260 s covers a full 20-minute call | No cut calls if drain finishes | `scripts/rolling_update.sh` (VM), preStop hook (Kubernetes) | Implemented. Zero-downtime on a real deployment: **Not verified live** |
| 6 | ARQ worker killed | In-flight job lost | Missing webhook, completion or billing for a short time | Sweeps (5 and 10 minutes) re-enqueue; run_at_startup catches up | Implemented |
| 7 | Carrier sends webhook twice | Second delivery gets the first answer, no slot, no quota | One call, one run row | None needed | Implemented, Tested |
| 8 | Provider REST timeout | `ProviderHttpTimeout`: 504 "may have started, check the call list" or "never left" | Error toast with exact wording | User checks calls; no automatic retry | Implemented, Tested |
| 9 | Speech or language provider fails mid-call | Provider error recorded with a fixed category; call ends or the pipeline reports the error | `ringent_provider_errors_total`, call termination reason | Operator switches model/key; no automatic failover | Implemented (no failover) |
| 10 | Pipecat queue grows (consumer stalls) | Input queue is **unbounded** | ~31 MB per 10-minute stall of one call (measured); 20 such calls ~620 MB | Known gap, not fixed: bounding means dropping audio or pushing backpressure into the carrier socket | Measured (local); **Open item** |
| 11 | Media token expired or altered | Refused with 4401 before any DB read | Call connects then closes; log line without the token | Check the proxy preserves the path; see `STAGING_VALIDATION.md` step 6 | Implemented. Behaviour with a real carrier: **Not verified live** |
| 12 | Cloudonix drops `?token=` on the transfer callback | Callback is rejected (404) and the transfer times out; the check is **not** relaxed | Log line "missing or invalid capability token" | Fallback in `PRODUCTION_CHECKLIST.md` (token in the path) | Implemented; whether it happens: **Not verified live** |
| 13 | Telnyx does not echo `client_state` | Answer is refused unless the leg id matches; transfer times out | Transfer fails after timeout | Check payloads in staging | Implemented; **Not verified live** |
| 14 | Object storage delete fails during purge | Row kept, error logged | Agent stays in "Deleted" until the next night | Fix storage; next run retries | Implemented, Tested |
| 15 | Worker restart during shutdown | Background tasks cancelled before the shared HTTP session closes | No "session closed" error floods | None needed | Implemented, Tested |
| 16 | Campaign failure rate high | Circuit breaker (sliding window in Redis) pauses the campaign | Campaign paused with recent failure list | Operator reviews and resumes | Implemented, Tested |
| 17 | Wallet empty or quota exceeded | Call refused with one short polite sentence to the caller; owner emailed once at low balance and once at refusal | Overview warning | Top up | Implemented, Tested |

## 4. Observability

### 4.1 Health endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v1/health` | none | Liveness and deployment info for the UI and load balancer |
| `GET /api/v1/health/active-calls` | `X-Ringent-Devops-Secret` | Calls on **this worker**, plus event-loop lag p95 and max; the drain signal for deploys |
| `GET /api/v1/health/autoscale-metric?buffer=N` | `X-Ringent-Devops-Secret` | Fleet-wide active calls plus a warm buffer for KEDA; **503** if Redis cannot be read |
| `GET /api/v1/metrics` | `X-Ringent-Devops-Secret` | Prometheus text, per process; 404 when off; shipped nginx always answers 404 publicly |

### 4.2 Metrics (off by default: `ENABLE_PROMETHEUS_METRICS=true`)

Metrics live in each worker's memory. Prometheus must scrape **every worker port** (`8000`, `8001`, ...), never the load
balancer. Full definitions and exactly where each timer starts and stops are in `docs/developer/observability.mdx`;
the summary:

| Question | Metric | Notes |
|---|---|---|
| How long until the bot answers after the caller stops? | `ringent_response_latency{kind="user_to_bot"}` | From the VAD's decision to the first audio chunk taken by the output transport. **Not** the caller's ear. |
| Is a speech or language service slow? | `ringent_ai_latency{service,model,kind}` | `ttfb`, `ttfa`, `ttfat` |
| Is call setup slow? | `ringent_call_setup_latency{stage}` | `inbound_webhook`, `run_created_to_media_connected`, `media_accepted_to_pipeline_ready`, `client_connected_to_greeting` |
| Does barge-in work? | `ringent_interruption_latency` | Server side only |
| Are carriers or provider APIs failing? | `ringent_provider_http_requests_total{provider,policy,outcome}`, `ringent_provider_http_duration` | `connect_timeout`, `read_timeout`, `total_timeout`, `rate_limited`, `http_5xx`, ... |
| Why do calls end? | `ringent_call_terminations_total{reason,outcome}` | `completed`, `failed`, `timed_out` |
| Why are calls refused? | `ringent_call_rejections_total{stage,reason,provider}` | Fixed reason list |
| Are duplicates arriving? | `ringent_inbound_idempotency_total{outcome,provider}` | `first`, `duplicate_replayed`, `claim_lost`, ... |
| Is the database the bottleneck? | `ringent_db_pool_wait`, `ringent_db_connection_hold`, `ringent_db_query_duration`, `ringent_db_pool_connections{state}`, `ringent_db_pool_events_total` | `checkout_timeout` is the alarm |
| Is the event loop blocked? | `ringent_event_loop_lag_seconds{quantile}` | 0.95 and max over about a minute |
| How busy is the worker? | `ringent_active_calls` | Per process |
| Are tools slow? | `ringent_tool_duration` | Tool names are not labels (privacy) |

Privacy rule: labels never hold a run id, organization, user, phone number, transcript, prompt, tool name or error text.
Logs carry `run_id` and phone numbers keep only the last two digits. Traces go through OpenTelemetry to Langfuse with
`ringent.org_id` and per-turn latency.

A ready Prometheus and Grafana setup is in `deploy/observability` (dashboard "Ringent runtime"). Tests check that every
dashboard query uses a real metric and label; nobody has yet looked at the panels with data from real calls. **Implemented;
panel usefulness Not verified live.**

### 4.3 Suggested alerts (**Proposal**, thresholds are starting points to tune after real calls)

| Alert | Expression idea | Why |
|---|---|---|
| DB pool starving | `rate(ringent_db_pool_events_total{event="checkout_timeout"}[5m]) > 0` | Callers are giving up |
| Pool near limit | `ringent_db_pool_connections{state="in_use"} / ignoring(state) ringent_db_pool_connections{state="limit"} > 0.8` for 5 min | Headroom gone |
| Event loop blocked | `ringent_event_loop_lag_seconds{quantile="0.95"} > 0.1` for 2 min | Audio will glitch; same line the load-test harness uses (100 ms) |
| Provider failing | share of `outcome!="ok"` in `ringent_provider_http_requests_total` over 5 min | Carrier or API outage |
| Calls failing | `ringent_call_terminations_total{outcome="failed"}` share | Quality regression |
| Setup slow | p95 of `ringent_call_setup_latency{stage="inbound_webhook"}` | Carriers time out if the answer is slow |
| Webhook backlog | pending `webhook_deliveries` older than 10 min (SQL) | Sweep not running |
| Unbilled runs | completed runs without billing older than 30 min (SQL) | Billing sweep not running |

## 5. Capacity model

### 5.1 Where the resources go (per process)

| Resource | Per unit | Source |
|---|---|---|
| Database connections | `(uvicorn workers + ARQ workers + ARI manager + campaign orchestrator) x (DB_POOL_SIZE + DB_MAX_OVERFLOW)` must stay below PostgreSQL `max_connections` | `api/constants.py` comment; `docs/deployment/scaling` |
| Concurrent calls per org | Redis sorted set of slots, 20-minute stale cutoff | `api/services/call_concurrency/rate_limiter.py` |
| ARQ concurrency | 10 jobs per worker | `api/tasks/arq.py` |
| Memory of queued audio | 1,036 bytes per 20 ms frame, about 0.05 MB per second per stalled call | Measured (local) |
| CPU per call | Not established; local mocked-AI test showed 20% of one core at 1 call and 171% at 20 calls (browser path, callers on the same laptop) | Measured (local), weak |

### 5.2 Method to size an install (**Proposal**, follow it with real numbers)

1. Decide target concurrent calls `C` and the longest call (default cap is 20 minutes; Helm grace period is 1260 s).
2. Run `scripts/staging_preflight.py` with the intended replica counts; it reads the real `max_connections` and prints the
   worst-case connection budget.
3. Run 20 or more real staging calls with default settings and read the metrics in section 4. Do not change pool sizes or
   timeouts before the baseline.
4. Derive calls per worker from `ringent_event_loop_lag_seconds` p95 staying under 100 ms and first-audio p95 staying
   within the target; add workers (each on its own port) rather than raising per-worker load.
5. Autoscale on `/health/autoscale-metric` (KEDA): `desiredPods = ceil((fleet calls + buffer) / K)`, with `K` taken from
   step 4, never guessed.
6. Re-check the connection budget after every replica change; raise Postgres `max_connections` or add a pooler before
   raising replicas.
7. Use `scripts/cost_estimate.py` with your own provider prices (it ships none).

Cost: no figure is given anywhere in this repository because no verified provider pricing or measured usage exists.

## 6. Measured numbers (local) and what they mean

Source: `scripts/bench_local.py` and `RELEASE_READINESS.md`. Machine: macOS arm64, 8 CPUs, Python 3.13.1,
onnxruntime 1.24.4, PostgreSQL 17 (`max_connections` 100) and Redis 7.4 in Docker, pool 5 + 10 overflow. No provider
was contacted. **These are not caller-heard latencies and not STT, LLM or TTS numbers.**

| Measurement | n | p50 | p95 | p99 |
|---|---|---|---|---|
| Media token mint / verify | 20,000 each | 0.002 ms | 0.002 ms | 0.003 ms |
| Silero analyzer construction (shared session) | 30 | 0.07 to 0.12 ms | 0.11 ms | 0.29 ms |
| ONNX session load (what each call paid before reuse) | 10 | about 25 ms | 29.1 ms | n/a |
| Silero inference, one 32 ms frame | 2,000 | 0.013 ms | 0.014 ms | 0.019 ms |
| PostgreSQL `select 1` through the pool | 300 | 1.04 ms | 1.91 ms | 2.99 ms |
| Pool saturation, 2x the limit (30 concurrent x4) | 120 | 238 ms | 346 ms | 347 ms, 0 errors |
| Redis `SET NX EX` | 300 | 0.16 ms | 0.47 ms | 1.35 ms |
| 200 simultaneous `SET NX` on one key | 200 | exactly 1 winner | | |
| Transfer-result refusal path, in process | 300 | 0.15 ms | 0.17 ms | 0.31 ms |
| Event-loop lag with 8 DB workers looping for 10 s | about 965 | 0.18 ms | 0.55 to 0.67 ms | 3.7 to 4.7 ms (max 22 to 33 ms) |

Measured improvements: sharing the Silero session replaced about 25 ms of CPU per call with about 0.1 ms; a first inbound
delivery went from 17 to 13 SQL statements and a redelivery from 12 to 10 (asserted by `test_inbound_query_budget.py`).

### Local multi-call load test (browser WebRTC path, mocked AI)

One uvicorn worker, mocked LLM, STT and TTS (`loadtest/mock_ai.py`), callers from the same laptop, 30 s calls.

| Concurrent calls | Success | First bot audio p50 / p95 | API CPU (% of one core) | RSS | Loop lag p95 |
|---:|---:|---:|---:|---:|---:|
| 1 | 100% | 1.13 / 1.13 s | 20% | 120 MiB | 16 ms |
| 5 | 100% | 1.13 / 1.16 s | 48% | 146 MiB | 2 ms |
| 10 | 100% | 1.10 / 6.46 s | 85% | 235 MiB | 2 ms |
| 20 | 100% | 1.15 / 6.79 s | 171% | 170 MiB | 17 ms |

Read it honestly: median stayed at 1.1 s; the p95 at 10 and 20 calls failed the harness's own 3 s line because of one call
(10) and three calls (20) with a 2.8 to 7 s first audio. The event loop was not the bottleneck and the cause of the tail was
**not established**. Callers shared the CPU, macOS RSS is a lower bound, 20 calls is the largest stage, there is no TLS, no
carrier leg and no telephony media socket. After the runs: 0 active calls, no leftover concurrency keys, 0 ERROR lines.

### Not measured at all

STT first partial and final, LLM first token, TTS first chunk, WebSocket audio delivery and backpressure, end-to-end call
setup with a carrier, many concurrent real calls, memory and CPU per real call, audio at the caller's ear.

## 7. Known gaps and the plan to close them

| Gap | Effect | Next step | Where tracked |
|---|---|---|---|
| Unbounded Pipecat audio queues | Memory grows if a consumer stalls (~31 MB per 10 min per call) | Design a bound (drop vs backpressure), then load test | `RELEASE_READINESS.md`, `PRODUCTION_CHECKLIST.md` |
| No real-carrier validation | Token, signature and callback behaviour with real Plivo, Twilio, Telnyx, Cloudonix is unproven | Run `STAGING_VALIDATION.md` | `STAGING_VALIDATION.md` |
| Vonage, Exotel, Vobiz, Asterisk ARI never exercised live | Must not be called validated | Per-provider staging run | `STAGING_VALIDATION.md` |
| First-audio p95 tail under local load | Unexplained slow calls at 10 and 20 concurrent | Repeat with real providers on server-class hardware | `RELEASE_READINESS.md` |
| No automatic failover between speech or language providers | A provider outage ends affected calls | Product decision first | Open |
| At-most-once Telnyx conference and hangup | An ambiguous timeout is reported as failure | Observe in staging before deciding on retries | `RELEASE_READINESS.md` |
| Zero-downtime deploy untested on a real cluster | Drain logic is tested, not the environment | Rolling update rehearsal in staging | `PRODUCTION_CHECKLIST.md` |
| Dashboard never seen with real data | Panel shape unproven | Review after first real calls | `docs/developer/observability.mdx` |

## 8. Proposed service levels (**Proposal**, not commitments)

These are targets to adopt only after the baseline in section 5.2 exists. None has been met or measured against real
providers.

| Indicator | Candidate objective | Measured by |
|---|---|---|
| Call setup success | 99.5% of answered carrier webhooks reach `pipeline_ready` | `ringent_call_events_total`, `ringent_call_rejections_total` |
| First bot audio after the caller stops (server side) | p95 under 3 s (the load-test harness line) | `ringent_response_latency` |
| Barge-in | p95 bot audio stop under 500 ms server side (to be set after measuring) | `ringent_interruption_latency` |
| Event-loop lag | p95 under 100 ms | `ringent_event_loop_lag_seconds` |
| Calls cut by deploys | 0 when the drain completes inside the grace period | `ringent_call_terminations_total` by reason |
| Billing reconciliation | every completed call billed within 30 minutes | SQL on `workflow_runs` |
| Webhook delivery | 99% delivered within 10 minutes | delivery rows |

## 9. Verification already in place

| Check | Command or file | Result at last run |
|---|---|---|
| Backend tests | `api/tests` | 5,913 passed |
| UI tests | `ui/` (vitest) | 285 passed |
| Local benchmark | `python scripts/bench_local.py --json out.json` | Section 6 |
| Load test | `loadtest/run.py` (with `--pid` for a local API) | Section 6 |
| Readiness check | `python scripts/staging_preflight.py --api-url ...` | Written and tested; **not run against staging** |
| Staging plan | `STAGING_VALIDATION.md` | All NOT RUN |
