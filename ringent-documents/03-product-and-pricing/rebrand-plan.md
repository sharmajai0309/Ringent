# RingSaathi — Rebrand & De-Dograh Plan

> **Superseded 2026-10-23:** the product is now called **Ringent** (`ringent.in`). This file is the record of the earlier Dograh to RingSaathi plan and still says RingSaathi on purpose. See `HANDOFF.md`.

Goal: turn this fork into **RingSaathi**, an independent voice-AI SaaS.
Everything that works today keeps working (or works better), and the running
product makes **zero** network calls to any Dograh-owned service.

Decisions (2026-10-05):

| Topic | Decision |
|---|---|
| Brand | **RingSaathi** (code slug `ringsaathi`, env prefix `RINGSAATHI_`) |
| Upstream | No more Dograh updates — we own all fixes |
| Billing | Razorpay wallet + usage ledger; block calls on low balance |
| Knowledge Base | Self-hosted Docling (replaces MPS document processing) |
| License | Keep Dograh's BSD-2 copyright notice in `LICENSE` (required) and add ours |

Work happens on branch `ringsaathi`. Tick boxes as phases land.

Verification for "no Dograh connection" (run at the end of every phase):

```bash
git grep -nE "services\.dograh|api-leads\.dograh|app\.dograh|docs\.dograh|phc_ItizB1|dograh-hq|dograhai/" -- . ':!pipecat' ':!REBRAND_PLAN.md' ':!LICENSE' ':!api/alembic/versions'
```

---

## Phase 1 — Stop data leaving to Dograh

- [x] **PostHog**: remove Dograh's hardcoded key `phc_ItizB1…` and default telemetry to off
  - `docker-compose.yaml` (api + ui services), `deploy/hostinger/docker-compose.yaml`, `deploy/helm/dograh/values.yaml`
  - `api/constants.py` `ENABLE_TELEMETRY` default → `false`
- [x] **Org bootstrap**: stop minting a Dograh service key and Dograh-managed Cloudonix SIP on every sign-up
  - `api/services/organization_bootstrap.py` → only mark the org bootstrapped (BYOK, no MPS)
  - `api/services/mps_billing.py` no longer called
- [x] **Lead forms** (send name/phone/company to `api-leads.dograh.com`)
  - Remove `ui/src/components/lead-forms/*` (HireExpertModal, HireExpertNudge, OnboardingModal, onboardingServiceClient)
  - Remove usages: `AppSidebar.tsx` "Hire an Expert", `auth/AuthEnterpriseCTA.tsx`, `BuyCreditsControl.tsx` text
- [x] **Version check** against Dograh's GHCR images
  - `ui/src/app/api/config/latest-version/route.ts`, `ui/src/hooks/useLatestReleaseVersion.ts` → removed
- [x] **Community/marketing links**: Slack (`AppLayout.tsx`), GitHub star badge, GitHub issues link, event banner

## Phase 2 — Replace Dograh's hosted service (MPS) with in-repo code

All MPS traffic goes through `api/services/mps_service_key_client.py` + `MPS_API_URL`.

- [x] **2.1 Agent generator** (`/workflow/create/template`, `api/routes/workflow.py`)
  - New `api/services/workflow_generator/` — uses the org's own configured LLM to produce workflow JSON
  - Validate with existing workflow DTO validation; one retry on invalid JSON
  - Built-in starter templates (restaurant booking, clinic appointment, lead qualification, support) that need no LLM
- [x] **2.2 Knowledge Base processing** (`api/tasks/knowledge_base_processing.py`)
  - New `api/services/document_processing/` using **Docling** (`DocumentConverter` + `HybridChunker`)
  - Returns the same shape MPS returned: `full_text`, `chunks[{chunk_text, contextualized_text, chunk_index, chunk_metadata, token_count}]`, `docling_metadata`
  - Runs in the ARQ worker (heavy); add `docling` to `api/requirements.txt`
