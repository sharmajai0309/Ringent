# Ringent Developer Guide

This is the maintainer guide for Ringent. It explains the runtime boundaries,
data ownership rules, extension seams, and operational constraints that future
developers need to preserve. End-user documentation is in `docs/`.

## 1. Product in one paragraph

Ringent is a multi-tenant voice-AI platform. Organizations create versioned
conversation workflows and execute them as browser WebRTC conversations, text
chats, inbound telephone calls, outbound test calls, and bulk campaigns. A
Pipecat pipeline handles the live conversation. PostgreSQL keeps durable state,
Redis coordinates work, MinIO/S3 stores artifacts, and ARQ performs durable
post-call/background work.

The central invariant is:

> A workflow run executes a pinned workflow definition, never a mutable draft.

## 2. Architecture

```mermaid
flowchart TB
    UI["Next.js UI\nui/"] -->|REST / WebSocket| API["FastAPI\napi/app.py"]
    Carrier["Carriers / PBX"] -->|webhook + media socket| API
    API --> Routes["routes\nHTTP/WebSocket adapters"]
    Routes --> Services["services\ndomain + live runtime"]
    Services --> DB["db clients"]
    DB --> PG[("PostgreSQL + pgvector")]
    Services --> Redis[("Redis\nARQ, rate limits, pub/sub")]
    Services --> Storage[("MinIO / S3")]
    API --> Worker["ARQ worker"]
    Worker --> Services
    Services --> External["LLMs, STT/TTS, CRM, carriers, webhooks"]
```

Ringent is a **modular monolith with asynchronous workers and plugin
registries**. It is not a collection of independently deployed domain services.

- FastAPI hosts the REST, WebSocket, and real-time runtime surfaces.
- PostgreSQL is the durable source of truth.
- Redis is coordination infrastructure, never the sole source of customer data.
- ARQ moves slow, retryable work off request and live-call paths.
- Telephony providers and integrations are self-registering extension points.

## 3. Repository map

| Path | Responsibility |
|---|---|
| `api/app.py` | FastAPI app, lifespan, middleware, router and MCP mounts |
| `api/routes/` | HTTP/WebSocket boundary handlers |
| `api/services/` | Domain orchestration, real-time runtime, external adapters |
| `api/db/` | Models, migrations-facing schema, data-access clients |
| `api/schemas/` | Pydantic API request/response types |
| `api/tasks/` | ARQ jobs and worker configuration |
| `api/alembic/` | Schema migration revisions |
| `api/services/pipecat/` | Live voice pipeline construction and event handling |
| `api/services/telephony/` | Shared telephony contracts/configuration/factory |
| `api/services/telephony/providers/` | Provider-local adapters and optional routes |
| `api/services/integrations/` | Self-registering integration packages |
| `ui/src/app/` | Next.js App Router pages |
| `ui/src/components/` | Reusable and feature-specific React components |
| `ui/src/client/` | Generated OpenAPI SDK; never hand-edit |
| `docs/` | Mintlify end-user/deployment docs |
| `scripts/` | Development, migration, and deployment scripts |

## 4. Scoped instructions are mandatory

Read the applicable `AGENTS.md` before editing:

- Root `AGENTS.md` for repository-wide conventions.
- `api/AGENTS.md` for backend architecture and tenant rules.
- `ui/AGENTS.md` for generated-client/auth/error conventions.
- `api/services/telephony/AGENTS.md` and provider instructions for telephony.
- `api/services/integrations/AGENTS.md` for integration plugins.
- `docs/AGENTS.md` for Mintlify pages.
- `scripts/AGENTS.md` for script/deployment edits.

These documents contain non-negotiable constraints, especially around tenant
isolation, plugin registration, generated clients, and shell-script parity.

## 5. Process entry points

