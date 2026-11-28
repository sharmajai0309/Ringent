# Business workspaces: findings, design and status

Started 2026-11-05. This document is the living record of the business-workspace overhaul (several businesses, each with its own CRM, agents, numbers and knowledge, inside one Ringent account). It is updated at the end of each stage; the status table at the bottom says what is built and what is not.

## 1. What existed before (Stage 1 findings, from the code and the local database)

| Area | Finding | Where |
|---|---|---|
| Account | `organizations` is the only boundary. There is no "business" entity. | `api/db/models.py` |
| CRM | 12 tables, all carrying only `organization_id` (stages, lead sources, contacts, activities, staff, shifts, time off, tasks, appointments, custom fields, connections, sync). One CRM per organization. | `api/db/crm_models.py` |
| Templates | `organization_template_installations` has one row per (organization, template). Installing Gym and Real Estate in one account put both into **one** pipeline, one source list, one custom-field list and one contact table. In the local database organization 1 has both templates and 10 stages, 8 sources and 7 custom fields that are a merge of the two. | `api/services/crm/templates.py` |
| Gym | `gym_plans`, `gym_memberships`, `gym_attendance` exist (organization-scoped). Missing: freeze/hold with allowance, trainers beyond generic staff, sessions/classes, gym payments, member profile fields, real dashboard figures beyond counts. | `api/db/crm_models.py`, `/crm/gym/*` |
| Real estate | A manifest only (stages, sources, fields). No properties, listings, site visits, offers tables or screens. | `templates.py` |
| Agents | `workflows` (agents) have `organization_id` only; nothing says which business an agent serves. | `api/db/models.py:732` |
| Telephony | `telephony_phone_numbers` / configurations are organization-level; no business, no explicit agent view. | `api/db/models.py:554` |
| Knowledge | `knowledge_collections` and `knowledge_base_documents` are organization-level. Deleted-document retention exists (restore within a retention window). | `api/db/crm_models.py`, `models.py:1551` |
| Isolation | Every CRM read/write takes `organization_id` first (`CrmClient`); a record id from another organization reads as missing. Within an organization there is no second boundary. | `api/db/crm_client.py` |
| UI | `/crm` pages (activities, appointments, contacts, gym, pipeline, settings, tasks), one sidebar (`AppSidebar.tsx`), no business switcher. | `ui/src/app/crm`, `ui/src/components/layout` |
| Billing / subscription / support | Wallet, top-up with bonus, plans, subscription page and native support exist from earlier phases; the billing page still says to contact support when Razorpay is not configured; no admin billing test mode. | see 12, PRODUCTION_CHECKLIST |
| Database | PostgreSQL 17 (pgvector image), Alembic head `b5d7a2c9e4f1` at the start. |  |

## 2. Design

### 2.1 The workspace entity

`business_workspaces(id, organization_id, name, slug, template_key, status, settings, created_by_user_id, created_at, updated_at)`

- `UNIQUE (organization_id, id)` so other tables can point at the pair; `UNIQUE (organization_id, slug)`.
- Archived, never deleted (foreign keys are `RESTRICT`).
- `business_workspace_members(business_id, organization_id, user_id)`: which team members may open which business. Owners and admins see every business; others only the ones they are assigned to. Existing members are assigned to every business created by the migration, so nobody loses access they had.

### 2.2 How every business record is tied to its business

Each business-owned table gets `business_id` and a **composite foreign key** `(organization_id, business_id) -> business_workspaces(organization_id, id)`, so a row can never name a business of another organization. Child rows that point at a parent in the same business (membership -> contact, appointment -> staff, contact -> stage) use a composite key on `(organization_id, business_id, parent_id)`, so a membership can never join a member of another business.

