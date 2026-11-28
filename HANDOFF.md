# Ringent: handoff

State of the project as of 2026-11-01. Read this first, then `PRODUCTION_CHECKLIST.md` (what must be true before launch) and
`AGENTS.md` (repo layout and conventions). Customer-facing docs are in `docs/`.
System design (HLD, LLD, data model, sequences, deployment, security, reliability and performance, with Mermaid diagrams) is in `architecture/`; start at `architecture/README.md`.

## What Ringent is

A multi-tenant voice-AI platform (FastAPI backend in `api/`, Next.js UI in `ui/`, vendored pipecat fork in `pipecat/`).
Pre-launch. The target customer is the small Indian business that gives us a phone number and gets a working booking agent,
billed from a prepaid wallet; developers and enterprises use the same app with a different start screen.

## Rename: RingSaathi is now Ringent (2026-10-23)

Everything was renamed in one pass: product name, code identifiers (`RINGENT_*` env variables, `@ringent/sdk`, `ringent_sdk`,
`window.RingentWidget`, the `ringent` Helm chart, `ringent-api` / `ringent-ui` image names, the `ringent_auth_token` cookie) and
domains (`ringent.in`; `app.`, `api.`, `docs.` subdomains; `no-reply@ringent.in`). The tagline is now "Your business's calling agent."
`REBRAND_PLAN.md` (the older Dograh to RingSaathi plan) was left as it was. The admin login `ringsaathi@gmail.com` is a real mailbox
and was deliberately **not** changed. Nothing in the `pipecat` submodule mentioned the old name.

Still to do outside the code:

- **Logo.** The real Ringent logo is in use: `ui/public/ringent-logo.png` (for light surfaces), `ringent-logo-inverse.png` (dark surfaces),
  `ringent-mark.png`, `ui/src/app/icon.png` (favicon), `docs/logo/*.png`, `docs/favicon.png` and the `/og` card. The R icon is cut from the sharp
  1254px icon the user supplied; the "RINGENT" letters still come from the first, noisier PNG. Send the wordmark as an SVG or a
  high-resolution file to make it sharper.
- **GitHub.** Rename the repository to `eryon-ai/ringent` (links already point there; GitHub redirects the old name afterwards). The
  `ghcr.io/eryon-ai/ringent-api` and `ringent-ui` images appear on the next `main` build.
- **Domains and mail.** Create `ringent.in`, `app.`, `api.`, `docs.` and the `no-reply@` / support mailboxes. Update the OAuth redirect
  URIs, the Razorpay webhook URL and (if Exotel is used) the Exotel Voicebot URL to the new API address. `deploy/local` now says `app.ringent.in` where it
  used `app.ringsaathi.cloud`: point the Cloudflare tunnel at the new name when you redeploy.
- **Local machine.** The Docker project is now named `ringent` (`name: ringent` in `docker-compose-local.yaml`): containers `ringent-*`, volumes `ringent_*`.
  The data was copied from the old `ringsaathi_*` volumes on 2026-10-25; those are still there as a backup and can be removed once the new ones are confirmed.
  Everyone is signed out once because the cookie name changed. An old cache folder `ringsaathi_pcm_cache/` can be deleted.

## Run it locally

```bash
./start.sh               # Docker if needed, Postgres/Redis/MinIO, migrations, backend (if not up), UI build served on http://localhost:3100
./start.sh --no-build    # same, reusing the UI build already there (use this when memory is tight)
./stop.sh                # stops UI, backend and the containers (data is kept); ./stop.sh --keep-infra leaves the containers up
```

The pieces by hand: `docker compose -f docker-compose-local.yaml up -d`, `./scripts/start_services_dev.sh` (API :8000, ARQ worker, orchestrator, ARI),
`cd ui && npm run dev` (UI :3000), `./scripts/stop_services.sh`. The machine this was built on has 8 GB of RAM: a `next build` needs up to 4 GB
(`--max-old-space-size=4096`, as the Dockerfile) and Docker Desktop's VM reserves its own; a forgotten `next dev` can take ~6 GB. If everything is slow, check
`sysctl vm.swapusage` and lower Docker Desktop's memory (the three containers use about 170 MB). If `npm run lint` cannot find `eslint-config-next/core-web-vitals`,
run `cd ui && npm ci` (the installed packages were older than `package.json`).

