# 01. High-level design

## 1. Purpose and scope

Ringent is a multi-tenant platform for building and running **AI voice agents** that talk to people on
real phone calls and in the browser. A business (or a developer) designs an agent as a graph of steps,
connects a phone number from a carrier, and the platform answers or places calls, listens, thinks, speaks,
uses tools (calendar, WhatsApp, webhooks, CRM) and records what happened.

In scope: agent authoring, call runtime, telephony integration, campaigns (outbound lists), call history and
reports, knowledge base, integrations, billing wallet, team and security, deployment.
Out of scope: the carriers' networks, the model providers (speech-to-text, language model, speech synthesis),
payment gateways. Ringent consumes them; it does not operate them.

### Users and actors

| Actor | Goal |
|---|---|
| Business owner | Get a number answered by an agent with little setup (Quick setup, owner dashboard) |
| Developer / builder | Design agents, tools and integrations, use the API and MCP |
| Supervisor / viewer | Run campaigns, review calls and reports |
| Platform admin (superuser) | Approve companies, set account type and trial credit |
| Caller / callee | A person on a phone or in the browser widget |
| Carrier | Delivers webhooks and media (Plivo, Twilio, Telnyx, Cloudonix, Vonage, Exotel, Vobiz, Asterisk) |

## 2. System context (C4 level 1)

```mermaid
flowchart LR
    Owner["Business owner / developer<br/>(browser)"]
    Caller["Caller or callee<br/>(phone or browser widget)"]
    Admin["Platform admin"]

    subgraph R["Ringent"]
        System["Ringent platform<br/>agents, calls, campaigns, billing"]
    end

    Carriers["Carriers and PBX<br/>Plivo, Twilio, Telnyx, Cloudonix,<br/>Vonage, Exotel, Vobiz, Asterisk ARI"]
    Models["Model providers<br/>speech-to-text, language model,<br/>speech synthesis"]
    Integr["Integrations<br/>Cal.com, WhatsApp, CRM, email,<br/>BigQuery, tracing, customer webhooks"]
    Pay["Payments<br/>Razorpay"]
    Auth["Identity<br/>local accounts, Google/GitHub OAuth,<br/>Stack Auth (optional)"]

    Owner -->|manage agents, review calls| System
    Admin -->|approve, configure| System
    Caller <-->|voice| Carriers
    Carriers <-->|webhooks + media stream| System
    Caller <-->|WebRTC voice, text chat| System
    System -->|audio in, text and audio out| Models
    System --> Integr
    System --> Pay
    System --> Auth
```

## 3. Containers (C4 level 2)

```mermaid
flowchart TB
    Browser["Browser"]
    Proxy["Reverse proxy<br/>nginx / Traefik / Ingress<br/>TLS, WebSocket upgrade, redacted logs"]

    subgraph App["Application"]
        UI["UI<br/>Next.js 15, React 19<br/>:3010 (:3100 via start.sh)"]
        API["API<br/>FastAPI, uvicorn workers<br/>REST + WebSocket + live voice runtime<br/>:8000.."]
        ARQ["ARQ workers<br/>completion, campaigns, webhooks,<br/>knowledge base, sweeps, cleanup"]
        ARI["ARI manager<br/>Asterisk bridge<br/>(optional, 1 instance)"]
        ORCH["Campaign orchestrator<br/>(1 instance)"]
    end

    subgraph Data["State"]
        PG[("PostgreSQL 17 + pgvector<br/>source of truth")]
        RD[("Redis<br/>ARQ queue, concurrency slots,<br/>pub/sub, claims, caches")]
        S3[("MinIO or S3<br/>recordings, transcripts,<br/>documents")]
    end

    Coturn["coturn<br/>TURN for browser WebRTC"]
    Tunnel["cloudflared (optional)<br/>public URL for local installs"]
    Ext["Carriers, model providers,<br/>integrations (see context)"]

    Browser --> Proxy
    Proxy --> UI
    Proxy --> API
    Tunnel --> API
    Browser -.->|media relay| Coturn
    UI -->|REST via /api/v1| API
    API --> PG
    API --> RD
    API --> S3
    API <--> Ext
    API -->|enqueue| RD
    RD -->|jobs| ARQ
    ARQ --> PG
    ARQ --> S3
    ARQ --> Ext
    ORCH -->|events| RD
    ORCH --> PG
    ARI <--> Ext
    ARI --> RD
    ARI --> PG
```