| Table | `business_id` | Notes |
|---|---|---|
| crm_pipeline_stages, crm_lead_sources, crm_custom_field_definitions | required | uniqueness moves from per organization to per business |
| crm_contacts | required | phone uniqueness per business: the same person may be a gym member and a property buyer |
| crm_activities, crm_tasks, crm_appointments | required | |
| crm_staff (+ shifts, time off through staff) | required | |
| organization_template_installations | required | one template per business |
| gym_plans, gym_memberships, gym_attendance | required | |
| workflows (agents), telephony_phone_numbers, knowledge_collections, knowledge_base_documents | optional | "unassigned" until the owner picks a business; never guessed |
| crm_connections (external CRM) | optional | organization-level until moved per business |

### 2.3 Access

Every CRM route resolves the active business from the `X-Business-Id` header (a path/query fallback is not used), checks it belongs to the caller's organization and that the member may open it, and passes `business_id` to every query. Generic helpers refuse to run on a business-owned model without a `business_id`, so a forgotten argument fails loudly instead of leaking rows. Agent tools get the business from the agent (workflow) they run for.

### 2.4 Migration and reconciliation

For every organization that has CRM data or template installations the migration creates one workspace per installed template (named after the template) and, if CRM rows exist without any installation, one "Main business" workspace. Rows are assigned like this:

1. gym tables -> the organization's gym workspace.
2. stages, sources and custom fields -> every workspace whose template manifest contains them (copied per business, so each business keeps its own list).
3. contacts, activities, tasks, appointments, staff with no clear owner (more than one template installed) -> the **first installed** template's workspace **and** one row in `workspace_reconciliation` per organization and table, with the count, so the owner can review. Nothing is deleted.

`workspace_reconciliation(organization_id, table_name, rows_assigned, assigned_business_id, reason, created_at)` is the report.

### 2.5 Template installation

Installing is per business: `POST /api/v1/businesses/{id}/template` installs into that business only, additively (existing stage/source/field by key/name is kept), versioned, idempotent. The old `POST /crm/templates/{key}/install` creates (or reuses) the business for that template so existing clients keep working.

## 3. Status

Labels: **Done** = built, tested on the database or in the UI test run; **Partial** = works, a stated piece is missing; **Not verified** = not run in a browser or against the real provider.

| Stage | State |
|---|---|
| 1. Inspect and map | Done (this document). |
| 2. Workspace model, migration, isolation | Done. One enforced layer (`business_scope.py`) plus composite foreign keys; 14 tests (`test_business_workspaces_db.py`), the select filter was mutation-tested. Migration `c7d4e1a9b3f6` was dry-run on a restored copy of the dev database. |
| 3-4. Shared CRM, Gym CRM | Done on the backend and in the UI (members, plans, memberships with renewal/extension/cancel, freeze policy and allowance, payments and dues, attendance, trainers, sessions and bookings, dashboard): `test_gym_rules.py` (23), `test_gym_crm_db.py` (17). Not verified in a browser. |
| 5. Real Estate CRM | Done on the backend and in the UI (properties with type attributes and status machine, buyers, sellers, enquiries, site visits as CRM appointments with double-booking protection, offers, brokers, documents as records not files): `test_estate_crm_db.py` (8). Not verified in a browser. Partial: documents hold a reference, not an uploaded file. |
| 6. Business switcher, navigation, CRM UI | Done: switcher, Businesses page and connections view, template-driven CRM tabs, shared table/filter/state kit; frontend tests added. Not verified in a browser. |
| 7-8. Agents, telephony, recordings, knowledge | Done for assignment, connection states, cross-business refusal and run filter by business (`test_business_resources_db.py`, 11). Partial: assignment is done on `/businesses/[id]`, not on the numbers or agent-creation pages; the knowledge page has no All/Active/Processing/Failed/Archived sections beyond Trash. A number shows "connected" when it is routed to an agent, which is not a provider check. |
| 9. Billing UI and test mode, subscription, support | Done: `/superadmin/billing-test` with env-gated, admin-only, audited test mode (`test_billing_test_mode_db.py`, 9); honest payments-unavailable notice replaces "contact support"; subscription page redesigned (included minutes left, wallet balance, plan comparison cards, confirm dialogs, downgrade check); support centre has a help centre, status filters and priority chips. Partial: no ticket attachments. Not verified: a real Razorpay checkout in the browser, and the new pages in a browser. |
| 10. Isolation tests, journeys, final report | Done: `test_e2e_journeys_db.py` (journey A gym, journey D support, manipulated ids across businesses and organizations); journey B is `test_business_resources_db.py`, journey C is `test_billing_test_mode_db.py`. These are API and database journeys through the real routes, not browser journeys. |

