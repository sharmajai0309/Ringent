# Ringent: features and technical specification (for developers)

State: branch `feat/rebrand-ringent`. See also `HANDOFF.md` (what is done and what needs a decision),
`PRODUCTION_CHECKLIST.md` (what must be true before launch) and `AGENTS.md` (repo layout and conventions).
The plain-language version for customers is `FEATURES_CLIENT.md`.

Status tags: **Done** (built, covered by tests), **Untested live** (built and unit/integration tested, never run against the
real third party), **Planned**.

---

## 1. Architecture

| Layer | Technology | Location |
|---|---|---|
| API | FastAPI, SQLAlchemy async, Alembic, Postgres, Redis, ARQ workers | `api/` |
| Voice engine | Vendored pipecat fork; one pipeline per call (STT, LLM, TTS, transport) | `pipecat/`, `api/services/pipecat/`, `api/services/workflow/pipecat_engine*.py` |
| UI | Next.js 15, React 19, Tailwind, shadcn/ui, generated API client (`npm run generate-client`) | `ui/` |
| Telephony | Provider modules behind one interface: Plivo, Twilio, Vonage, Telnyx, Exotel, Vobiz, Cloudonix, Asterisk ARI | `api/services/telephony/providers/<name>/` |
| Integrations | Calendar (Cal.com), WhatsApp, email follow-up, CRM, BigQuery, tracing (Langfuse/Noveum/Tuner), Paygent | `api/services/integrations/` |
| Storage | Postgres (data), MinIO/S3 (recordings, transcripts, documents) | `api/services/storage*` |
| Docs | Mintlify | `docs/` |

A call: provider webhook or websocket reaches `/api/v1/telephony/inbound/run`, which finds the route by the called
number (`TelephonyPhoneNumberModel.inbound_workflow_id`), creates a `WorkflowRun` and starts the pipeline. The engine walks the
workflow graph: each node has a prompt, optional tools and extraction variables; edges are LLM tools the model calls to move on.
At the end the engine extracts variables, classifies a call disposition, writes `gathered_context`, charges the wallet and runs
follow-up nodes (email, WhatsApp, webhooks).

## 2. Business module (the product for small businesses)

### 2.1 Accounts, sign-up, profile — Done
- One `account_type` per organization (`business | developer | enterprise`), chosen at sign-up step 3, switchable in Settings, lockable by a superuser (`/superadmin/companies`). Changes landing screen and menu only. `api/services/account_type.py`.
- Sign-up: account, then `/onboarding` (company, then business nature and type). Profile: `GET/PUT /api/v1/onboarding/profile`.
- Auth: local email/password (bcrypt, per-IP and per-email rate limits, lockout), Google and GitHub OAuth (`api/routes/oauth.py`; **Untested live**, needs real OAuth apps), Stack Auth optional.
- Trial credit: amount in `platform_settings` (superuser), granted once at profile completion for business accounts.
- Admin panel: approval, account type and lock, trial credit, company details.

### 2.2 Quick setup — Done (Untested live with a real Plivo account)
`POST /api/v1/onboarding/smb-setup` (`api/routes/onboarding.py`, service `api/services/onboarding/smb_setup.py`).

Request: `business_name`, `business_type` (9 keys in `smb_industries.py`), `language` (`hi|en`), `agent_gender`, `agent_name`,
`details`, `plivo{auth_id, auth_token, phone_number, country_code}`, optional `hours`, `calendar`, `whatsapp`, `owner_email`, `owner_phone`.

Steps (each reported in `steps[]`; a failure stops the rest, a rerun continues): `telephony` (Plivo config; found by Auth ID, then name),
`number` (ownership checked by `PlivoProvider.validate_phone_number`), `calendar` (Cal.com tool + credential), `transfer`
(Transfer Call tool, see 2.5), `agent` (create or update; refuses an agent that is not the generated one), `attach` (number to
agent), `link` (number to the Plivo Application via `PlivoProvider.link_number`: `POST /v1/Account/<id>/Number/<n>/ {app_id}`).
Idempotent per number. The Plivo Application with our answer URL is created on config save (`_ensure_application_id`).
Permissions: `TELEPHONY_MANAGE`, `AGENTS_EDIT`, plus `TOOLS_MANAGE` when a calendar or owner phone is given.
`update_workflow` merges existing `workflow_configurations` with `call_dispositions` and publishes.

