# 04. Sequences

Step-by-step flows. Each diagram names the module that does the work. A line marked **(not verified live)** has
never run against the real carrier or provider it talks to.

## 1. Inbound call (carrier to agent)

Entry: `api/routes/telephony.py::handle_inbound_run` (`POST|GET /api/v1/telephony/inbound/run`).

```mermaid
sequenceDiagram
    autonumber
    participant Ph as Caller
    participant Car as Carrier
    participant Px as Proxy (nginx)
    participant API as API worker
    participant PG as PostgreSQL
    participant RD as Redis
    participant Pipe as Voice pipeline

    Ph->>Car: dials the Ringent number
    Car->>Px: webhook (answer URL), signed
    Px->>API: forward, X-Forwarded-Proto https
    API->>PG: find route by called number (inbound_workflow_id), organization, configuration
    API->>API: verify_inbound_signature with that configuration's credentials
    API->>PG: claim (org, provider, call id): first, duplicate or takeover
    alt duplicate of a call already answered
        API-->>Car: rebuilt instructions for the same run (new token), or neutral hang-up, or 503 Retry-After
    else first delivery
        API->>RD: acquire organization slot (limit, per-second rate)
        API->>PG: create run, pinned to the published definition, state initialized; link the claim in the same transaction
        API->>PG: quota check (authorize_workflow_run_start)
        API-->>Car: answer instructions with wss media URL + expiring run-bound token
    end
    Car->>Px: open media WebSocket (token in the path)
    Px->>API: upgrade
    API->>API: verify token first (before any database read)
    API->>PG: claim run initialized to running (single use, across workers)
    API->>Pipe: run_pipeline_telephony
    Pipe-->>Ph: agent speaks (via the carrier stream)
```

Failure branches: signature invalid → refused, nothing claimed. Slot refused → claim `rejected`, a repeat gets the same refusal
and takes no slot. Run creation fails → slot released, claim `failed`. The process dies after claiming → the claim stays
`claimed`; after the lease one later delivery takes over, and a slot held by the dead process expires in Redis.

## 2. Outbound call (API or button)

Entry: `api/routes/telephony.py::initiate_call` (`POST /api/v1/telephony/initiate-call`, permission `agents.test`).

```mermaid
sequenceDiagram
    autonumber
    participant UI as UI
    participant API as API
    participant RD as Redis
    participant PG as PostgreSQL
    participant Prov as TelephonyProvider
    participant Car as Carrier

    UI->>API: workflow_id, phone_number (+ optional config, caller id)
    API->>PG: workflow and outbound configuration (organization-scoped), setup checklist
    API->>PG: do-not-call check
    API->>RD: acquire organization slot (timeout 0: refuse at once if full, 429)
    API->>PG: create run (pinned definition), quota (402 if refused)
    API->>Prov: initiate_call(to, webhook_url, run id, ...)  (deadline 20 s)
    alt provider accepted
        Prov->>Car: place call
        API->>PG: store provider metadata and caller number on the run
        API-->>UI: "Call initiated"
    else provider timed out after sending
        API->>PG: mark run failed; release slot
        API-->>UI: 504 "may or may not have started, check the call list" (not retried)
    else timed out before sending or any other error
        API->>PG: mark run failed; release slot
        API-->>UI: 504 "no call was placed" or the classified error
    end
    Car->>API: answer webhook, then media WebSocket as in section 1 (steps 6 to 11)
```

## 3. Browser voice (WebRTC) and text chat

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser or widget
    participant API as API (webrtc_signaling)
    participant RD as Redis
    participant TURN as coturn
    participant Pipe as Pipeline

    B->>API: init (embed token or signed-in session)
    API->>RD: concurrency slot
    API->>API: create run, TURN credentials
    B->>API: signaling WebSocket (offer, ICE candidates)
    API->>Pipe: run_pipeline_smallwebrtc (tracked task)
    B-->>TURN: media relay when direct path fails
    B->>Pipe: microphone audio
    Pipe-->>B: agent audio and transcript events
```

Peer connections live only in this process. Text chat (`workflow_text_chat.py`) is request/response against a stored session; an ARQ sweep
closes idle sessions because there is no disconnect signal.

## 4. Transfer to a person

Triggered by the agent's transfer tool (`api/services/workflow/pipecat_engine_custom_tools.py`). The
provider-neutral part:

```mermaid
sequenceDiagram
    autonumber
    participant LLM as Agent (transfer tool)
    participant TM as CallTransferManager (Redis)
    participant Prov as Provider
    participant Car as Carrier
    participant Route as transfer-result route
    participant Strat as Transfer strategy

    LLM->>TM: store context {transfer_id, caller leg, conference, run id}, TTL 5 min
    LLM->>Prov: transfer_call(destination, transfer_id, conference)  (callback URL contains transfer_id)
    Prov->>Car: dial destination
    LLM->>TM: wait_for_transfer_completion (subscribe, then read stored result)
    Car->>Route: status callback for the destination leg
    Route->>Route: authenticate (provider-specific, before anything else)
    Route->>TM: publish ONE outcome (SET NX): answered or failed
    TM-->>LLM: outcome
    alt answered
        LLM->>Strat: end pipeline, move the caller into the conference (provider command)
    else failed or timeout
        LLM->>LLM: tell the caller, continue the conversation
    end