Env files: `api/.env` (dev), `api/.env.test` (tests, local `test_db` only), `ui/.env`. Never run tests or migrations against a
shared database. If the UI shows a blank page after switching git branches, stop it, delete `ui/.next` and start it again.
Browser cookies are shared across `localhost` ports: test a second instance on `127.0.0.1` so it does not log you out.

## Checks that CI runs

Backend: `cd api && pytest tests/ -xvs` (about 4,250 tests, 6 minutes) with the env in `.github/workflows/api-tests.yml`.
Formatting: `./scripts/format.sh` then `git diff --exit-code api ui`. OpenAPI: `python -m scripts.dump_docs_openapi` must not change
`docs/api-reference/openapi.json`. UI: `tsc --noEmit -p .`, `npm run lint`, `npm test`, `npm run build`. After changing API routes run
`npm run generate-client` in `ui/` (needs a running backend; `BACKEND_URL=http://127.0.0.1:<port>`). Security scan: pip-audit on
`api/requirements.txt` resolved with `api/overrides.txt`, and `npm audit`.

## What is built (newest first)

| Area | Where | Notes |
|---|---|---|
| Delete several agents at once | `POST /workflow/bulk-archive` in `api/routes/workflow.py`, ticks in `ui/src/components/workflow/WorkflowTable.tsx` | One password check; an agent with a number is skipped and named. Selection is per folder. Unit tested only |
| Phone call fixes: the agent ends the call itself, details always saved, number asked before noting a request, agent with a number cannot be archived, account type in the sidebar | `api/services/workflow_generator/hub.py`, `smb_template.py`, `template.py`, `blueprint.py`, `WorkflowGraph.final_extraction_node`, `api/routes/workflow.py`, `ui/src/lib/account-type.ts` | Checked in text chat; not yet on a phone call. Results and open risks: `OPTIMIZATION_NOTES.md`, `PRODUCTION_CHECKLIST.md` ("First phone call findings") |
| Deleted agents: enter the password to delete, restore in Settings > Deleted agents, removed for good after 30 days | `api/db/workflow_client.py` (`purge_workflow`), `api/services/workflow/purge.py`, `api/tasks/purge_deleted_workflows.py` (daily 03:15), `workflows.archived_at`, `DELETED_AGENT_RETENTION_DAYS`, `ui/src/components/workflow/WorkflowTable.tsx`, `ui/src/components/DeletedAgentsSection.tsx` | Removes the agent, its runs (dependants cascade; billing ledger keeps a NULL run), definitions and stored recording/transcript files (`adelete_file` on MinIO, S3, local). Skips an agent a campaign uses. Tested on a real database and with fakes for storage, never against real S3/MinIO |
| Wide card layout on every app page | `ui/src/app/*` (container `p-6`, no `max-w-*` on page content), `RunMetrics`, `BusinessStats` tiles | Auth, onboarding and marketing screens keep their narrow forms |
| Local start/stop | `start.sh`, `stop.sh` | See "Run it locally" |
| Transfer callbacks authenticated per provider | Twilio `twilio/routes.py::verified_transfer_callback`; Telnyx `telnyx/routes.py::handle_telnyx_transfer_result` (Ed25519, `client_state`, atomic claims); Cloudonix `cloudonix/routes.py` (transfer-bound token from `ws_auth.mint_transfer_callback_token`) | None of them has been run against the real carrier; the open questions are in `STAGING_VALIDATION.md` |
| Cloudonix inbound `X-CX-APIKey` check enforced; Telnyx events token expires (2 h) | `cloudonix/provider.py::verify_inbound_signature`, `ws_auth.py::mint_events_token` | A real Cloudonix call must confirm the key equals the stored `bearer_token` |
| Proxy trust and log hygiene | `FORWARDED_ALLOW_IPS` required in the Hostinger compose and Helm (`web.forwardedAllowIps`, no `*`); nginx error log at `crit` for credential routes; httpx request logging off; query-secret redaction in `api/logging_config.py` | Operator must supply the proxy CIDR |
| Reliability and speed | `api/services/http_client.py` (one session per loop, deadlines), `api/services/telephony/inbound_idempotency.py` + `inbound_call_claims`, `api/db/pool_instrumentation.py`, `api/services/observability/voice_metrics.py`, Silero session reuse (`pipecat` submodule, on its `main`), `api/utils/background_tasks.py::spawn` | Numbers are in `RELEASE_READINESS.md` (local, mocked providers) |
| Staging tools | `scripts/staging_preflight.py`, `STAGING_VALIDATION.md`, `scripts/bench_local.py`, `scripts/cost_estimate.py`, `loadtest/` (`--pid`) | Nothing has been validated in a real staging environment |
| Media WebSocket token (expiring, run-bound, fail-closed startup) | `api/services/telephony/ws_auth.py`, `api/routes/telephony.py::_handle_telephony_websocket`, installers in `scripts/`, nginx configs in `deploy/` | Existing installs must add `TELEPHONY_WS_TOKEN_SECRET` before upgrading; needs one real Plivo call to confirm Plivo dials the tokenised URL unchanged |
| Baseline settings, health check, routing guarantees | `api/services/onboarding/baseline.py`, `health.py`, `GET /onboarding/health`, `api/errors/telephony_errors.py` (`spoken_message`), `ui/src/components/business/AgentHealth.tsx` | Archived agents no longer answer; callers hear a short polite line; see FEATURES_DEVELOPER 2.7d |
| More languages | `api/services/workflow_generator/smb_languages.py`, `ui/src/lib/agentLanguages.ts`, `_voice_language_override` in `api/routes/onboarding.py` | hi, en, hinglish, mr, ta, te, bn, kn. Regional lines were written without a native reviewer (beta) |
| Setup checklist | `api/services/onboarding/checklist.py`, `GET /onboarding/checklist`, `ui/src/components/business/SetupChecklist.tsx` | Computed from what exists; hides itself when done |
| Edit my agent (`/agent-settings`), FAQ, owner phone transfer | `api/routes/onboarding.py` (`GET/PUT /onboarding/smb-agent`), `api/services/onboarding/smb_agent.py`, `ui/src/app/agent-settings` | Quick setup saves its input as `workflow_configurations.smb_settings`; edit rebuilds the agent from it (keeps calendar, WhatsApp node, name). Checked by DB tests, HTTP flow test and a browser pass on the dev app; not with a real call |
| Flag a call | `PUT /workflow/{id}/runs/{run}/flag`, `ui/src/components/business/FlagCallControl.tsx`, "Calls to look at" in `BusinessStats` | Stored in `workflow_runs.annotations.flag`; no migration |
| Feature lists | `FEATURES_CLIENT.md` (plain words, for customers), `FEATURES_DEVELOPER.md` (technical) | Keep them in step with this table |
| Business wallet, 4-step Quick setup (Plivo: Auth ID, Auth Token, number; links the number to the Plivo application itself, `PlivoProvider.link_number`) | `ui/src/components/billing/WalletCard.tsx`, `ui/src/app/overview`, `ui/src/app/setup` | A business lands on `/overview`. Uses the existing billing API |
| Owner dashboard (calls, bookings, minutes) | `ui/src/components/business/BusinessStats.tsx`, `api/services/reports/business_summary.py`, `GET /organizations/reports/business-summary` | A booking = the agent got both a day and a time (`gathered_context.appointment_day/time`). Checked by tests only, not yet in a browser |
| Sign-up in 3 steps + company profile | `api/schemas/onboarding_profile.py`, `api/services/onboarding/profile.py`, `GET/PUT /api/v1/onboarding/profile`, `ui/src/app/onboarding`, `ui/src/components/onboarding` | Name, company name and business type complete it. Existing orgs are marked complete by the migration; the admin org skips it |
| Login / sign-up design, Google and GitHub | `ui/src/components/auth/*`, `api/routes/oauth.py`, `api/services/auth/oauth.py`, `ui/src/app/auth/oauth-complete` | Needs real OAuth apps (see below) |
| Account types | `api/services/account_type.py`, `organizations.account_type(_locked)`, `ui/src/lib/account-type.ts` | business / developer / enterprise. Changes start screen and menu only |
| Trial credit | `api/services/platform_settings.py`, `platform_settings` table, `ui/src/components/TrialCreditCard.tsx` | Admin sets the amount; granted once when a business finishes the profile |
| Admin panel | `/superadmin`, `/superadmin/companies`, `api/routes/superuser.py` | Approval, account type + lock, trial credit, company details |
| Session expiry | `ui/src/lib/apiClient.ts` | Any 401 on a signed-in page logs out and shows sign-in |
| Marketing site | `ui/src/components/marketing/*`, pages under `ui/src/app/{product,solutions,developers,enterprise,pricing}` | Needs `NEXT_PUBLIC_DOCS_URL`, `NEXT_PUBLIC_SUPPORT_EMAIL`, `NEXT_PUBLIC_APP_URL`. Demo conversations are English with a Hindi toggle on the home hero |
| Quick setup backend | `POST /api/v1/onboarding/smb-setup`, `api/services/onboarding/smb_setup.py`, `api/services/workflow_generator/smb_template.py` | Idempotent per number; 9 business types |
| Plan My Agent | `docs/voice-agent/plan-my-agent.mdx` | Description to topics to a menu-style flow |
| Voice latency | `user_speech_timeout` workflow setting, call-limit grace in `call_monitor_processor.py` | See PRODUCTION_CHECKLIST |
| CI repairs | `api/overrides.txt`, `scripts/setup_requirements.sh`, both Dockerfiles, `.github/workflows/security-scan.yml` | pipecat caps Pillow below 13; the override installs Pillow 13 |