### 2.3 Ready-made agent template — Done
`api/services/workflow_generator/smb_template.py` (`build_smb_workflow`). Pure function, returns `{name, workflow_definition}`.

Graph: Global node, `start call` (opening), `Ask Name` (5), extra details (10+), `Ask Day and Time`/`Find a Time` (6),
`Confirm Booking`/`Book the Time` (2), `End Call` (4); message path `Message: Name` (20) and `Take a Message` (21, extracts
`customer_name`, `message`); follow-up nodes: WhatsApp (7), owner email for booking (8) and message (9).
Design rules (from live tests on Groq `gpt-oss-120b`, see PRODUCTION_CHECKLIST): one question per node; global prompt does not
describe the whole procedure; fixed `greeting`; `transition_speech` on edges for statements.
Outcomes: `CALL_DISPOSITIONS` = `appointment_booked`, `message_left`; follow-ups use `disposition_matches` on them.
Opening hours: `BusinessHours(days, open_time, close_time, closed_dates, timezone)` adds an `# OPENING HOURS` block using
`{{current_weekday_<tz>}}` and `{{current_time_<tz>}}` (rendered by `render_template` at call time); the model compares, no code check.
Transfer: `OwnerTransfer(tool_uuid)` puts the tool on the start node with a rule to use it when the caller asks for a person.

### 2.4 Owner dashboard — Done
`GET /api/v1/organizations/reports/business-summary?days=7|30&timezone=` → `{calls, bookings, minutes, daily[], recent[]}`.
`api/services/reports/business_summary.py` (pure `summarize`), query `ReportsClient.get_business_summary_runs`.
Counts telephony modes only (`WORKFLOW_RUN_MODES_BY_CHANNEL["telephony"]`), so browser and text tests are excluded.
Booking = `gathered_context.appointment_day` and `appointment_time` both non-empty. UI: `ui/src/components/business/BusinessStats.tsx`.

### 2.5 Transfer to owner — Done (Untested live)
Transfer Call tool (`category=transfer_call`, config `destination_source=static`, `destination` E.164, `messageType=custom`, spoken line
from `transfer_message(language)`). Created by `create_transfer_tool` in the onboarding actions (same name reused on rerun, tuned
settings kept). Providers: Plivo supports transfers, Exotel does not. A failed or unanswered transfer returns a tool result and the
conversation continues; the opening prompt tells the model to offer a message. In text chat transfers always fail
("not available in text chat tests"), which is how the fallback was tested.

### 2.6 Wallet and billing — Done (Untested live: real Razorpay payment)
`api/services/billing/`: prepaid wallet, per-minute rates, `charge_completed_run`, trial credit, Razorpay checkout and webhook,
low-balance mail (`balance_notice_kind`, `BILLING_LOW_BALANCE_MINUTES`, stateless: fires once per threshold crossing).
`BILLING_ENABLED` switches it (off in dev). UI: `WalletCard`, `/billing`.

### 2.7 Edit agent settings without Quick setup — Done
`GET /api/v1/onboarding/smb-agent[?workflow_id=]` and `PUT /api/v1/onboarding/smb-agent/{workflow_id}` (`api/routes/onboarding.py`).
- **Storage:** Quick setup writes `workflow_configurations["smb_settings"]` (`api/services/onboarding/smb_agent.py`, `version: 1`):
  `business_name, business_type, language, agent_gender, agent_name, details, hours, faqs[], owner_email, owner_phone,
  calendar_tool_uuid, transfer_tool_uuid`. A workflow without a valid `smb_settings` is not a generated agent (404 here).
  No secrets are copied: the Cal.com key stays in its credential and the WhatsApp token in its node.