| Container | Responsibility | Code |
|---|---|---|
| UI | Pages, forms, the generated API client, Next route handlers for session cookies | `ui/` |
| API | REST routes, carrier webhooks, media WebSockets, WebRTC signaling, the in-process **voice pipeline** for every live call | `api/app.py`, `api/routes/`, `api/services/` |
| ARQ worker | Everything slow or retryable: post-call work and billing, campaign sync and batches, knowledge-base conversion, durable webhook delivery, sweeps, deleted-agent cleanup | `api/tasks/arq.py` |
| Campaign orchestrator | Consumes campaign events from Redis and schedules batches | `api/services/campaign/campaign_orchestrator.py` |
| ARI manager | Bridges Asterisk channels to Ringent (outbound dialing, transfers) | `api/services/telephony/ari_manager.py` |
| PostgreSQL | Durable data for every tenant; pgvector for retrieval | `api/db/`, `api/alembic/` |
| Redis | Coordination only, never the sole copy of customer data | see 04 and 07 |
| MinIO / S3 | Binary artifacts, via one filesystem abstraction | `api/services/filesystem/` |

**Architectural style: a modular monolith with asynchronous workers and plugin registries.** One deployable
backend (`api`), several process types started from the same code base, and self-registering extension
points (telephony providers, integrations). It is deliberately not a set of independently deployed domain
services (decision D1).

## 4. Technology

| Layer | Choice |
|---|---|
| Backend | Python 3.13, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic, aiohttp / httpx |
| Voice engine | A vendored fork of Pipecat (`pipecat/` submodule) plus `api/services/pipecat/` and `api/services/workflow/pipecat_engine*.py` |
| Voice activity | Silero VAD (ONNX), one process-wide model session shared by all calls, per-call state |
| Jobs | ARQ on Redis |
| Data | PostgreSQL 17 with pgvector, Redis 7, MinIO or S3 |
| Frontend | Next.js 15, React 19, Tailwind, shadcn/ui, an API client generated from OpenAPI |
| Observability | OpenTelemetry to Prometheus, a Grafana dashboard, loguru logs, optional Langfuse/Noveum/Tuner tracing |
| Delivery | Docker Compose (single host), a Hostinger/Traefik variant, a Helm chart, nginx |

## 5. Capability map

```mermaid
flowchart LR
    subgraph Build["Build"]
        A1["Agent graph editor"]
        A2["Templates and Quick setup"]
        A3["Tools, knowledge base"]
        A4["Versions: draft and published"]
    end
    subgraph Run["Run"]
        R1["Inbound and outbound calls"]
        R2["Browser voice and text chat"]
        R3["Transfers"]
        R4["Campaigns"]
    end
    subgraph Learn["Review"]
        L1["Call history, transcripts, recordings"]
        L2["Reports, dispositions, flags"]
        L3["Metrics and traces"]
    end
    subgraph Operate["Operate"]
        O1["Wallet and billing"]
        O2["Teams, roles, audit log"]
        O3["Compliance: do-not-call"]
        O4["Deleted agents: restore for 30 days"]
    end
    Build --> Run --> Learn
    Run --> Operate
```

## 6. Key runtime flows (summary; full detail in 04)

1. **Inbound call.** The carrier posts a webhook; Ringent verifies it, claims the call id (so a repeat does
   nothing), checks concurrency and quota, creates a run pinned to the published agent version, answers with
   instructions that point the carrier at an expiring, run-bound media WebSocket; the media socket starts
   the voice pipeline.
2. **Voice pipeline.** Caller audio is analyzed for speech, transcribed, passed through the agent's graph
   with a language model (which can call tools), turned back into speech and streamed to the caller, with
   interruption handling in both directions.
3. **Completion.** When the call ends, artifacts are uploaded, the run is marked complete and a worker job
   runs integrations, do-not-call updates, billing and optional PBX write-back.
4. **Outbound and campaigns.** The same pipeline, started by an API call or by the campaign orchestrator
   claiming rows from a durable queue.

## 7. Quality attributes