Database migrations added in this work, in order: `e3b7c9d1a5f2` (account type), `f4c8d2e6b1a7` (platform settings),
`a6e1f4b8d3c9` (onboarding profile), `b7d3e9f1c2a4` (`inbound_call_claims`), `c8e4f2a6b1d7` (`workflows.archived_at`, backfilled to now for agents already archived).
All are additive and were checked up and down on a throwaway database.

## Branches

The latest work is on `feat/rebrand-ringent` (pushed to `origin`, not merged into `main`, which has moved on; a trial merge showed no conflicts). The `pipecat`
submodule's Silero change (`edcd4780e`) is on the submodule's `main`. `main` is the integration branch; open a pull request rather than pushing to it.
The earlier branches (`feat/auth-redesign` and the ones inside it) are older history. Changes from the last sessions (deleted agents, wide cards, start/stop scripts)
are in the working tree: check `git status` before assuming they are committed.

## Needs a decision or credentials

- **Plans and pricing tiers** are deliberately not built yet: the owner will define them after calculating the cost per minute (Groq, Deepgram,
  Sarvam, Exotel; the margin check in `PRODUCTION_CHECKLIST.md`). Until then there is only the prepaid wallet with two per-minute rates.
- **Trial credit amount** (set it in `/superadmin`; default 0).
- **Google and GitHub OAuth apps**: create them, set the four `*_OAUTH_*` variables, then do one real sign-in each
  (`docs/configurations/google-github-sign-in.mdx`). Not run against the real providers yet.
