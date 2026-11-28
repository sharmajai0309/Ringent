# 08. Business workspace, Native CRM and external CRM: architecture evaluation

Written as an evaluation; most of it is now built (see "Build status" at the end). Sections below still read as the plan they
were; the build status says what exists and where. Findings come from reading the code on `feat/rebrand-ringent` (2026-11-01 and 2026-11-02), with
file paths so they can be checked.

Labels: **Existing** (in the code, tested), **Partial**, **Doc-only**, **Missing**, **Proposed**. No third-party integration here has been run against its real service.

## 1. Executive summary

Ringent is a modular monolith on one Postgres with org-scoped tables, a five-role permission system and a working Knowledge
Base. It has no customer, lead, task or appointment records at all. That is the main gap, and nothing found requires new
infrastructure to fill it.

Recommendation:

- **One shared CRM foundation in the existing database**: typed tables for contacts, activities, tasks and appointments.
- **Template modules on top of it**: typed tables only where a vertical has real behaviour (a gym membership that expires), and
  capped custom fields for the rest. No database or schema per template, and no generic custom-object engine yet.
- **Customers choose Native, External or Both**: one authoritative system per record type, native by default, two-way sync last.
- **Agents reach CRM data only through typed backend tools**, with organization and caller taken from the run, never from the model.
- **Build order:** team basics, then the CRM core, then the Gym module with its agent tools as the MVP. One external
  connector and a second template come only after that.

Phase 0 and 0.1 closed the security items that had to come first (section 13). Operator steps remain before any deployment.

## 2. Existing capabilities against actual gaps

The decision matrix is at the end. Facts behind it:

| Area | State | Evidence |
|---|---|---|
| Organizations, memberships, invites | Existing, local auth | `api/db/models.py`, `api/routes/team.py`, `api/services/auth/account.py` |
| Roles and permissions | Existing, org level only | `api/services/auth/permissions.py`: 18 permissions, 5 fixed roles, `router_guard` |
| Record ownership, assignment, shifts | Missing | No `assigned_to` or shift concept on any model. Only `created_by` and `Workflow.user_id` |
| Knowledge Base | Existing, assigned per step | `knowledge_base_documents`, `knowledge_base_chunks`, `document_uuids` on nodes |
| Integration registry | Partial | `api/services/integrations/base.py`: `IntegrationPackageSpec` has nodes, routers, runtime sessions, completion, event sink. No tool or connector field. No package uses `routers` |
| `integrations` table | Unused | Only `api/db/integration_client.py` touches it |
| CRM connectors | Partial | `crm/clients.py`: HubSpot, LeadSquared, Zoho, post-call push only, mocks only. Salesforce is comments only; Pipedrive is absent |
| Third-party OAuth | Missing | OAuth is login only. Zoho uses a pasted refresh token |
| Sync job, external id map, field map, sync log | Missing | Field mapping exists only for PBX (`schemas/workflow_configurations.py`) |
| Contacts, leads, tasks, appointments | Missing | No model, route or page |
| Closest existing records | Partial | `do_not_call_numbers`, campaign CSV rows in `queued_runs.context_variables`, caller number inside `workflow_runs.initial_context` JSON, not indexed |
| Templates | Partial | Code: `smb_template.py`, `hub.py`, 9 business types, 14 playbooks. Not versioned. `workflow_templates` has name, description and JSON only |
| Durable record of outside writes | Existing, new | `external_operations` (Phase 0.1) |

Doc-only claim to watch: `architecture/01-hld.md` lists WhatsApp and CRM as tools the agent uses during a call. In the code both are post-call nodes.

## 3. Team and role management

### What holds

An owner can invite one person at a time. Members accept by link, can belong to many organizations and can switch between them. Backend routes
enforce permissions through `router_guard`. Team changes are audited.

**Limits:** bulk invite is missing (one email per request, 50 per organization per day). Team has no sidebar entry, only a card in Settings.
Scoping is whole-organization: nothing can say "only your own leads".