## 4. Billing test mode

`/superuser/billing-test/*` (page: `/superadmin/billing-test`) exists to try the money paths without a real payment. It answers 404 unless `BILLING_TEST_MODE_ENABLED=true` and `ENVIRONMENT` is not `production`, so it cannot be turned on in production by a setting alone. Only platform admins reach it. A test grant is capped (`BILLING_TEST_MAX_GRANT_MINOR`, default Rs 10,000) and limited per organization per day (`BILLING_TEST_DAILY_CAP_MINOR`, default Rs 50,000). Simulated payments create `test_order_*` orders and send the same webhook event the real gateway sends, once or several times, so the bonus and the "credited once" rule are exercised by the real code; a refund works for test payments only. Simulated call usage uses the same decision as a real call (included minutes first, then the wallet). Every ledger row it writes is marked test, and every action is written to the audit log as `billing_test.*`.

## 5. Gym simulation and its fixes (2026-11-05)

The FitZone simulation (`api/tests/gym_sim/`, run id `gymsim-final`) found seven defects and six missing agent abilities; the fixes are in `gymsim-fix` tests (`test_fix_*.py`) and listed in `PRODUCTION_CHECKLIST.md`. Permissions added: `crm.contacts.delete`. Support-ticket visibility policy: author, or `billing.view` roles. The gym agent can now quote opening hours and plan prices from the business settings, report freeze days, list, move and cancel the caller's own appointments (all after the full-name check) and record a complaint as a task. Time-dependent gym logic reads `api/services/clock.py`, which is the real time unless a test pins a virtual one (never in production).

## 6. Caller identity, RAG relevance, opening hours and the clock (2026-11-05)

The phone agent proves who a caller is with a one-time code to the registered mobile; private operations ask the backend whether this call is verified for this contact (the model never decides). Retrieval drops passages below a per-model relevance bar (MiniLM: cosine 0.45 or 40% of the caller's words), so a question the documents cannot answer reaches the model with no passages. Opening hours and holidays live in the business settings, edited on the business page and read by the agent's `business_info`. Time-dependent logic (gym, plan periods, campaign window and retries, overdue tasks) reads `api/services/clock.py`.

## 7. Pilot readiness (2026-11-05)

Trainer role: an "assigned records" member linked to staff records sees the members whose gym profile names that staff member as trainer, or who are booked with them (`_contact_scope`); the role manages its own sessions and never sees money, billing, settings, email, address, emergency contacts or custom fields. Caller verification can send real SMS through Plivo with India DLT fields (fail-closed). Calls reserve part of the wallet while running and are cut to what the wallet can pay. Vector search is exact for organizations up to 20,000 passages, because an ivfflat index built on little data returns wrong neighbours without any error.

## 8. Connecting an agent from the business page (2026-11-06)

Each agent card on `/businesses/[id]` can connect a phone number (the number then answers this agent and the phone provider is updated through the same code as the Telephony page), turn the business CRM on or off for the agent (the organization's CRM tool, created from the business template if none exists, added to every talking step and published), and attach or detach a knowledge collection (published). A number or collection that belongs to no business is moved into this one; one of another business is refused. Route: `POST /businesses/{id}/agents/{agent_id}/connect` (needs agents.edit, plus telephony.manage or knowledge.manage).