- **Price shown to a new business** is the own-keys rate (₹2) until the organization is on Ringent Managed models (₹4). Decide
  whether quick setup should switch the organization onto Managed.
- Stack Auth deployments do not get the sign-up steps through `?type=`; add a "what describes you?" screen if Stack is used.
- Production blockers are listed in `PRODUCTION_CHECKLIST.md` section 1 (paid Groq/Sarvam plans, public HTTPS address, one real phone
  call, Exotel KYC, margin check).

## Known gaps and caveats

- **No real carrier, speech-to-text, language-model or speech-synthesis provider was exercised** in the hardening work. The honest status, per area, is in
  `RELEASE_READINESS.md`; the first real-call plan is `STAGING_VALIDATION.md`; every unfinished item is in `PRODUCTION_CHECKLIST.md`.
- Open items that matter most: a few calls took 3 to 7 s to answer when 10 to 20 ran at once on a laptop (cause unknown); Pipecat's audio queues are unbounded (~31 MB per call
  per 10 minutes if a consumer stalls); the Cloudonix `?token=` query string and the Telnyx `client_state` echo are assumptions until a real call.
- A deleted agent has no hard-delete button by design: it is removed for good by the daily job after `DELETED_AGENT_RETENTION_DAYS`.

- Real phone call, real Razorpay payment, real Plivo account, real Google/GitHub login and the Docker image build were not run.
- Quick-setup re-run problems are fixed (`api/tests/test_smb_setup_rerun.py`): a new Cal.com key and booking settings replace the saved
  ones, and a renamed business finds its Plivo configuration by Auth ID (the "Plivo - <name>" label is kept as is).
- The setup page and the sign-up steps were checked in a browser on a throwaway database; the Settings cards (company profile,
  account type) and the superadmin trial-credit card were checked by tests and the API only.
- Docling's `docling-core` still declares `Pillow<13`; the test suite and an import check pass on Pillow 13, a real PDF was not converted.