```

Authentication in the route, per provider:

| Provider | Check before any state or command | Extra binding |
|---|---|---|
| Twilio | `X-Twilio-Signature` with the organization found through transfer → run → agent | Callback `CallSid` must be the stored destination leg; the introduction flow is a separate signed route |
| Telnyx | Raw-body Ed25519 with the configuration's `webhook_public_key`, 300 s window | Signed payload must carry the transfer's `client_state`, or the recorded leg id; conference and caller hang-up are claimed once in Redis |
| Cloudonix | Transfer-bound token in the callback URL (`transfer-callback1`, 10 min), then the transfer must belong to a Cloudonix configuration | Event is built from the stored transfer, not the request body |
| Plivo | Plivo V3 signature | Context must exist |

All three also keep **first outcome wins**: a repeat, a late failure or a forged duplicate cannot replace what was decided. (not verified live for any provider)

## 5. Call completion, artifacts and billing

```mermaid
sequenceDiagram
    autonumber
    participant Pipe as Pipeline (event handlers)
    participant PG as PostgreSQL
    participant S3 as MinIO / S3
    participant RD as Redis (ARQ)
    participant W as ARQ worker
    participant Ext as Integrations, webhooks, PBX

    Pipe->>PG: mark run completed, store usage, cost, logs, extracted variables
    Pipe->>S3: upload recording and transcript (each attempted separately)
    Pipe->>RD: enqueue process_workflow_completion
    RD->>W: job
    W->>PG: read the persisted run and the PINNED definition
    W->>Ext: run integrations (CRM, WhatsApp, email, tracing), customer webhooks (durable)
    W->>PG: update do-not-call, charge the wallet (idempotent per run: unique ledger entry)
    W->>Ext: optional external PBX write-back
    Note over W,PG: Safety nets: sweep_unbilled_workflow_runs (10 min), sweep_webhook_deliveries (5 min)
```

## 6. Outbound webhook delivery

`webhook_deliveries` rows are written first; an ARQ job (`deliver_webhook`) attempts delivery with a per-request timeout
and a retry policy, the response is classified (retryable or not), and a 5-minute sweep re-enqueues deliveries whose job was
lost. Target URLs are validated against private-network access before the call.

## 7. Campaign dispatch

```mermaid
sequenceDiagram
    autonumber
    participant UI as UI
    participant API as API
    participant W as ARQ worker
    participant PG as PostgreSQL
    participant RD as Redis
    participant O as Campaign orchestrator
    participant D as Call dispatcher
    participant Prov as TelephonyProvider

    UI->>API: create and start campaign (source, agent, carrier, limits)
    API->>W: sync_campaign_source
    W->>PG: read contacts, create queued_runs
    W->>RD: publish SyncCompleted
    RD->>O: event
    O->>W: process_campaign_batch
    W->>D: claim queued rows (database claim is the authority)
    D->>PG: create run per contact, mark processing
    D->>D: DNC and schedule checks, concurrency slot
    D->>Prov: initiate_call
    Prov-->>O: completion or retry event (idempotent handling)
```

A campaign that uses an agent keeps that agent from being purged.

## 8. Knowledge-base ingestion

Browser requests an organization-prefixed upload URL → uploads straight to MinIO/S3 → `process-document` creates a pending row and
queues `process_knowledge_base_document` → the worker downloads a temporary copy, size-checks and hashes it, converts and
chunks (Docling), embeds, replaces chunk rows and marks the document completed or failed. Retrieval filters by organization and
embedding model.

## 9. Deleting and restoring an agent

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant UI as UI (Agents page)
    participant API as API
    participant PG as PostgreSQL
    participant Cron as ARQ cron 03:15
    participant S3 as MinIO / S3

    U->>UI: Delete, then type the agent's exact name
    UI->>API: PUT /workflow/{id}/status archived (permission agents.edit)
    API->>PG: status archived, archived_at = now (kept if already archived)
    U->>UI: Settings, Deleted agents shows purge_at and days left
    opt restore within the window
        UI->>API: PUT status active
        API->>PG: archived_at cleared
    end
    Cron->>PG: list agents archived longer than the retention period
    loop each agent (one transaction)
        Cron->>PG: lock row, re-check status and age, skip if a campaign uses it
        Cron->>PG: clear released_definition_id, delete runs, definitions, the agent
        Cron->>S3: delete the run's recording and transcript, and the agent's recordings (after commit)
    end
```

## 10. Authentication and request scoping

`get_user` (`api/services/auth/depends.py`) resolves the caller from a Bearer token, an `X-API-Key`, local JWT or Stack Auth,
then the selected organization. `router_guard` in `api/routes/main.py` maps each router to a read and a write permission
(for example workflow writes need `agents.edit`); individual routes can override. Public embeds, carrier webhooks and signaling
use their own token or signature checks. The UI stores the session in an HTTP cookie set by a Next route handler (`ui/src/app/api/auth/session`), the generated API client adds the token (`ui/src/lib/apiClient.ts`), and requests reach the backend through the Next proxy route `ui/src/app/api/v1/[...path]`. A 401 on a signed-in page signs the user out.