| Concern | Entry point | Notes |
|---|---|---|
| API | `api.app:app` | Started by Uvicorn |
| API route tree | `api/routes/main.py:router` | Mounted under `/api/v1` |
| App lifecycle | `api/app.py:lifespan` | Redis warm-up, worker sync, metrics, tracing setup |
| Worker | `api/tasks/arq.py:WorkerSettings` | Registered ARQ jobs and cron sweeps |
| Telephony | `api/routes/telephony.py` | Provider webhook and media WebSocket flow |
| Browser voice | `api/routes/webrtc_signaling.py` | WebRTC signaling and pipeline startup |
| Text chat | `api/routes/workflow_text_chat.py` | Persistent text-session turns |
| UI root | `ui/src/app/layout.tsx` | Application providers |
| UI API config | `ui/src/lib/apiClient.ts` | API URL and token interceptor |

## 6. Authentication, authorization, and tenant isolation

```mermaid
sequenceDiagram
    participant Client
    participant Route as FastAPI route
    participant Auth as get_user / router_guard
    participant Service
    participant DB as DB client
    participant PG as PostgreSQL

    Client->>Route: Request with Bearer token or X-API-Key
    Route->>Auth: Authenticate and resolve selected organization
    Auth-->>Route: UserModel + selected_organization_id
    Route->>Service: Scoped domain operation
    Service->>DB: Explicit organization_id
    DB->>PG: Scoped query/write
    PG-->>Client: Authorized response
```

`api/services/auth/depends.py:get_user` supports API keys, local JWT auth, and
Stack Auth. `api/routes/main.py` applies role permissions through `router_guard`.
Public embeds, provider webhooks, and signaling routes use dedicated
token/signature checks instead.

### Tenant-safety rules

Most resources belong to an organization. A database ID proves existence, not
authorization.

1. Pass `organization_id=user.selected_organization_id` for every org-owned
   read/write.
2. Filter organization lists in SQL, not in Python after loading rows.
3. Before storing a request-supplied foreign key, load the referenced resource
   under the caller's organization.
4. For carrier/public callbacks, derive and validate organization ownership from
   verified routing data.
5. Routes, tasks, services, and MCP tools call DB clients; only `api/db/` owns
   direct SQLAlchemy session/query behavior.

An omitted org filter is a security defect unless the model is intentionally
global and that exception is documented.

## 7. Core data model

```mermaid
erDiagram
    USERS }o--o{ ORGANIZATIONS : organization_users
    ORGANIZATIONS ||--o{ WORKFLOWS : owns
    WORKFLOWS ||--o{ WORKFLOW_DEFINITIONS : versions
    WORKFLOW_DEFINITIONS ||--o{ WORKFLOW_RUNS : pinned_by
    WORKFLOWS ||--o{ WORKFLOW_RUNS : executes
    ORGANIZATIONS ||--o{ TELEPHONY_CONFIGURATIONS : configures
    TELEPHONY_CONFIGURATIONS ||--o{ TELEPHONY_PHONE_NUMBERS : has
    TELEPHONY_CONFIGURATIONS ||--o{ TELEPHONY_TRUNKS : has
    ORGANIZATIONS ||--o{ CAMPAIGNS : owns
    CAMPAIGNS ||--o{ QUEUED_RUNS : queues
    ORGANIZATIONS ||--o{ KNOWLEDGE_BASE_DOCUMENTS : owns
    KNOWLEDGE_BASE_DOCUMENTS ||--o{ KNOWLEDGE_BASE_CHUNKS : contains
    WORKFLOW_RUNS ||--o{ WEBHOOK_DELIVERIES : emits
```

| Model | Purpose / invariant |
|---|---|
| `users`, `organizations`, `organization_users` | Identity, tenant root, and role membership |
| `workflows` | Logical agent container |
| `workflow_definitions` | Draft/published behavioral snapshots |
| `workflow_runs` | Historical execution, pinned to `definition_id` |
| `telephony_configurations` | Per-org provider configuration and credentials |
| `telephony_phone_numbers`, `telephony_trunks` | Caller IDs, inbound routing, and provider paths |
| `campaigns`, `queued_runs` | Campaign state and durable contact/retry queue |
| `knowledge_base_documents`, `knowledge_base_chunks` | Ingestion lifecycle and pgvector retrieval data |
| `webhook_deliveries` | Durable idempotent outbound webhook attempts |
| `billing_wallets`, `billing_ledger_entries` | Prepaid balance and append-only financial ledger |