**Stack Auth.** It used to make every member owner. Since Phase 0 the stored role decides on every provider. Team routes are still
off in that mode, so roles there can only be changed in the database. No deployment file sets `AUTH_PROVIDER` and the default is
`local`; the real production value is not visible in the repository.

### Two separate things

1. **Ringent workspace team:** who may log in and what they may do. Exists; extend it.
2. **The customer's own workforce:** trainers, shifts, who is free on Tuesday. Business data, belongs in the CRM. A trainer need not have a login.

### Recommended model (proposed)

No second identity system. Keep `organization_users` and the static role map.

| Ringent role | Gym example | CRM permissions | Record scope |
|---|---|---|---|
| owner | Owner | All, billing, team, integrations | All |
| admin | Manager | All except what only the owner holds | All |
| manager (new) | Branch manager | `crm.view`, `crm.edit`, `crm.assign`, `crm.reports` | All |
| sales (new) | Sales executive | `crm.view`, `crm.edit` | Assigned |
| front_desk (new) | Receptionist | `crm.view`, `crm.edit`, appointments | All, no payment fields |
| staff (new) | Trainer with a login | `crm.view`, update outcome | Assigned |
| developer, supervisor, viewer | As today | None by default; `crm.view` for viewer is a product decision | |

Add the permissions to the same `Permission` enum. Add one column, `organization_users.record_scope` (`all` or `assigned`), defaulted from the
role, and enforce it in one shared query helper for CRM reads. No role builder until a customer needs a combination these do not give.

## 4. Knowledge Base

### How it works today (Existing)

- Upload to organization-prefixed storage, processed by an ARQ job (Docling, chunking).
- Embeddings from the configured service, or the local MiniLM service for managed agents.
- A step holds `document_uuids`. **An agent with no documents gets nothing: it is agent-assigned, not organization-wide.**
- Documents of at most 20,000 characters in all are sent whole; larger ones go through vector search.
- Every query filters by organization and `is_active`.
- Delete with restore window, reprocess, cleanup, stuck-job recovery and an owner screen exist since Phase 0 and 0.1.

| Requirement | State |
|---|---|
| Common company knowledge | Partial: organization-level documents, but chosen per step |
| Reuse across agents | Existing: pick the same document on each |
| Collections or categories | Missing |
| Agent sees only what it was given | Existing |
| Template starter knowledge | Missing |
| Update without duplicates | Existing for `.txt` and `.md`; a PDF needs delete and upload. Same content is refused |
| Status visible, failure recoverable | Existing |
| Respects team permissions | Partial: viewers see the list, not content. No per-document permission |

Ingestion status and the indexed version are separate on purpose: a failed update reports `failed` while agents keep the last version that worked (`has_live_content`).

### Recommended (proposed)

Add `knowledge_collections` and `knowledge_collection_documents`; a step may name a collection. At call start collections resolve to the existing
`document_uuids`, so retrieval does not change. Starter knowledge is a **guide of what to fill in**, never sample facts an agent could quote as true.

### Knowledge against records

| | Knowledge Base | CRM |
|---|---|---|
| Holds | Documents, FAQs, policies, prices | One person's membership, booking, payment status |
| Written by | Staff, on purpose | Staff, agents, connectors |
| Read by agent | Search or whole text | Typed tool, one record |
| If absent | "The team will confirm" | "I can't find that", never a guess |

They never share storage. "What does the gold plan cost?" is knowledge; "when does my plan end?" is a record. The extractor reads tool output, so
extraction variables must not become a way to write CRM data without validation.

## 5. Native CRM

| | A. Tables per vertical | B. Generic custom objects | C. Hybrid (recommended) |
|---|---|---|---|
| Query speed and indexing | Best | Weak: everything through JSON | Best for shared and module data |
| Foreign keys and integrity | Full | Almost none in the database | Full |
| Reporting | Easy per vertical, poor across | Hard | Easy on the shared layer |
| New vertical | Migration and routes each, contacts duplicated | Configuration only | Migration only for real behaviour |
| Customer custom fields | Needs something extra | Native | Capped JSONB |
| Dynamic UI needed | No | Yes, a large build | Only for custom fields |
| Repository fit | Matches typed models and Alembic, but duplicates | The code has no JSONB or GIN today | Matches, with one new precedent |