| Attribute | What the design does | Evidence |
|---|---|---|
| **Tenant isolation** | Every owned resource carries an organization id; database clients take it explicitly; carrier callbacks resolve the organization from verified stored routing data | Implemented, tested; rule set in `DEVELOPER_GUIDE.md` section 6 |
| **Security of telephony** | Signed or token-bound carrier callbacks, expiring run-bound media tokens, fail-closed startup in reachable deployments | Implemented, tested; not verified live (06) |
| **Idempotency** | Durable inbound call claims; first-outcome-wins transfers; one-time provider commands claimed in Redis; jobs tolerate duplicates | Implemented, tested on a real database and Redis |
| **Latency of a turn** | Streaming at every stage, VAD session reuse, shared HTTP sessions per event loop, TTS cache | Measured (local) for the parts Ringent owns; speech and model latency **not measured** |
| **Availability** | Stateless API workers behind a proxy, durable queues, sweeps that recover lost jobs, graceful drain on shutdown | Implemented; failure behaviour in 07; never load-tested at production scale |
| **Observability** | Per-process Prometheus metrics, correlation by run id, redacted logs | Implemented; metrics are off by default |
| **Operability** | Idempotent migrations, readiness checks, a preflight script, start/stop scripts | Implemented |
| **Cost control** | Concurrency limits per organization, call-duration cap (default 300 s, max 1200 s), prepaid wallet | Implemented; cost figures not available (no verified pricing) |

## 8. Constraints and assumptions

- A live call runs **inside one API worker process** from start to end. A peer connection cannot move between
  workers, and a worker restart ends its calls (hence the drain tooling in `scripts/drain_web.sh`).
- The database is the authority for data; Redis loss must not lose customer data (it can lose queue entries,
  which sweeps recover, and counters, which expire).
- Providers are outside our control: every call to them has a deadline and a failure path (07).
- The voice pipeline is the vendored Pipecat fork; its frame queues are unbounded by design (known limit, 07).

## 9. Architecture decisions

| ID | Decision | Why | Consequence |
|---|---|---|---|
| D1 | Modular monolith with workers | One team, shared domain model, simple deployment | One failure domain for API and live calls; scale by replicas |
| D2 | Live calls run in-process in the API | Lowest latency; no hop between media and logic | Calls are pinned to a worker; draining matters |
| D3 | PostgreSQL is the source of truth, Redis is coordination | Recoverability | Sweeps and idempotent jobs instead of trusting queues |
| D4 | Self-registering provider and integration packages | New carrier without editing core | A provider contract (`TelephonyProvider`) to keep stable |
| D5 | Agents are versioned graphs; a run pins its definition | Reproducible history; safe edits during traffic | Runs read `workflow_run.definition`, not the draft |
| D6 | Durable inbound call claim keyed by carrier call id | Carriers retry webhooks | One table, one unique key, a lease for crash recovery |
| D7 | Media WebSocket authenticated by an expiring run-bound token in the URL path | Carriers cannot send custom headers on media sockets | Token must be redacted everywhere URLs are logged |
| D8 | Deleting an agent is a soft delete with a restore window, then a daily purge | Mistakes are recoverable; data is not kept forever | A daily job and a retention setting; hard delete is never a button |
| D9 | Providers are called through one shared HTTP session per event loop with explicit deadlines | Connection reuse; bounded waits | Timeout after sending means "outcome unknown", never auto-retried |
| D10 | Prepaid wallet with an append-only ledger | Simple cost control for small businesses | Billing is idempotent per run; sweeps repair gaps |

## 10. Known risks (see PRODUCTION_CHECKLIST.md for the full list)

- No real carrier or model provider has been exercised with the hardening work.
- At 10 and 20 concurrent browser calls a few calls answered after 3 to 7 s on a laptop (cause unknown).
- Pipecat input queues are unbounded: a stalled consumer holds about 31 MB per call per 10 minutes.
- Provider contracts that the new security checks depend on are unconfirmed until a real call (Cloudonix
  query string and API key, Telnyx `client_state`).

## 11. Glossary

| Term | Meaning |
|---|---|
| Agent / workflow | A voice agent: a graph of nodes with prompts, tools and transitions (`workflows`) |
| Definition | A saved version of an agent (draft or published) (`workflow_definitions`) |
| Run | One call or chat execution of an agent (`workflow_runs`) |
| Node / edge | A step in the graph / a transition the model can take |
| Disposition | The classified outcome of a call |
| Claim | The durable record that a carrier call id was already accepted (`inbound_call_claims`) |
| Slot | One unit of an organization's concurrent-call capacity (Redis) |
| Provider | A carrier integration behind the `TelephonyProvider` interface |
| Pipeline | The per-call chain: transport, VAD, speech-to-text, aggregation, language model, speech synthesis, transport |
| ARQ | The Redis-based async job library used for workers |