JSON/JSONB is used for workflow graphs/configuration, provider credentials, run
contexts/logs/annotations, campaign settings, and integration payloads. Validate
at Pydantic boundaries; flexibility is not a substitute for validation.

## 8. Workflow lifecycle

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Draft: Save
    Draft --> Published: Full validation + publish
    Published --> Draft: Create/edit draft
    Published --> Archived: Delete (restorable)
    Archived --> Draft: Restore
    Archived --> [*]: Removed after the retention period
    Published --> RunCreated: Create run
    RunCreated --> Running: Transport starts
    Running --> Completed: Pipeline finishes
    Running --> Failed: Initiation/runtime failure
```

`api/routes/workflow.py` owns authoring/publishing:

1. Sanitize UI-only React Flow fields.
2. Ensure and validate trigger paths.
3. Validate node limits, transition names, tool-name collisions, and configs.
4. Preserve masked secrets rather than overwriting them with placeholders.
5. Save a draft definition.
6. On publish, run complete DTO/graph/trigger validation and mark the draft as
   the released definition.

At runtime, read `workflow_run.definition`, not the mutable workflow draft.

**Deleting an agent.** The UI's Delete calls `PUT /workflow/{id}/status` with `archived`, which also sets `workflows.archived_at`; restoring (`active`) clears it. The daily ARQ job
`purge_deleted_workflows` (`api/services/workflow/purge.py`) removes agents archived more than `DELETED_AGENT_RETENTION_DAYS` (default 30) ago, with their runs, definitions and stored
recording/transcript files, in one row-locked transaction per agent; an agent a campaign uses is skipped. `GET /workflow/fetch` returns `archived_at` and `purge_at` for deleted agents;
Settings > Deleted agents lists them. Never add a second delete path that skips this lifecycle.

## 9. Live call and completion lifecycle

```mermaid
sequenceDiagram
    participant Caller
    participant Route as Telephony route
    participant Carrier
    participant Pipe as Pipecat pipeline
    participant DB as PostgreSQL
    participant Store as MinIO/S3
    participant Worker as ARQ worker

    Caller->>Route: Start call
    Route->>DB: Create scoped run + pinned definition
    Route->>Carrier: initiate_call()
    Carrier->>Route: webhook and media WebSocket
    Route->>Pipe: run_pipeline_telephony()
    Pipe->>DB: Persist context, logs, usage, terminal state
    Pipe->>Store: Upload transcript and recordings
    Pipe->>Worker: enqueue completion
    Worker->>DB: Integrations, DNC, billing, PBX writeback