Option B also fights the agent: a tool needs a definite "membership end date", and generic records make that a runtime lookup that can quietly be absent.

**Separate database or schema per template: no.** Tenants share tables today with application-level scoping. A template schema would
multiply migrations and block reporting across modules, with nothing gained that `organization_id` does not already give.

### Shared core (proposed)

`crm_contacts` (lifecycle `lead` or `customer`; unique per organization on normalized phone, reusing `normalize_telephony_address`),
`crm_activities` (append-only; links to `workflow_runs` with `ON DELETE SET NULL` so an agent purge does not erase history),
`crm_tasks`, `crm_appointments`, `crm_staff` (the customer's own people, optional link to a user), `crm_pipeline_stages`, `crm_custom_field_definitions`.

**Custom fields.** Definitions per organization and object, a capped count (for example 20), typed and validated in the API, stored in one JSONB column.
Reports and filters use typed columns; a custom field gets an index only on request.

## 6. Template modules

A template stays code, as now, and gains a versioned manifest in the spirit of `IntegrationPackageSpec` (proposed):

| A package holds | Today |
|---|---|
| Call flow and instructions | Existing (`build_smb_workflow`, `build_hub_workflow`) |
| Capture variables | Existing |
| Default tools | Partial (calculator, calendar, transfer) |
| Starter knowledge guide | Missing |
| Modules and typed tables | Missing |
| Statuses and pipelines | Missing |
| Views and dashboards | Missing |
| External field mappings | Missing |

Module tables come from Alembic like every other table and exist for everyone; a module is **installed**, not created. `organization_template_installations`
records template, version and installed modules.

**Upgrades.** Additive and opt-in. A new status or field is offered, never forced; nothing the customer edited is overwritten; the version change is audited.
One fix comes first: a Quick setup save rebuilds the definition and loses hand edits, and hub agents store no blueprint at all.

| | Gym | Real estate | Recruitment | Education |
|---|---|---|---|---|
| Contact is | Member or lead | Buyer or seller | Candidate | Student |
| Staff is | Trainer | Broker | Recruiter | Instructor |
| Appointment is | Trial, session | Site visit | Interview | Demo class |
| Module tables | `gym_plans`, `gym_memberships` | `re_properties` | `hr_openings`, `hr_applications` | `edu_courses`, `edu_enrollments` |
| Pipeline | Enquiry to member | Enquiry to closed | Applied to hired | Enquiry to enrolled |

A vertical adds one or two tables and a manifest; contacts, tasks, history, assignment and permissions are reused. Check that reuse before adding a third.

## 7. External CRM

| | Native | External only | Both |
|---|---|---|---|
| Source of truth | Ringent | The CRM | One system per record type, set by the owner |
| Stored in Ringent | Everything | Call history, the external id, a short-lived cached view | Native records plus the external id |
| Matching | Normalized phone | The CRM's search, then the external id | External id first, then phone, never name |
| Duplicates | Unique constraint | Search before create; a doubtful match is not merged | Same, with a review list |
| Update flow | Direct | Synchronous read, queued write | Queued, by policy |
| Sync fails | Not applicable | The call goes on; the write stays queued and visible | Same; both sides stay usable |
| Both changed a record | Not applicable | The CRM wins | The authoritative side wins; the loser is logged and shown |
| Disconnect | Not applicable | Tokens revoked and deleted; history stays; ids kept for a retention period | Same; native data untouched |

**Sync directions.** `native_only` (default), `external_only`, `one_way_to_external`, and `two_way` last, as its own decision after the first connector has run on real data.

### Connector design (proposed)

Extend the `crm` package instead of adding a second integration system. `IntegrationPackageSpec` gains an optional `crm_connector`, a small interface:

```
validate_connection, search_contacts, get_contact, upsert_contact, create_activity, create_task, handle_webhook
```

Start with what the first connector needs; `sync_records`, event subscriptions and a field-mapping UI come when a real need shows.

| Need | Reuse | Add |
|---|---|---|
| Secrets | `external_credentials`, encrypted | Token expiry and refresh |
| OAuth | Nothing: login OAuth only | Authorization flow per provider |
| Connection record | Decide: revive `integrations`, or drop it | `crm_connections` with authority per record type |
| Id map | Nothing | `crm_external_links` (unique per connection and external id) |
| Field map | Nothing | `crm_field_mappings` |
| Outbound writes | `webhook_deliveries` pattern and `external_operations` | `crm_sync_outbox` with a sweeper |
| Inbound webhooks | Signature pattern in telephony routes | Signed route per provider |
| History and errors | Nothing | `crm_sync_log`, a screen for it |

**First connector: Zoho (recommended).** Indian SMB use and existing client code. The post-call push stays until real OAuth replaces the pasted refresh token. Rate limits, pagination and retries come from the outbox, not from each client.

## 8. Agent runtime

```mermaid
sequenceDiagram
    participant C as Caller
    participant P as Pipeline
    participant L as Model
    participant T as CRM tool
    participant D as Postgres
    participant Q as ARQ
    C->>P: Call starts, caller number known
    P->>D: Pre-call lookup by normalized phone
    D-->>P: Contact id and safe summary
    C->>P: I want a trial on Saturday
    P->>L: Prompt with knowledge and tools
    L->>T: check_slots(date)
    T->>D: Query scoped to the run's organization
    D-->>T: Real slots
    L->>T: book_trial(slot, name)
    T->>D: Create appointment, activity, task in one transaction
    T-->>L: Confirmed id
    L->>P: Say the booking only now
    T-->>Q: Outbox row, if a connector is on
```

| In the call, waits for it | Queued through ARQ |
|---|---|
| Find contact, read own record, check slots | Writes to an external CRM |
| Create native lead, appointment, task | Notifications to staff |
| Read from an external CRM, with a short timeout and a fallback line | Reports, summaries |

**Rules that come from the code as it now stands**

- Tool arguments: declared parameters only, owner's values win (`custom_tool._validated_llm_arguments`).
- A tool outside the current step is refused (`_only_if_offered`).
- Output is cut and secret-named fields redacted (`tool_safety.py`). CRM tools must also return only the fields they list.
- Outside writes go through `external_operations`, so a retry cannot repeat them; an unknown outcome is said as unknown. This is at-most-once, not exactly-once.
- New built-in tool: a `ToolCategory`, a Postgres enum migration (precedent `f3c9a1d7e5b2`), a schema union member and a dispatch branch. There is no typed registry yet; it can wait for a second built-in family.
- **Caller ID is not proof of identity.** It finds a record; payment and health details need a further check. What counts as enough is a product decision.
- Tool time on real calls has never been measured, and a turn already takes about 2.1 s (one call). There is no automatic filler speech. Measure the first tool on a real call before adding more.

## 9. Frontend

Reuse `AppSidebar` filters (`requires` and account type), the permission context and shadcn tables.

| Section | Existing | New (proposed) |
|---|---|---|
| Overview | Overview | CRM tiles when a module is installed |
| Agents | Voice Agents, Quick setup, Knowledge base, Tools | Templates, as a choice inside Quick setup first |
| Business CRM | None | Contacts, Tasks, Appointments, then module pages such as Members and Plans |
| Calls | Agent Runs, Recordings | A link from a run to its contact |
| Integrations | None as a page | Connected apps, field mapping, sync history |
| Settings | Team card, Security, Billing, Audit | Team gets a sidebar entry; bulk invite |

- CRM entries appear only after a module is installed; labels come from the template ("Members", not "Contacts").
- Business accounts see Agents, CRM, Overview. Developers also see Models, Tools and API keys as today, on the same API and data.
- Hidden menus are not security: `/tools` is reachable by URL today, which is fine only because the API checks permissions.

## 10. Proposed data model

Everything `crm_*`, `gym_*`, `knowledge_collections` and `organization_template_installations` is proposed. The rest exists.

```mermaid
erDiagram
    organizations ||--o{ organization_users : has
    users ||--o{ organization_users : joins
    organizations ||--o{ organization_invites : sends
    organizations ||--o{ workflows : owns
    workflows ||--o{ workflow_definitions : versions
    workflows ||--o{ workflow_runs : runs
    workflow_runs ||--o{ external_operations : records
    organizations ||--o{ knowledge_base_documents : owns
    knowledge_base_documents ||--o{ knowledge_base_chunks : splits
    organizations ||--o{ tools : owns
    organizations ||--o{ external_credentials : owns
    organizations ||--o{ organization_template_installations : installs
    organizations ||--o{ knowledge_collections : groups
    knowledge_collections }o--o{ knowledge_base_documents : holds
    organizations ||--o{ crm_contacts : owns
    organizations ||--o{ crm_staff : employs
    users |o--o| crm_staff : "may log in as"
    crm_contacts ||--o{ crm_activities : history
    workflow_runs |o--o{ crm_activities : "call activity"
    crm_contacts ||--o{ crm_tasks : about
    crm_contacts ||--o{ crm_appointments : books
    crm_staff |o--o{ crm_appointments : serves
    users |o--o{ crm_contacts : "assigned to"
    users |o--o{ crm_tasks : "assigned to"
    crm_contacts ||--o{ gym_memberships : holds
    gym_plans ||--o{ gym_memberships : sells
    organizations ||--o{ crm_connections : connects
    external_credentials ||--o| crm_connections : authenticates
    crm_connections ||--o{ crm_external_links : maps
    crm_contacts ||--o{ crm_external_links : "known as"
    crm_connections ||--o{ crm_field_mappings : uses
    crm_connections ||--o{ crm_sync_outbox : queues
    crm_connections ||--o{ crm_sync_log : records
```

Every tenant table carries `organization_id` with an index. Customer payment records stay in module tables and have no link to `billing_wallets`, `billing_ledger_entries` or `billing_orders`, which are what the customer pays Ringent.

## 11. Component architecture

```mermaid
flowchart TB
    subgraph UI[Next.js]
      Agents[Agent screens]
      CRMUI[CRM screens - proposed]
      IntUI[Integrations - proposed]
    end
    subgraph API[FastAPI modular monolith]
      Guard[router_guard and permissions]
      Team[Team]
      KB[Knowledge Base]
      CRM[CRM core - proposed]
      Modules[Template modules - proposed]
      Conn[CRM connectors in the crm package - proposed]
    end
    subgraph Runtime[Pipecat call]
      Engine[Pipecat engine]
      Tools[Tool manager and tool_safety]
      CRMTool[CRM tools - proposed]
    end
    subgraph Workers[ARQ]
      Done[Completion jobs]
      Outbox[Sync outbox - proposed]
    end
    PG[(Postgres with pgvector)]
    S3[(MinIO or S3)]
    Ext[External CRM]
    UI --> Guard
    Guard --> Team
    Guard --> KB
    Guard --> CRM
    Guard --> Modules
    Guard --> Conn
    Engine --> Tools --> CRMTool --> CRM
    CRM --> PG
    Modules --> CRM
    KB --> PG
    KB --> S3
    Done --> PG
    CRM -.-> Outbox --> Conn --> Ext
    Ext -.signed webhook.-> Conn
```

## 12. Walkthroughs

**A. New gym.** The owner signs up (Business account) and an organization is created. They pick Gym in Quick setup; the flow is built as today and, proposed, an installation row turns on the CRM and Gym module. They upload pricing and policies and pick them for the agent (existing). They invite staff one by one (existing; bulk proposed). On a call the agent finds no contact by phone, answers from knowledge, books a trial through a tool, and a lead, appointment, activity and follow-up task appear. The manager sees them under Contacts and Tasks, with a link to the recording.

**B. Existing Zoho.** Same template, mode `external_only`. Zoho today is a post-call push with a pasted token, tested only with mocks; OAuth, search and mapping below are all proposed. The owner authorizes Zoho and maps Contact fields, with suggested defaults. On a call a search runs with a short timeout; on timeout the agent carries on and says the team will confirm. Writes queue through the outbox and show in sync history. Disconnect revokes and deletes the tokens; call history stays and nothing is deleted in Zoho.

**C. Both.** The owner sets contacts authoritative in Zoho, appointments in Ringent. A call creates or updates the native record and an outbox row keyed by organization, record and version. A retry or duplicate webhook hits the unique `crm_external_links` row and changes nothing. A failure stays visible with a retry button. Each record type shows its authoritative system.

**D. Team.** The owner invites a receptionist and a sales executive. An enquiry makes a lead assigned to sales by a simple rule. The sales executive's list shows only assigned leads, enforced in the query, so a direct API call gets no more. The manager sees everything. Billing and integration settings return 403 for both. Assignments and status changes go to `crm_activities`, sensitive ones to `audit_events`.

**E. Different templates.** Gym, Real Estate and Recruitment share routes, permissions, contacts, tasks, appointments, history and connectors (section 6). Each adds a manifest, one or two tables and its labels, with no copy of the backend.

## 13. Security and tenant isolation

| Item | State |
|---|---|
| Stored secrets | Encrypted by column type, including flow node secrets and agent model overrides (`api/db/encrypted_json.py`). Existing rows need the migration script |
| Keys | One dedicated key, old keys readable during a move, rotation by script. Key loss loses the data; back it up apart |
| Outbound URLs | One policy in all modes, every hop checked, connection pinned for HTTP and aiohttp. Exceptions are exact entries in `OUTBOUND_URL_ALLOWED_HOSTS` |
| Tool calls | Declared arguments only, per-step check, output reduced, values not logged at INFO |
| Tenant isolation | Application level, no row-level security. CRM must use one scoped query helper, plus a cross-tenant test per route. Row-level security stays a later option |
| Field-level access | Missing. Needed for payment and health fields; proposed as a permission applied in the API response |
| Audit | Outcome recorded after the action. Add CRM events; do not log record bodies |
| Export and deletion | Missing for CRM. Each tenant table must join organization deletion, and contact deletion must reach activities and external links |
| Legal | Customer personal data, recordings and consent need a review under Indian privacy law. Flagged, not researched |

**Open items CRM inherits:** see "Security foundation" in `PRODUCTION_CHECKLIST.md`, notably headers typed into an HTTP tool, still in clear.

## 14. Alternatives

| Choice | Chosen | Rejected, and why |
|---|---|---|
| Deployment shape | Modular monolith | Microservices: nothing here outgrows it. The real limits are DB pool and call concurrency, per process |
| CRM storage | Hybrid | Tables per vertical (duplication); custom objects (no integrity, big UI) |
| Sync engine | Outbox on ARQ, as webhooks do | A sync service or iPaaS: cost and a new moving part before one connector exists. Nango is not in the repo |
| Vector store | Existing pgvector | A dedicated one: no evidence of need |
| Role model | Static presets plus record scope | A role builder: a large UI for a need not yet seen |
| Agent access | Typed tools | Text-to-SQL or an MCP on the database: cannot be authorized per field |

Cost sits mainly in the CRM UI and connector upkeep, not infrastructure. CRM reads in a call add database load per turn; the pool is 5 plus 10 per process by default. Measure before launch.

## 15. Database migration

- Alembic, single head, additive tables first. For the core, no existing table changes shape except `organization_users.record_scope`, with a default.
- Enum changes follow the established pattern, since Postgres enums cannot be dropped easily.
- JSONB is new here: custom fields use it from the start; existing `JSON` columns stay.
- Backfilling contacts from `workflow_runs.initial_context` is optional. Caller numbers are personal data, so ask the owner first. There is no phone index on runs, so run it as a batch job.
- `purge_workflow` deletes runs, so CRM links to runs must be `SET NULL`.

## 16. Phased roadmap

Do not start before the Phase 0.1 operator steps are done.

**M1. Team foundation.** Scope: bulk invite, Team in the sidebar, new roles, `crm.*` permissions, `record_scope`. Components: `permissions.py`, `team.py`, `TeamSection.tsx`. DB: one column. Tests: role matrix on real routes, as in `test_phase0_authorization.py`. Dependency: decision on Stack Auth. Risk: role sprawl. Accept: an invited receptionist can do only the listed actions, proven by API tests.

**M2. CRM core.** Scope: contacts, activities, tasks, appointments, staff; scoped query helper; audited APIs. Components: new `api/db/crm_client.py`, `api/routes/crm.py`, `ui/src/app/crm/`. DB: new tables. Tests: real-database isolation per route, assigned-only scope. Dependency: M1. Risk: phone normalization; reuse the existing normalizer. Accept: another organization's id returns 404 on every route, and a contact can be created, assigned and exported.

**M3. Gym module and agent tools (the MVP).** Scope: plans and memberships, template manifest, `find_contact`, `check_slots`, `book_trial`, `create_follow_up`. Components: `workflow_generator`, tool manager, a `crm` tool category. DB: gym tables, installation record, enum value. Tests: text chat first, then real calls with latency measured. Dependency: M2, and calls proven on the phone. Risk: tool latency, identity. Accept: a real call creates one lead and one appointment, a repeat creates none, and the agent says only what the tool confirmed.

**M4. Knowledge collections.** Scope: collections, agent assignment, a starter guide per template. Components: `knowledge_base.py`, `DocumentSelector`. DB: two tables. Tests: an agent reads only its collection. Risk: low. Accept: existing agents behave the same.

**M5. One connector (Zoho).** Scope: OAuth, connection, id links, field map, outbox, history, disconnect. Components: `crm` package, ARQ. DB: four tables. Tests: fake server first, then a real Zoho sandbox. Dependency: M2. Risk: API limits, duplicates. Accept: a duplicate webhook creates nothing, a failure is visible and can be retried, and disconnect removes tokens and keeps data.

**M6. Second template (Real Estate).** Scope: manifest and `re_properties`. Measure lines reused against lines added, and migration effort. Accept: no core table change was needed. If one was, fix the core before a third.

## 17. Risks and decisions for the product owner

**Risks.** The CRM UI is the largest cost and could crowd out call quality, still unproven on real calls. Connector upkeep grows per provider. Agents reading personal data raise the stakes of a wrong answer.

**Decisions needed**

1. Keep Stack Auth, or remove it? Its team routes are off.
2. Is Gym the first pilot, and is there a real gym to run it with?
3. First connector: Zoho as recommended?
4. Do trainers need logins in the MVP? Recommended: no.
5. What may an agent say on caller ID alone?
6. Do payment records in the MVP mean status only? Recommended: yes, with no gateway.
7. Data retention after disconnect, and how long external ids stay.
8. Legal review of personal data before any real customer records.
9. Do viewers get `crm.view`?

## Decision matrix

| Capability | Already exists | Partial | Missing | Recommended action |
|---|---|---|---|---|
| Organization and workspace | Organizations, membership, switching | | | Keep |
| Team invitations and roles | Invites, 5 roles, enforcement | Stack Auth has no team routes | Bulk invite, business roles | Extend (M1) |
| Team assignments and shifts | | | Assignment, record scope, shifts | Assignment in M2; shifts only on demand, as business data |
| Knowledge Base | Upload, processing, retrieval, lifecycle, owner screen | PDF replace | Collections | Keep; add collections (M4) |
| Agent Knowledge Base access | Per-step assignment, ownership checks | UI sets one list across steps | Organization-wide default | Resolve collections to `document_uuids` (M4) |
| Integration registry | Package spec and loader | No tool or connector field; `integrations` table unused | | Add optional `crm_connector`; decide on the table |
| External CRM connectors | | HubSpot, LeadSquared, Zoho push, mocks only | Read tools, OAuth, Salesforce, Pipedrive | One real connector (M5) |
| Native CRM | | | All of it | Hybrid core (M2) |
| Template-specific CRM modules | Flow templates | Capture variables | Modules, manifest, versions | Gym first (M3) |
| CRM data APIs and agent tools | Tool framework, safety, operation record | | CRM APIs, CRM tools | M2 and M3 |
| Sync and conflict resolution | `external_operations`, webhook pattern | | Outbox, links, log, conflict rules | M5, one-way first |
| CRM and team frontend experience | Team card, sidebar filters | | CRM and integration screens | M1 to M3 |

## Architecture decisions

1. Modular monolith on the existing Postgres; no new infrastructure for this work.
2. Hybrid CRM: shared typed core, typed module tables, capped custom fields.
3. No database or schema per template.
4. Ringent's existing organizations and roles stay the only identity and permission system.
5. Workspace team and customer workforce are separate models.
6. One authoritative system per record type; no silent merge; two-way sync last.
7. Agents use typed tools only, scoped by the run.
8. Knowledge and records never share storage.
9. Platform billing and customer payment records stay apart.

## Final recommendation

1. **One shared CRM foundation with template modules?** Yes.
2. **Separate database per template?** No, and no separate schema: shared tables plus module configuration, typed tables where a vertical has real behaviour.
3. **Native, External or Both?** All three eventually, Native as default. Ship Native first, External in M5, Both only with an authority per record type.
4. **Knowledge across organization and agents?** Documents belong to the organization; an agent reads only what it is assigned, through collections later. No implicit organization-wide access.
5. **Team and permissions?** Extend the existing roles with CRM permissions and a record scope, enforced in the API and the query helper. Agents act as the run's organization with a fixed tool list, not as a user.
6. **Connectors and the registry?** An optional `crm_connector` on the existing package spec, credentials from `external_credentials`, writes through an outbox, `external_operations` guarding repeats.
7. **MVP?** M1, M2 and M3: a gym whose agent turns real calls into leads, appointments and assigned follow-ups in Ringent's own CRM. Everything else waits for that to work on real calls.

## Build status (2026-11-02)

Built on `feat/rebrand-ringent`, uncommitted, tested locally against the real test database. Nothing has run against a real
Zoho org or on a real phone call. Open items are in `PRODUCTION_CHECKLIST.md`, "Business platform".

| Area | Where | Notes |
|---|---|---|
| Roles and permissions | `api/services/auth/permissions.py` | manager, sales, front_desk, staff; `crm.*`, `knowledge.*`, `integrations.*`; `RECORD_SCOPE_DEFAULTS` |
| Record scope | `organization_users.record_scope`, `api/services/crm/access.py` | `crm_actor(permission)` builds the scope; every query in `api/db/crm_client.py` applies it |
| Data model | `api/db/crm_models.py`, migration `e5c2b8f4a1d9` | DDL frozen as SQL in the migration; staff overlap is an exclusion constraint (`btree_gist`) |
| CRM API | `api/routes/crm.py` | contacts (leads are `lifecycle = lead`), history, tasks, appointments, availability, stages, sources, custom fields, staff, shifts, leave, schedule, templates, gym |
| Shared writes | `api/services/crm/operations.py` | the same rules for routes and the agent: normalized phone, activity per change, shift check, idempotency keys |
| Availability | `api/services/crm/availability.py` | shifts minus leave minus bookings, in the organization's timezone |
| Templates | `api/services/crm/templates.py` | versioned manifests (Gym, Real estate); install records `organization_template_installations`; additive |
| Knowledge collections | `api/db/knowledge_collection_client.py`, `document_access.with_collection_documents` | nodes keep `document_uuids`; `collection_uuids` expand at call start in all three graph builders |
| Agent CRM tool | `api/services/workflow/tools/crm.py` | `ToolCategory.CRM`; one function per enabled operation; registered like the calendar tool |
| External CRM | `api/services/crm/zoho.py`, `sync.py`, `api/routes/crm_connections.py`, `api/tasks/crm_sync.py` | Zoho v8; outbox `crm_sync_jobs` is also the history; one way, Ringent to Zoho |
| Screens | `ui/src/app/crm/*`, `ui/src/app/workspace`, `ui/src/app/integrations`, `ui/src/app/files/Collections.tsx` | sidebar section BUSINESS; tools page has a Business CRM type |

Deviations from the plan above: OAuth tokens live encrypted on `crm_connections.tokens`, not in `external_credentials` (they
would otherwise show in the credentials list and could be picked for HTTP tools). `crm_sync_log` was folded into
`crm_sync_jobs`. Inbound webhooks and two-way sync were not built.

