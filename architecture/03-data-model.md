# 03. Data model

PostgreSQL 17 with the pgvector extension is the source of truth. The schema is defined in
`api/db/models.py` (36 tables) and evolved only through Alembic migrations (`api/alembic/versions/`).
Current head: `c8e4f2a6b1d7`. Only code in `api/db/` issues SQL.

## 1. Entity-relationship diagram (core)

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ ORGANIZATION_USERS : has
    USERS ||--o{ ORGANIZATION_USERS : belongs
    ORGANIZATIONS ||--o{ WORKFLOWS : owns
    FOLDERS ||--o{ WORKFLOWS : groups
    WORKFLOWS ||--o{ WORKFLOW_DEFINITIONS : versions
    WORKFLOWS }o--o| WORKFLOW_DEFINITIONS : released_definition
    WORKFLOWS ||--o{ WORKFLOW_RUNS : executes
    WORKFLOW_DEFINITIONS ||--o{ WORKFLOW_RUNS : pinned_by
    WORKFLOWS ||--o{ AGENT_TRIGGERS : has
    WORKFLOWS ||--o{ EMBED_TOKENS : exposes
    EMBED_TOKENS ||--o{ EMBED_SESSIONS : opens
    WORKFLOW_RUNS ||--o{ EMBED_SESSIONS : for
    WORKFLOWS ||--o{ WORKFLOW_RECORDINGS : plays
    WORKFLOW_RUNS ||--o| WORKFLOW_RUN_TEXT_SESSIONS : chat_state
    WORKFLOW_RUNS ||--o{ WEBHOOK_DELIVERIES : emits
    WORKFLOW_RUNS ||--o{ BILLING_LEDGER_ENTRIES : charged
    WORKFLOW_RUNS |o--o{ INBOUND_CALL_CLAIMS : answers
    ORGANIZATIONS ||--o{ TELEPHONY_CONFIGURATIONS : configures
    TELEPHONY_CONFIGURATIONS ||--o{ TELEPHONY_PHONE_NUMBERS : has
    TELEPHONY_CONFIGURATIONS ||--o{ TELEPHONY_TRUNKS : has
    WORKFLOWS |o--o{ TELEPHONY_PHONE_NUMBERS : inbound_routes
    ORGANIZATIONS ||--o{ CAMPAIGNS : owns
    WORKFLOWS ||--o{ CAMPAIGNS : used_by
    TELEPHONY_CONFIGURATIONS ||--o{ CAMPAIGNS : dials_with
    CAMPAIGNS ||--o{ QUEUED_RUNS : queues
    CAMPAIGNS ||--o{ WORKFLOW_RUNS : produces
    ORGANIZATIONS ||--|| BILLING_WALLETS : has
    ORGANIZATIONS ||--o{ BILLING_LEDGER_ENTRIES : records
    ORGANIZATIONS ||--o{ BILLING_ORDERS : pays
    ORGANIZATIONS ||--o{ KNOWLEDGE_BASE_DOCUMENTS : owns
    KNOWLEDGE_BASE_DOCUMENTS ||--o{ KNOWLEDGE_BASE_CHUNKS : contains
    ORGANIZATIONS ||--o{ TOOLS : defines
    ORGANIZATIONS ||--o{ EXTERNAL_CREDENTIALS : stores
    ORGANIZATIONS ||--o{ INTEGRATIONS : connects
    ORGANIZATIONS ||--o{ API_KEYS : issues
    ORGANIZATIONS ||--o{ ORGANIZATION_INVITES : invites
    ORGANIZATIONS ||--o{ AUDIT_EVENTS : audited
    ORGANIZATIONS ||--o{ DO_NOT_CALL_NUMBERS : blocks
    ORGANIZATIONS ||--o| ORGANIZATION_CONFIGURATIONS : tunes
    ORGANIZATIONS ||--o{ ORGANIZATION_USAGE_CYCLES : meters
```

## 2. Table inventory

Delete rules are the foreign keys' `ON DELETE` behaviour in `models.py`. "Org" means the row carries `organization_id`.

### Identity and tenancy
| Table | Purpose and invariants | Key relations (delete rule) |
|---|---|---|
| `organizations` | Tenant root; account type and lock, approval status, company profile | |
| `users` | Identity (local or provider id); selected organization | `selected_organization_id` → organizations |
| `organization_users` | Membership with role (owner, admin, developer, supervisor, viewer) | → organizations, users |
| `organization_invites` | Pending invitations (token, role, expiry) | → organizations (cascade), invited_by users (set null) |
| `organization_configurations` | Per-organization key/value settings (for example the concurrent-call limit) | → organizations (cascade) |
| `organization_usage_cycles` | Metering windows | → organizations |
| `user_configurations` | Per-user preferences | → users |
| `platform_settings` | Global settings (trial credit, etc.); the only intentionally global table besides templates | |
| `api_keys` | Hashed organization API keys; can be archived and reactivated | → organizations (cascade), created_by users |
| `audit_events` | Who did what: sign-ins, role and key changes | → organizations (cascade), actor users (set null) |

### Agents and runs
| Table | Purpose and invariants | Key relations (delete rule) |
|---|---|---|
| `workflows` | Logical agent: name, status `active`/`archived`, `archived_at`, folder, configuration JSON, pointer to the released definition | → organizations, users, folders (set null), workflow_definitions (`released_definition_id`, circular) |
| `workflow_definitions` | A saved version (draft or published, version number, graph JSON, `is_current`) | → workflows |
| `workflow_runs` | One call or chat: mode (`workflow_run_mode`), call type, state `initialized`/`running`/`completed`, logs, usage, cost, contexts, annotations, recording and transcript storage keys, storage backend, pinned `definition_id`, optional campaign | → workflows, definitions, campaigns, queued_runs |
| `workflow_run_text_sessions` | Text-chat checkpoint with a revision counter (optimistic concurrency) | → workflow_runs (cascade) |
| `folders` | Grouping of agents in the list | → organizations |
| `agent_triggers` | Trigger paths that start an agent (state `active`/`archived`) | → organizations, workflows (cascade) |
| `workflow_templates` | Shipped starting points (global) | |
| `workflow_recordings` | Audio clips an agent can play; storage key per organization | → workflows (cascade), organizations (cascade) |
| `embed_tokens`, `embed_sessions` | Public website widget tokens and their sessions | tokens → workflows (cascade); sessions → tokens, runs (cascade) |
| `tools` | Reusable tools (HTTP, MCP, transfer); status `active`/`archived`/`draft` (soft delete) | → organizations (cascade) |
| `external_credentials` | Encrypted credentials referenced by tools | → organizations (cascade) |
| `integrations` | Connected third-party accounts | → organizations |

### Telephony and campaigns
| Table | Purpose and invariants | Key relations (delete rule) |
|---|---|---|
| `telephony_configurations` | One carrier account per row; provider name and encrypted credentials | → organizations (cascade) |
| `telephony_phone_numbers` | Numbers, caller-ID use, **inbound routing** to an agent | → configuration (cascade), workflows (`inbound_workflow_id`, set null), trunks (set null) |
| `telephony_trunks` | SIP trunks of a configuration | → configuration (cascade) |
| `inbound_call_claims` | Durable record that a carrier call id was accepted. Unique on `(organization_id, provider, external_call_id)`; state `claimed`/`run_created`/`rejected`/`failed`; lease and attempt counter | → organizations (cascade), runs (set null) |
| `campaigns` | Outbound list jobs: state, rate limit, retries, schedule, source | → organizations, workflows, telephony_configurations, users |
| `queued_runs` | One contact to call, with retry lineage; state `queued`/`processing`/`processed`/`failed` | → campaigns (cascade), parent queued run |
| `do_not_call_numbers` | Compliance list | → organizations (cascade), runs (set null) |

### Knowledge, delivery and money
| Table | Purpose and invariants | Key relations (delete rule) |
|---|---|---|
| `knowledge_base_documents` | Uploaded documents and ingestion status | → organizations (cascade) |
| `knowledge_base_chunks` | Text chunks and pgvector embeddings (organization and embedding model are part of retrieval filters) | → documents (cascade), organizations (cascade) |
| `webhook_deliveries` | Durable outbound webhook attempts, so retries survive restarts | → runs (cascade), organizations (cascade) |
| `billing_wallets` | Prepaid balance per organization | → organizations (cascade) |
| `billing_ledger_entries` | Append-only financial ledger; unique per run for charges | → organizations (cascade), runs (**set null**: history survives a purge) |
| `billing_orders` | Payment orders (Razorpay) | → organizations (cascade), users (set null) |

## 3. Special structure worth knowing

- **Circular reference.** `workflows.released_definition_id` points at `workflow_definitions`, and each definition
  points back at its workflow. Purging an agent first clears the pointer, then deletes runs, definitions, the agent.
- **Runs are pinned.** `workflow_runs.definition_id` fixes the behaviour of a run to the version that was live when it
  started; editing the draft never changes history.
- **JSON columns.** Agent graphs, provider credentials, run logs and contexts, campaign settings and integration
  payloads are JSON. They are validated by Pydantic at the API boundary; the database does not constrain them.
- **Vector search.** `knowledge_base_chunks` holds embeddings (pgvector); queries filter by organization and
  compatible embedding model and dimension.
- **Secrets at rest.** Encrypted by the column types in `api/db/encrypted_json.py` (`DATA_ENCRYPTION_KEY`). Whole value: `external_credentials.credential_data`, `telephony_configurations.credentials`, `user_configurations.configuration`, `organization_configurations.value`, `webhook_deliveries.custom_headers`, `external_operations.result`. Named fields only: node secrets and secret-named webhook headers in `workflow_definitions.workflow_json` and `workflows.workflow_definition`, and model override secrets in the two `workflow_configurations`. Rows from before this stay as they were until `scripts/encrypt_credentials.py` runs. Headers typed into an HTTP tool in `tools.definition` are **not** encrypted; reads are masked and
  masked values are preserved on save.

## 4. Data lifecycle and retention

| Data | Lifecycle |
|---|---|
| Agent | Active → deleted (`archived`, `archived_at` set) → restored, or removed for good after `DELETED_AGENT_RETENTION_DAYS` (default 30) by the daily job |
| Runs of a purged agent | Deleted with it; dependants cascade (text sessions, webhook deliveries, embed sessions); the ledger and do-not-call rows keep a NULL run |
| Stored recordings and transcripts | Deleted by the same job through the storage abstraction (`adelete_file`); a failure is logged and leaves an orphan file |
| Inbound call claims | Kept (small); a run delete sets the reference to NULL |
| Invites, API keys, tools, triggers | Soft states (`archived`/expired) rather than deletion |
| Audit events | Kept per organization; removed with the organization |

An agent used by a campaign is never purged until the campaign is removed.

## 5. Migrations

- Alembic, one linear head. Every migration since the claims table is additive and was checked up and down.
- Order of events in every deployment path: migrate, then serve new code (compose `ringent-init`, Helm `migrate-job`,
  `scripts/start_*.sh`).
- `b7d3e9f1c2a4` creates `inbound_call_claims`. `c8e4f2a6b1d7` adds `workflows.archived_at` and sets it to now for agents that
  were already archived, so they receive a full retention period.
- Rule: a migration that rewrites data must say how many rows it touches and be safe to run twice.

## 6. Tenant-isolation checklist for new tables

1. Add `organization_id` (indexed, foreign key) unless the table is intentionally global, and document the exception.
2. Every DB client method takes `organization_id` and filters in SQL.
3. Before saving a foreign key supplied by a client, load the referenced row under the caller's organization.
4. Choose the delete rule deliberately: cascade for owned children, set null for history that must survive.