```

For outbound calls, `initiate_call()` resolves a ready telephony config, checks
DNC, acquires an org concurrency slot, creates/pins a run, authorizes quota,
and invokes the provider. On initiation failure it marks the run failed and
releases the slot.

`run_pipeline_telephony()` verifies the run/workflow/org relationship, resolves
run-specific credentials and model configuration, builds provider transport from
the registry, runs Pipecat, and releases active-call accounting in `finally`.

Completion uploads artifacts before enqueuing `PROCESS_WORKFLOW_COMPLETION`.
The completion job runs integrations/QA, DNC extraction, billing, and external
PBX writeback. Every post-call effect must be idempotent.

## 10. Telephony providers

Telephony is a registry-driven plugin system. Shared behavior belongs in
`api/services/telephony/`; provider-specific transports, serializers, config,
and provider webhooks belong in `api/services/telephony/providers/<name>/`.

```text
api/services/telephony/providers/<provider>/
├── __init__.py      # Construct and register ProviderSpec
├── config.py        # Pydantic request/response models
├── provider.py      # TelephonyProvider implementation
├── transport.py     # async create_transport(...)
├── serializers.py   # optional
├── routes.py        # optional provider-specific router
└── strategies.py    # optional transfer/hangup strategies
```

### Add a provider safely

Read the provider `AGENTS.md` first. Its architecture deliberately limits
central changes. The normal change set is:

1. Build a self-registering package with a `ProviderSpec`.
2. Import it for side effects in `providers/__init__.py`.
3. Add its request/response models to the telephony config schema union.

Do not add hardcoded provider lists, central provider conditionals, bespoke UI
forms, or direct provider instantiation from routes. Resolve provider behavior
through factory/registry helpers. Provider transports must lazily load
credentials scoped to the organization and the configuration ID recorded in the
workflow run's `initial_context`.

### Provider safety rules

- Verify inbound signatures before trusting carrier payloads.
- Scope every config, phone-number, and run lookup to the organization.
- Keep provider-specific HTTP routes provider-local.
- Do not read an org default config from a transport; use the config ID carried
  by the run so multi-config organizations behave correctly.
- Telephony media WebSockets are authenticated by an expiring, run-bound token
  (`api/services/telephony/ws_auth.py`). Build the URL only through
  `ws_auth.build_media_ws_url` and never log it unredacted (`ws_auth.redact_token`).
  `TELEPHONY_WS_TOKEN_SECRET` is required outside local OSS development.
- Every `transfer-result` callback must authenticate before it reads state or sends a provider command: Twilio by `X-Twilio-Signature`, Telnyx by Ed25519 plus the transfer's
  `client_state`, Cloudonix by the transfer-bound token in the URL. Publish one outcome (`only_if_pending`), and claim one-time provider commands in Redis before sending them.
- Do not log full URLs, payloads, signatures or phone numbers; httpx request logging is off on purpose and `api/logging_config.py` redacts query-string secrets.
- Fire-and-forget work uses `api.utils.background_tasks.spawn`, never a bare `asyncio.create_task` (a task nobody holds can be garbage-collected and its failure is lost).
- Never rely on `FORWARDED_ALLOW_IPS="*"`: production deployments name the proxy that may set `X-Forwarded-*`.

## 11. Browser voice and text chat

### WebRTC

`api/routes/webrtc_signaling.py` owns browser signaling. It authenticates the
session, creates `SmallWebRTCConnection`, creates TURN credentials, filters ICE
candidates based on deployment policy, acquires concurrency capacity, and starts
`run_pipeline_smallwebrtc()` as a tracked task.

Peer connections are process-local. They cannot be treated as durable state or
expected to survive a worker restart; `workflow_runs` remains the durable record.

### Text chat

Text sessions use `workflow_run_text_sessions`, with a revision counter plus
session/checkpoint JSON. Revision conflicts are normal concurrent-edit events.
The ARQ worker sweeps and closes idle text sessions because text chat has no
transport-disconnect event.

## 12. Campaign lifecycle

```mermaid
flowchart LR
    Create["Create campaign"] --> Validate["Validate source, workflow, carrier, limits"]
    Validate --> Sync["ARQ source sync"]
    Sync --> Queue["Create queued_runs"]
    Queue --> Event["Redis SyncCompleted event"]
    Event --> Orchestrator["CampaignOrchestrator"]
    Orchestrator --> Batch["ARQ process_campaign_batch"]
    Batch --> Dispatch["Claim contacts, create runs, dial"]
    Dispatch --> Completion["Call completion / retry events"]
    Completion --> Orchestrator
    Orchestrator --> Terminal["Complete, pause, retry, or fail"]