- [x] **2.3 Recording transcription** (`api/routes/workflow_recording.py`) → org's own STT (Deepgram pre-recorded REST; Groq Whisper fallback)
- [x] **2.4 Voice lists** (`api/routes/user.py` `get_voices`) → per-provider adapters in `api/services/voices/` (ElevenLabs/Cartesia live APIs, static lists for Deepgram/Sarvam/others)
- [x] **2.5 Remove "Dograh" model provider**
  - `api/services/configuration/registry.py`: unregister Dograh LLM/TTS/STT/Embeddings configs
  - `api/services/pipecat/service_factory.py`: drop Dograh service branches
  - `api/services/configuration/ai_model_configuration.py`, `check_validity.py`, `managed_model_services.py`
  - `api/services/gen_ai/embedding/dograh_service.py` + factory branch
  - Schema: `OrganizationAIModelConfigurationV2.mode` keeps reading `"dograh"` rows but new writes are BYOK only; Alembic data migration converts existing `dograh` configs to empty BYOK
  - UI: `AIModelConfigurationV2Editor.tsx` — BYOK + Speech-to-Speech only
  - Fix stale defaults while here: Groq → `openai/gpt-oss-120b`, Sarvam → `bulbul:v3` / `priya`
- [x] **2.6 Billing with Razorpay** (replaces MPS credits)
  - DB (Alembic): `billing_wallets(organization_id, balance_paise, currency)`, `billing_ledger(id, organization_id, kind[credit|debit|refund|adjustment], amount_paise, workflow_run_id, razorpay_payment_id, meta, created_at)`, `billing_pricing(per_minute_paise, min_balance_paise)`
  - `api/services/billing/` — wallet ops (atomic `SELECT … FOR UPDATE`), pricing, Razorpay client (orders + signature verify + webhook)
  - Routes: `POST /billing/orders` (create Razorpay order), `POST /billing/razorpay/webhook` (payment.captured → credit), `GET /billing/wallet`, `GET /billing/ledger`
  - `api/services/quota_service.py`: replace MPS authorization with wallet balance ≥ min balance
  - `api/services/workflow_run_billing.py`: on run completion debit `ceil(duration/60) × per_minute` (idempotent per run)
  - `api/routes/organization_usage.py`: usage/ledger/credits from local tables
  - UI: `ui/src/app/billing`, `ui/src/app/usage`, `BuyCreditsControl.tsx` → Razorpay Checkout
  - Env: `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `BILLING_PER_MINUTE_PAISE`, `BILLING_MIN_BALANCE_PAISE`, `BILLING_ENABLED`
- [x] **2.7 Service keys → our own API keys**: `api/routes/service_keys.py` + UI `api-keys` page backed by local hashed keys (existing `api_keys` table if suitable)
- [x] **2.8 Managed Cloudonix SIP**: remove `ensure_cloudonix_domain` flow and "managed" UI (`SipConnectivityCard.tsx`, `SetupChecklistCard.tsx`); BYO Cloudonix stays
- [x] **2.9 Delete** `mps_service_key_client.py`, `mps_billing.py`, `managed_model_services.py`, `errors/mps.py`, `MPS_API_URL`; remove/replace their tests

## Phase 3 — Rebrand to RingSaathi

- [x] Brand constants: `ui/src/lib/brand.ts`, `api/constants.py` (`BRAND_NAME`, `BRAND_DOMAIN`, support email)
- [x] Logos/favicons: replace `ui/public/dograh-*.png`, `brand-imprint-*.svg`, `favicon.ico`, `BrandLogo.tsx`
- [x] User-visible text in `ui/src/**` and API error messages/emails
- [x] Embed widget: `dograh-widget.js` → `ringsaathi-widget.js` (no alias: there are no existing embeds to keep working)
- [x] Cookies/localStorage: `dograh_auth_*` → `ringsaathi_auth_*`
- [x] Env vars: `DOGRAH_*` → `RINGSAATHI_*` (no fallback: there are no existing installs)
- [x] Python/TS identifiers & module names (`DograhLLMService` etc. — mostly deleted in 2.5)
- [x] Docker/compose/helm: images `dograhai/*` → `ringsaathi/*`, `dograh-init`, `deploy/helm/dograh` → `deploy/helm/ringsaathi`, MinIO fork image
- [x] Pipecat submodule → our own fork URL (`dograh-hq/pipecat` → `<you>/pipecat`); rename `pipecat/services/dograh` usage
- [x] SDKs (`sdk/python`, `sdk/typescript`, `examples/`), MCP server tool names
- [x] Docs (`docs/`), README, AGENTS.md/CLAUDE.md, `.github/workflows`
- [x] `LICENSE`: keep Dograh notice + add RingSaathi copyright; `/licenses` page in UI (added 2026-10-06, linked from the sign-in pages)
- [x] Do NOT edit existing `api/alembic/versions/*`

- [x] Re-take docs screenshots (17 retaken from the RingSaathi UI, 11 unused images removed)
- [x] Recreate dev container (paths moved to /workspaces/ringsaathi)
- [x] Mirror MinIO image to ghcr.io/eryon-ai/minio (amd64 + arm64)
- [x] Make the ghcr.io/eryon-ai/minio package public (GitHub UI only: package settings → Change visibility)
- [x] Release workflow publishes ringsaathi-api / ringsaathi-ui to GHCR with GITHUB_TOKEN (no DockerHub/Slack)
- [x] Add repo secret SUBMODULES_TOKEN (read-only Contents on eryon-ai/pipecat), then run "Build and Push Docker Images" (first build passed 2026-10-06)

## Phase 4 — Better than before

- [x] Health check: no cloudflared DNS lookup per request (`api/utils/common.py`) — removes the 3.3s stall without `/etc/hosts` hacks
- [x] Validate chosen model against provider `/models` on save
- [x] Hindi-first defaults (Sarvam TTS, Deepgram `multi`), Hinglish template rule
- [x] Production checklist: HTTPS, TURN, backups, Razorpay live keys

## Phase 5 — Managed models

- [x] "RingSaathi Managed" mode: platform keys (`MANAGED_*`), managed price per minute, new orgs default to it
- [ ] Set real `MANAGED_GROQ_API_KEY` / `MANAGED_DEEPGRAM_API_KEY` / `MANAGED_SARVAM_API_KEY` (and optionally `MANAGED_OPENAI_API_KEY`) on the production server
- [x] Load test: RAM/CPU per concurrent call (`loadtest/`, "Load test" workflow). First run, mocked providers, image 65241233: ~19 MiB RAM per call over an ~860 MiB idle worker; one worker handles ~10 calls cleanly, then saturates one CPU core (20 calls: first reply p95 6.6 s)

## Phase 6 — SaaS essentials and India-first features

- [x] Password reset (emailed link, one-time, signs out other sessions)
- [x] Email verification (calls blocked until an org member is verified; on by default in saas mode)
- [x] Team: invite by email, join via link (signup or sign-in), remove members, switch teams
- [x] Role-based permissions: owner, admin, developer, supervisor, viewer (API-enforced on every route, WebSocket test calls and MCP tools; UI hides what a role can't do)
- [x] Email delivery: Resend, SMTP or log (`EMAIL_PROVIDER`)
- [x] WhatsApp Follow-up node: approved template after phone calls (Meta Cloud API)
- [x] Calendar Booking tool: Cal.com availability + booking during the call
- [x] CRM Sync node: HubSpot, LeadSquared, Zoho CRM (contact/lead + call note)
- [x] Calling compliance: org do-not-call list (manual, CSV, automatic opt-out), TRAI calling hours for campaigns
- [x] CI: UI checks, E2E (Playwright + live WebRTC call against mocked providers), Regenerate workflow
- [x] Security: rate limits, sign-in lockout, security headers, two-factor (TOTP), sign out everywhere, audit log, optional Turnstile CAPTCHA, weekly dependency scan + Dependabot
- [ ] Set `EMAIL_PROVIDER=resend` + `RESEND_API_KEY` (verified sending domain) on the production server
- [ ] Set `DATA_ENCRYPTION_KEY` and (recommended) Turnstile keys on the production server