- **GET:** the newest active generated agent of the organization (or the given `workflow_id`), `{workflow_id, workflow_name, settings}`.
  409 when the saved settings no longer validate. Permission `AGENTS_EDIT`.
- **PUT:** body `AgentSettings` (same model Quick setup extends). Rebuilds with `build_smb_workflow`, reusing the calendar tool uuid,
  the WhatsApp node read from the released definition (`whatsapp_from_definition`), and creating or updating the transfer tool when
  `owner_phone` is set (dropped from the start node when empty). The workflow **name is kept** (Quick setup recognises its own
  agent by it). Existing `workflow_configurations` are merged (`call_dispositions` re-applied, hand-tuned keys kept), then the
  agent is updated and published. `TOOLS_MANAGE` is also required when `owner_phone` is set.
- **Not editable here:** Plivo account, number, Cal.com key and WhatsApp credentials (rerun Quick setup).
- **UI:** `/agent-settings` (`ui/src/app/agent-settings`), button "Edit my agent" on Overview.
- Tenant scoping: both calls use `db_client.get_workflow(..., organization_id=...)`.

### 2.7b Languages — Done (regional ones are beta)
`api/services/workflow_generator/smb_languages.py`: `TEXT[lang]` (23 fixed lines + `style`, `gender_f`, `gender_m`), `TEMPLATE_TEXT` (WhatsApp body suggestion),
`VOICE_LANGUAGE` (agent language to the Sarvam code), `WHATSAPP_LANGUAGE` (Meta template code), `LABELS`, `BETA_LANGUAGES`.
Languages: `hi, en` (original), `hinglish` (Devanagari Hindi with English words; the model answers in English when the caller speaks English; Roman-script Hindi is
deliberately not used, it reads badly over the Hindi voice), `mr, ta, te, bn, kn` (native script; their first-person verbs carry no gender, so `gender_f/gender_m` are empty).
Gujarati, Malayalam and Punjabi are left out: Deepgram has no code for them, so the managed transcriber would fall back to auto-detect.
Industry example questions fall back to the English one for the new languages (the model words its own).
**The voice follows the language:** the quick-setup/edit closure `update_workflow` calls `_voice_language_override` (`api/routes/onboarding.py`).
On Ringent-managed models (an organization on the managed default, or `mode: managed`) it writes a workflow-level
`model_configuration_v2_override` (managed, the agent's Sarvam language, the voice/model/speed the agent already had); an organization on its own keys is left alone.
This runs the usual live validation of the override against the providers. `LanguageCode` (API), `LANGUAGES` (template) and `ui/src/lib/agentLanguages.ts` must list the same codes (a test checks the first two).

### 2.7c Setup checklist — Done
`GET /api/v1/onboarding/checklist` (`api/services/onboarding/checklist.py`): computed on each call, nothing stored. Required: `agent` (any active workflow),
`number` (an active number routed to an agent, `has_routed_phone_number`), `wallet` (`authorize_call` allows a call), `test` (any web or chat run, `has_run_in_channel`),
`first_call` (any telephony run). Extras, only when the agent has `smb_settings`: `hours`, `email`, `owner_phone`, `faq`. Response: `items[]` (`key,title,hint,href,done,required`),
`done,total,required_done,required_total,ready,complete`. UI: `SetupChecklist` on the business Overview; the browser-test step opens the tester sheet.

### 2.7d Baseline settings, health check and call routing guarantees — Done
- **Baseline** (`api/services/onboarding/baseline.py`, `apply_baseline`): run on every create, rerun and edit. Puts back `max_call_duration` (valid 1..1200 s, default 300),
  `user_speech_timeout` (0.1..5 s, default 0.6), `max_user_idle_timeout` (1..600 s, default 10) when missing or out of range, and always re-applies `call_dispositions`.
  Valid owner values (for example one set in the workflow editor) are kept. The owner's own choices `max_call_minutes` (2, 3, 5, 10, 15, 20) and `reply_speed`
  (`fast` 0.4, `normal` 0.6, `patient` 1.0 s) in `AgentSettings` win when not null; null keeps the live value. `GET /onboarding/smb-agent` reports the **live** values
  (`call_minutes_of`, `reply_speed_of`; null = custom value that is kept).
- **Health** (`GET /api/v1/onboarding/health`, `api/services/onboarding/health.py`): `{ok, problems[{key,message,href}]}` for `voice_unavailable` (managed models missing on the server),
  `wallet_empty` (`authorize_call`), `provider_off` (configuration `inactive`), `agent_off` (an active number routed to a missing or non-active agent), `outcomes_missing`
  (ready-made agent lacking the two call outcomes). An unapproved company cannot call it (the API refuses earlier). UI: `AgentHealth` banner on the business Overview.
- **Routing (`POST /api/v1/telephony/inbound/run`)**: the called number (any carrier spelling that normalises to the stored E.164) plus the account id picks the configuration and number
  (`find_inbound_route_by_account`, fallback `..._by_called_number`); only active numbers on active configurations match; a number with no agent, an agent of another company, or an
  **archived agent** (new: `workflow.status != "active"`) is refused; then signature, concurrency slot, run creation and `authorize_workflow_run_start` (approval, email verification,
  managed models, wallet). Tests: `api/tests/telephony/test_inbound_dispatch_business.py` (real dispatcher and database).
- **What the caller hears** (`api/errors/telephony_errors.py`): every provider's `generate_validation_error_response` speaks `spoken_message(error)`: one short English line ("Sorry, we cannot take
  your call right now..." or, for the concurrent-call limit, "all our lines are busy"). The technical `TELEPHONY_ERROR_MESSAGES` stay for logs and owner notifications only.
- **Inside the agent**: `api/tests/test_smb_call_flow.py` checks for every language, business type and option combination that each call step is reachable from the opening, every
  step can reach the goodbye, pathway names are valid and unique per step, and tools sit only on the steps that need them.

### 2.7e Media WebSocket authentication — Done (not yet proven with a real Plivo call)
`api/services/telephony/ws_auth.py`. Token = `<expiry>.<HMAC-SHA256(secret, "ws1:wf:org:run:expiry")>`, minted by `build_media_ws_url` (path segment for carriers, `?token=` for ARI), TTL
`TELEPHONY_WS_TOKEN_TTL_SECONDS` (default 300, clamped 30..3600). `_handle_telephony_websocket` verifies it first (before any DB read, state change or pipeline), then the existing atomic
`claim_initialized_workflow_run` makes it single-use across workers. Enforcement is on by default; `require_telephony_ws_auth` (called from `api/app.py` and the ARI manager) refuses to start a
reachable deployment (`ENVIRONMENT=production` or `DEPLOYMENT_MODE != oss`) without a strong secret and enforcement. The token is masked by `redact_token`, by the stdlib log intercept
(`api/logging_config.py`) and by a redacted nginx access log (`deploy/templates/nginx.remote.conf.template`, `deploy/local/gateway.conf`). Setup scripts generate the secret.
Tests: `api/tests/telephony/test_ws_auth_hardening.py` and `test_ws_auth.py`.

### 2.7f Deleting agents — Done (storage cleanup untested against real S3/MinIO)
Delete = `PUT /workflow/{id}/status` `archived`, which stamps `workflows.archived_at` (migration `c8e4f2a6b1d7`; agents archived earlier start their clock on the migration day). Restore clears it. It needs the account password (`_check_delete_password`, sign-in rate limit; an OAuth account has none) and returns 409 while the agent answers an active number.
Several at once = `POST /workflow/bulk-archive` `{workflow_ids (1 to 200), password}`: one password check, returns `{archived, skipped: [{id, reason}]}`, and a skipped agent does not stop the others. Selection lives in each `WorkflowTable`, so with folders it is per folder.
`GET /workflow/fetch` adds `archived_at` and `purge_at` (= archived_at + `DELETED_AGENT_RETENTION_DAYS`, default 30, allowed 1 to 365). The daily ARQ job `purge_deleted_workflows` (03:15,
`api/services/workflow/purge.py`) calls `db_client.purge_workflow` for each expired agent: one transaction that locks the row, re-checks it, skips an agent a campaign uses, deletes its runs
(dependants cascade, billing ledger keeps a NULL run), definitions and the agent, then deletes the stored files (`adelete_file` on MinIO, S3 and local). UI: password dialog and ticks in
`WorkflowTable.tsx`; Settings > Deleted agents (`DeletedAgentsSection.tsx`) with restore. Tests: `test_workflow_purge_db.py` (real DB), `test_workflow_archive_password.py`, `WorkflowTable.test.tsx`, `DeletedAgentsSection.test.tsx`.

### 2.7g Provider callback hardening — Done (no real carrier run yet)
Transfer callbacks (`transfer-result`) authenticate before acting: Twilio signature, Telnyx Ed25519 plus `client_state`, Cloudonix transfer-bound token (`ws_auth.mint_transfer_callback_token`);
one outcome wins and provider commands are claimed once in Redis. Cloudonix inbound `X-CX-APIKey` is enforced. Telnyx events tokens expire after 2 h. Production proxy trust must be named
(`FORWARDED_ALLOW_IPS`, Helm `web.forwardedAllowIps`). Details, tests and open questions: `PRODUCTION_CHECKLIST.md`, `STAGING_VALIDATION.md`, `RELEASE_READINESS.md`.

### 2.8 Business FAQ — Done
`faqs: [{question, answer}]` in `AgentSettings` (so also accepted by Quick setup). Limits (checked in the API model and again in
`SmbBusiness`/`Faq`): 30 items, question ≤ 200, answer ≤ 600, 8,000 characters in all, no blank halves; whitespace is collapsed.
Rendered as a `# FAQ` block in the global prompt (`Q:`/`A:` lines); when FAQs exist the opening step gets one more rule: answer
what the FAQ or details cover in one short sentence, then ask whether to book, stay in the step and call no tool. A question the
FAQ does not cover still goes to "Leave a message". Text-chat checked: UPI and bridal-price questions are answered, an unknown
one goes to the message path. UI: question and answer rows on `/agent-settings`. Not in the Quick setup form.

### 2.9 Flag a call — Done
`PUT /api/v1/workflow/{workflow_id}/runs/{run_id}/flag` `{flagged: bool, note: str ≤ 500}` stores
`workflow_runs.annotations.flag = {note, flagged_at, by}` (no migration) or sets it to `null`. 404 for another organization's run or a
`workflow_id` that does not match the run. `business-summary` adds `flagged_count` and `flagged[]` (latest 5:
`run_id, workflow_id, created_at, caller, note`) for the chosen window. UI: `FlagCallControl` on the run page,
"Calls to look at" list in `BusinessStats`.

## 3. Platform features (all account types)

| Feature | Where | Status |
|---|---|---|
| Workflow builder: nodes (start, agent, end, global, trigger, webhook, QA, follow-ups), edges, templates `{{vars}}` | `ui/src/app/workflow`, `api/services/workflow/` | Done |
| Plan My Agent: description to flow | `docs/voice-agent/plan-my-agent.mdx`, `/workflow/create/plan` | Done |
| Agent versions: draft and publish | `/workflow/{id}/create-draft`, `/publish` | Done |
| Tools: HTTP API, MCP, calculator, calendar, transfer call, transfer agent, end call | `api/services/workflow/tools/`, `/tools` | Done |
| Knowledge base: upload, chunk, retrieve | `api/routes/knowledge_base.py`, `/files` | Done |
| Pre-recorded audio, TTS cache | `/recordings` | Done |
| Text chat testing of a workflow | `POST /workflow/{id}/text-chat/sessions` and `.../messages` | Done |
| Browser call test (WebRTC) | `webrtc_signaling.py` | Done |
| Embed on a website (call and chat widget) | `public_embed*.py`, `docs/voice-agent/add-to-website.mdx` | Done |
| Campaigns: CSV upload, concurrency, retries, traffic split, do-not-call | `api/routes/campaign.py`, `do_not_call.py` | Done |
| Call dispositions and mapping | `docs/developer/call-dispositions.mdx` | Done |
| Webhooks after calls | `docs/developer/webhooks.mdx` | Done |
| QA scoring of calls | `api/services/workflow/qa/` | Done |
| Reports, usage, recordings, transcripts | `/reports`, `/usage` | Done |
| Team roles and permissions, invites, audit log | `api/services/auth/permissions.py`, `audit_log.py` | Done |
| API keys and public API / SDKs | `/api-keys`, `docs/sdks` | Done |
| Models: managed (Ringent-managed Groq + Deepgram + Sarvam), or own keys | `api/services/configuration/managed.py` | Done |
| Multi-provider telephony | `api/services/telephony/providers/*` | Done, only Plivo has Quick setup |

## 4. Data model (business-relevant tables)
`organizations(account_type, account_type_locked)`, `users`, `platform_settings`, `workflows` (+ `workflow_definitions`:
`workflow_json`, `workflow_configurations`), `workflow_runs` (`mode`, `gathered_context`, `usage_info`, `annotations`,
`initial_context`), `telephony_configurations`, `telephony_phone_numbers(inbound_workflow_id)`, `tools`, `credentials`, wallet and
ledger tables, `knowledge` documents. Migrations in `api/alembic/versions` (additive).

## 5. Configuration (main variables)
`DATABASE_URL`, `REDIS_URL`, `BACKEND_API_ENDPOINT` (public HTTPS, needed by Plivo), `BILLING_ENABLED`, `BILLING_LOW_BALANCE_MINUTES`,
`BILLING_MIN_BALANCE_MINOR`, `DELETED_AGENT_RETENTION_DAYS`, `TELEPHONY_WS_TOKEN_SECRET`, `EMAIL_PROVIDER` (`log|resend|smtp`), `EMAIL_FROM`, `DEPLOYMENT_MODE`, Google/GitHub `*_OAUTH_*`,
Razorpay keys, managed-model keys (Groq, Deepgram, Sarvam). Full list: `docs/developer/environment-variables.mdx`.

## 6. Testing
- Backend: `cd api && pytest tests/` (about 4,250 tests). CI env in `.github/workflows/api-tests.yml`. Lint: `ruff check api --select I --select F401 --fix`, `ruff format api`.
- UI: `tsc --noEmit`, `npm run lint`, `npm test` (vitest), `npm run build`.
- Live-ish: text chat against the dev API (`/workflow/{id}/text-chat/...`) uses no TTS/STT quota. Free-tier keys: test sparingly.
- Never run tests or migrations against a shared database.

## 7. Adversarial checks
See section 9 once the break-it pass has been run.

## 8. Known gaps (also in PRODUCTION_CHECKLIST)
No real phone call, Plivo account, Razorpay payment, Google/GitHub login or Docker image build has been run. Text-chat runs
store `end_call` as the outcome even though the engine log shows the refined one (voice not yet checked). Plivo number
purchase and India KYC by API are planned and blocked on telephony-partner answers. Pricing tiers are not defined.

### Security foundation
Secrets: `api/db/encrypted_json.py`. Outbound URLs: `api/utils/url_security.py`. Tool calls: `api/services/workflow/tools/tool_safety.py`. Outside writes: `api/services/external_operations.py` (at-most-once). Key moves: `scripts/encrypt_credentials.py`. Design and status: `architecture/06-security.md`.