```

Key owners:

- `api/routes/campaign.py`: request validation and campaign lifecycle APIs.
- `api/services/campaign/runner.py`: starts, pauses, and resumes campaigns.
- `api/tasks/campaign_tasks.py`: source synchronization and batch tasks.
- `api/services/campaign/campaign_orchestrator.py`: Redis event consumer.
- `api/services/campaign/campaign_call_dispatcher.py`: queue claiming and call
  dispatch.

### Campaign invariants

- Validate source data, workflow templates, and a ready outbound config before
  starting dispatch.
- Enforce DNC and schedule policies close to dialing time.
- `queued_runs` and database claim state are durable authority; in-memory locks
  are only scheduling optimizations.
- A retry must not create duplicate active calls for one queued contact.
- Background tasks that start from `campaign_id` still need org-safe workflow,
  phone-number, and config access.
- Completion/retry event handling must be idempotent.

## 13. Knowledge-base lifecycle

1. `POST /knowledge-base/upload-url` makes an organization-prefixed object key
   and a presigned upload URL.
2. The browser uploads direct to MinIO/S3.
3. `POST /knowledge-base/process-document` creates a pending row and queues a
   worker task.
4. The worker downloads a temporary file, size-checks, hashes/deduplicates it,
   runs Docling conversion/chunking, embeds chunks, replaces chunk rows, and
   marks the document completed or failed.

For retrieval, filter by organization and compatible embedding model/dimension.
For ingestion, validate that a submitted object key belongs to the authenticated
organization and expected document UUID before allowing processing. Keep heavy
conversion off the API event loop and clean temporary files in `finally`.

## 14. Integrations

Integrations are self-registering packages. Do not hardcode third-party node
types into central workflow DTO lists.

```text
api/services/integrations/<name>/
├── __init__.py      # register IntegrationPackageSpec
├── node.py          # Pydantic node model and generated spec
├── runtime.py       # optional lightweight live-call collector
├── completion.py    # optional post-call ARQ behavior
├── routes.py        # optional API router
└── client.py        # optional external client
```

There are two stages:

1. **Runtime stage:** collect lightweight in-memory call information without
   avoidable external network I/O.
2. **Completion stage:** read the pinned workflow definition plus persisted run
   snapshot, perform durable/external work, and write results to annotations.

Register secret-bearing fields in the integration's `sensitive_fields` so common
masking and masked-value preservation work correctly.

## 15. ARQ jobs and Redis

`api/tasks/arq.py:WorkerSettings` is the ARQ registry. A task must be registered
there before it can be enqueued.

| Job category | Purpose |
|---|---|
| Workflow completion | QA/integrations, DNC, billing, PBX writeback |
| Campaign sync | Import contact source into durable campaign queue |
| Campaign batch | Claim contacts and dispatch calls |
| Knowledge-base processing | Convert, chunk, embed, persist documents |
| Webhook delivery | Durable outbound webhook retry |
| Text-chat inactivity | Finalize idle text-chat sessions |

Every job must tolerate duplicate execution. Persist durable status before and
after non-idempotent external I/O, use deterministic job IDs when appropriate,
record actionable errors in the domain row, and never assume a Redis queue entry
alone is a recovery strategy.

Redis is also used for rate limits, call concurrency, campaign pub/sub,
cross-worker synchronization, and selected caches. Any configuration update that
changes process-local cached state must be broadcast through `WorkerSyncManager`.

## 16. Storage and artifacts

`api/services/storage.py` chooses MinIO or S3 through a filesystem abstraction.
Use that abstraction instead of calling provider SDKs ad hoc from routes.

Call recordings and transcript text are uploaded by
`api/services/workflow_run_artifacts.py` before completion jobs are queued. Each
artifact is independently attempted so one failed upload does not erase the run
record or stop other artifact uploads.

For signed URLs and artifacts:

- Verify the associated run/document belongs to the requesting organization.
- Use generated organization-scoped keys.
- Do not expose storage credentials in browser code.
- Prefer short-lived presigned URLs for private objects.

## 17. Frontend rules

`ui/src/client/` is generated from backend OpenAPI. Never edit generated files.
After API changes consumed by the UI, regenerate it:

```bash
cd ui
npm run generate-client
```

The auth interceptor becomes available only after auth is ready. Components that
fetch too early send requests without a bearer token; use `useAuth()` and wait
for loading to finish and a user to exist.

Generated calls resolve to `{ data, error }`; 4xx/5xx responses do not normally
throw. Always handle `response.error` explicitly and use `detailFromError()` to
render FastAPI string and validation-array errors safely.

Use metadata-driven telephony forms. A new provider should not create a bespoke
frontend form unless the generic shared form needs a genuinely new field type.

## 18. Security checklist

Before merging a backend, runtime, or public API change, answer all of these:

- Is every organization-owned read/write scoped to `organization_id`?
- Does every request-supplied foreign key point to a same-org resource?
- Does each public route have an appropriate token, signature, or capability?
- Are provider webhooks signature-verified using the required raw body/URL?
- Are credentials masked in responses and preserved on masked UI round trips?
- Are user-configured URLs protected from SSRF and bounded by timeouts?
- Are retries and external side effects idempotent?
- Are secrets, tokens, credential payloads, and unnecessary PII absent from logs?
- Is every storage key validated against its organization-owned resource?
- Does a cross-worker update publish a worker-sync event where needed?

Known hardening items deserve explicit care:

- Do not deploy with optional telephony WebSocket validation effectively off.
- Restrict `FORWARDED_ALLOW_IPS` to real proxy networks in hardened deployments.
- Do not leave SQLAlchemy `echo=True` enabled in production logs.
- Treat provider/external credentials in JSON fields as sensitive at rest as well
  as masked at the API boundary.

## 19. Configuration and environments

| File | Purpose |
|---|---|
| `api/.env` | Local backend development and repository-owned backend scripts |
| `api/.env.test` | Test database/configuration only |
| `api/.env.example` | Backend configuration reference |
| `ui/.env` | Frontend environment values |
| root `.env` | Docker operator/deployment source of truth |

`api/constants.py` centralizes backend configuration: DB/Redis, deployment mode,
auth provider, CORS, storage, public endpoint, TURN, telemetry, and provider
settings. Hosted deployments intentionally fail fast for unsafe CORS/JWT setup.

### Naming rules for environment variables

Checked by `python scripts/check_env_names.py` (add `--local` to also check your own `api/.env` and `ui/.env`; values are never printed) and by `api/tests/test_env_naming.py`.

- `UPPER_SNAKE_CASE`: letters A to Z, digits and `_`, starting with a letter. No spaces around `=`, no `export`, no duplicates, no quotes needed for plain values.
- Name = component or vendor first, then purpose: `MANAGED_DEEPGRAM_API_KEY`, `BILLING_MIN_TOPUP_MINOR`, `DB_POOL_SIZE`, `RAZORPAY_WEBHOOK_SECRET`.
- Standard endings: `_URL` / `_ENDPOINT` / `_HOST` / `_PORT`, `_API_KEY` (provider key), `_SECRET` (signing or webhook secret), `_TOKEN`. Put the unit in the name: `_SECONDS`, `_MB`, `_MINOR` (paise).
- Switches are `ENABLE_<FEATURE>`. `BILLING_ENABLED` and `RATE_LIMITS_ENABLED` predate this rule and stay for compatibility.
- Renaming a live variable: read the new name first and fall back to the old one (see `MANAGED_OPENROUTER_API_KEY` in `api/services/configuration/managed_llms.py`), document it, and remove the old name later.
- Real values live only in git-ignored files (`api/.env`, `ui/.env`, the root `.env`). Every `*.example` file holds empty values or obvious placeholders; the check fails on a secret-looking value.

Environment variables configure deployment-wide infrastructure. Organization
configuration rows store tenant-specific AI, telephony, and integration settings.
Workflow definitions then snapshot behavior for individual runs.

## 20. Local development and tests

Use the repository virtual environment and source the correct configuration.

```bash
# Backend tests must use test-only configuration.
source venv/bin/activate
set -a
source api/.env.test
set +a
python -m pytest api/tests/...
```

```bash
# Backend scripts use development configuration.
source venv/bin/activate
set -a
source api/.env
set +a
python -m scripts.dump_docs_openapi
```

```bash
cd ui
npm install
npm run dev
```

Or the whole stack in one go: `./start.sh` (UI on http://localhost:3100; `--no-build` reuses the last build) and `./stop.sh`. See `HANDOFF.md` for memory notes.

See `docs/contribution/setup.mdx` for complete local-service setup.

### Minimum test expectations

| Change | Required test focus |
|---|---|
| Route/auth | Success, unauthenticated, forbidden/cross-org, validation failure |
| DB client | Organization scope and expected transaction/error behavior |
| Workflow node | Model validation, graph constraints, serialization/spec round trip |
| Telephony provider | Config/masking, credential resolution, webhook verification |
| Integration | Node validation, secret masking, runtime snapshot, completion paths |
| Campaign | Claim/retry/idempotency and policy/limit behavior |
| UI API usage | Explicit `{ data, error }` handling and auth-ready loading |

## 21. Migrations

Use Alembic helper scripts for schema changes:

```bash
./scripts/makemigrate.sh "short description"
./scripts/migrate.sh
```

For a schema change:

1. Update `api/db/models.py`.
2. Generate and inspect the revision in `api/alembic/versions/`.
3. Consider existing rows, defaults, nullability, locking, downgrade behavior,
   and data backfill requirements.
4. Add indexes for high-volume organization/run-history access paths.
5. Test upgrade from representative existing data.
6. Do not introduce a database enum for a provider name where the design uses a
   string specifically to allow provider additions without migrations.

## 22. Deployment and operations

Use deployment scripts and Compose profiles; a bare `docker compose up` against
a fresh checkout can omit required initialization/configuration.

| Script | Intended use |
|---|---|
| `scripts/start_services_dev.sh` | Local development, reload, health wait |
| `scripts/start_services.sh` | VM production process management |
| `scripts/start_services_docker.sh` | Container PID-1 entrypoint |
| `remote_up.sh` | Supported remote compose startup wrapper |

`ringent-init` renders Nginx/coturn config for the appropriate Compose
profiles. Read `scripts/AGENTS.md` before altering deployment logic: it documents
the canonical environment keys, generated configuration, Cloudflare tunnel
behavior, and Bash/PowerShell parity requirements.

### Operational signals

Monitor:

- API error/latency, worker restarts, Postgres and Redis health.
- Active calls and event-loop lag per worker.
- Carrier initiation, webhook, and media connection success rate.
- Pipeline failure rate, duration, transfers, and artifact upload failures.
- Completion job failures and webhook dead letters.
- Campaign queue/claim/retry/circuit-breaker state.
- Knowledge-base queue depth, conversion duration, and embedding failures.
- Usage/billing reconciliation errors.

### Incident triage

1. Determine whether scope is one organization, provider, worker, or deployment.
2. Start with workflow run ID, campaign ID, and request logs.
3. Compare durable DB state with Redis/worker state; do not assume they agree.
4. Identify the idempotency key before manually replaying an external effect.
5. Preserve provider callback/signature evidence for carrier incidents.
6. Inspect queue claims before requeueing a campaign contact.

## 23. Change recipes

### Add an API endpoint

1. Select the owning router and Pydantic schema.
2. Use `get_user` and the permission model unless the endpoint is deliberately
   public/provider-authenticated.
3. Put reusable, multi-step, external, or domain-heavy work in a service.
4. Call an organization-scoped DB client method.
5. Add success, validation, unauthenticated, and cross-org tests.
6. Regenerate UI client if the frontend consumes it.
7. Update external documentation when the contract is public.

### Add a background task

1. Persist durable work state if retries/loss matter.
2. Implement an idempotent async task in `api/tasks/`.
3. Add `FunctionNames` and register task in `WorkerSettings.functions`.
4. Enqueue through `enqueue_job()`.
5. Record progress and meaningful failures in durable domain state.
6. Add restart/retry tests where duplicate execution is possible.

### Add a secret-bearing configuration field

1. Add schema validation.
2. Register masking/sensitivity metadata.
3. Preserve original values when the UI sends masked placeholders.
4. Never log the value.
5. Load it lazily only where needed, under organization scope.

## 24. Pull-request checklist

- [ ] I read relevant `AGENTS.md` files.
- [ ] Every org-owned data operation and foreign key is tenant-safe.
- [ ] I did not hand-edit generated UI client output.
- [ ] Tests use `api/.env.test`, not development credentials.
- [ ] UI calls handle `response.error` explicitly.
- [ ] External I/O has timeout, error, and idempotency behavior.
- [ ] Secrets/PII are not exposed in output or logs.
- [ ] Schema changes include a reviewed migration.
- [ ] Provider/integration changes use the registry contracts.
- [ ] In-memory configuration state is synchronized across workers if needed.
- [ ] Relevant docs and runbooks were updated.

## 25. Keep this document current

Update this guide when application boundaries, security rules, workflow/run
semantics, plugin contracts, worker guarantees, or deployment runbooks change.

A developer should be able to answer three questions from this file:

1. Where does this behavior live?
2. Which durable state and tenant boundary does it own?
3. How can it change without breaking runtime, security, or deployment
   invariants?
