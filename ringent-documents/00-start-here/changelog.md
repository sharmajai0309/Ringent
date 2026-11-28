# Changelog

## Unreleased

- **Security, needs action on upgrade.** Secrets inside call flows and agent settings are now encrypted too. A dedicated `DATA_ENCRYPTION_KEY` is the only key new data is written with; old keys stay readable (`DATA_ENCRYPTION_KEYS_PREVIOUS`, and the old `OSS_JWT_SECRET` fallback) and `scripts/encrypt_credentials.py` moves everything, two-factor secrets included. One outbound URL policy now applies in every mode: a PBX, a local model or a self-hosted tool on a private address needs an exact entry in `OUTBOUND_URL_ALLOWED_HOSTS`. New migration `d1a7c3e9f5b2`.
- Bookings, HTTP tool writes, MCP tools not marked read-only, and post-call CRM, WhatsApp and email are recorded before sending, so a retry or a redelivered job does not repeat them. If no answer comes, the agent says the team will confirm and it is not sent again. This is at-most-once, not exactly-once.
- MCP clients now read masked secrets, and their saves keep the real ones. Before, the generated code carried them in clear.
- Deleted knowledge documents have a screen with restore. Audit entries now say whether a write succeeded, was rejected or failed.

- **Security, needs action on upgrade.** Stored credentials are now encrypted: set `DATA_ENCRYPTION_KEY` (a hosted API refuses to start without it), back it up, then run `python -m scripts.encrypt_credentials`. Customer tool, webhook and MCP URLs can no longer reach private addresses in any mode unless listed in `OUTBOUND_URL_ALLOWED_HOSTS`. Tools receive only declared arguments; a model can no longer replace configured values. On Stack Auth the stored role now decides instead of every member being owner, so set owners first. Viewers no longer read document content.
- Deleted knowledge documents can be restored for 30 days (`DELETED_DOCUMENT_RETENTION_DAYS`), then their file and passages are removed. A failed document has a Retry button, and a document whose job was lost is marked failed instead of staying stuck.

- Several agents can be deleted at once: tick them on the Agents page (or tick all in a folder) and choose **Delete selected**. One password check covers all of them (`POST /workflow/bulk-archive`). An agent that cannot go is named with the reason and the others still go; Undo restores all of them.
- An agent that answers a phone number can no longer be deleted (409 with the number): deleting it used to turn away every call to that number with no warning. Move the number to another agent first.
- Generated agents now end the call themselves: "Caller is done" goes straight from the opening, the menu and every topic to End Call, and the Wrap up step is gone. Quick setup agents get the same path from every talking step. Existing agents keep their old flow until rebuilt. Checked in text chat only, not yet on a phone call.
- Call details are saved however the call ends: the variables of the whole agent are extracted at End Call and on a hangup from any step, also in text chat. New captured details: `contact_number`, `requests_noted`. Before noting a request the agent asks for a phone number and reads it back.
- The sidebar shows the account type (Business, Developer or Enterprise account).
- Deleting an agent now works like deleting a repository: you enter your account password to confirm (an account that signs in with Google or GitHub has none and is not asked), the agent moves to **Settings > Deleted agents**, where it can be restored for 30 days (`DELETED_AGENT_RETENTION_DAYS`), and a daily job then removes it for good together with its call history and stored recordings. An agent that a campaign still uses is not removed. Needs a new migration (`c8e4f2a6b1d7`, adds `workflows.archived_at`): agents already archived start their 30 days on the day it runs. The "Archived" section on the Agents page is gone (restore from Settings).
- Added `start.sh` and `stop.sh` at the repo root: `./start.sh` starts Docker if needed, the Postgres/Redis/MinIO containers, runs migrations, starts the backend if it is not already up, rebuilds the UI and serves it on port 3100; `./stop.sh` stops it all (data kept). The local Docker project is now named `ringent` (`name:` in `docker-compose-local.yaml`); existing data was copied from the old `ringsaathi_*` volumes, which are left in place until you remove them.
- Starting a test call now tells the user the truth when the phone provider times out: if the request may have reached the provider the message says the call may have started and to check the call list first (HTTP 504, shown as a provider error); if it never left, it says no call was placed. A lost connection in the browser is reported as "could not confirm whether the call started" instead of a plain failure. Neither case retries automatically.
- The UI's generated API client is regenerated (documentation comments of three provider callback routes only) and a new test checks that every operation the client can call exists in the published OpenAPI document.
- Logs no longer carry signed storage URLs: a failed campaign CSV download reports only the kind of failure (also in the error shown to the user) and now has explicit timeouts; httpx no longer logs every request URL at INFO; log redaction also hides signature, credential, security-token, secret, password, access-token and similar query parameters.
- Cloudonix inbound calls are now refused when `X-CX-APIKey` is missing or does not match the stored key (it was logged and accepted); the key is no longer logged. Check the first Cloudonix call after upgrading.
- Production deployments must now name the proxy that may set `X-Forwarded-*`: the Hostinger compose file requires `FORWARDED_ALLOW_IPS`, and the Helm chart requires `web.forwardedAllowIps` and refuses `*`. The default Docker Compose file trusts only loopback and private network ranges.
- Background work started without waiting for it (analytics events, cache warm-ups, ARI bridge steps) is now kept alive and its failures logged, and is cancelled at shutdown before the shared HTTP session closes.
- Added `scripts/bench_local.py` (offline micro-benchmarks), `scripts/cost_estimate.py` (cost from your own prices), `RELEASE_READINESS.md`, and a `--pid` option for `loadtest/run.py` so the load test can sample a locally started API.
- Added `scripts/staging_preflight.py`, a read-only readiness check to run against a staging environment before any real call (deployment mode, media-token settings, metrics secret, effective timeout and pool settings, database connection budget against the real `max_connections`, migration head, Redis, and a few refused probes of the public URL), and `STAGING_VALIDATION.md`, the step-by-step plan for the first real calls per provider.
- The Cloudonix call-transfer callback (`/api/v1/telephony/cloudonix/transfer-result/{transfer_id}`) now requires a short-lived token that is added to the callback URL when the transfer is dialed. Before, anyone who knew a transfer id could report it answered or failed and make the agent move or end the caller's call. Repeated or late callbacks no longer change an outcome already decided, and the call's session token is no longer logged. Transfers that are ringing during the upgrade lose their callbacks, so upgrade when none is in progress.
- The Telnyx call-transfer webhook (`/api/v1/telephony/telnyx/transfer-result/{transfer_id}`) now requires Telnyx's Ed25519 signature for the organization that owns the transfer, and the event must be about that transfer's destination call. Before, anyone who knew a transfer id could make the server create a conference and hang up the caller using the organization's Telnyx key. The conference and hangup commands are sent at most once per transfer, and the payload and full phone numbers are no longer logged. Transfers that are ringing during the upgrade lose their status events, so upgrade when none is in progress.
- The Twilio call-transfer status callback (`/api/v1/telephony/transfer-result/{transfer_id}`) now requires the organization's Twilio signature and the transfer's destination call. Before, anyone who knew a transfer id could report it answered and make the agent end the caller's live call. Repeated or late callbacks no longer change an outcome that was already decided.
- Signed-URL tokens no longer reach nginx's error log from the shipped configs: for the media and ARI sockets, Telnyx events, Twilio transfer audio, invite links, the public embed and agent-stream routes, nginx logs errors at `crit` only (tested with six upstream failure modes), and the access log records upstream status and timings instead. The Telnyx events URL token now expires after 2 hours; Telnyx call-event URLs minted before the upgrade are refused, so upgrade when no Telnyx calls are in progress.
- Deployment files now carry the new settings: Docker Compose and the Helm chart pass the provider HTTP deadlines, database pool, inbound-webhook and media-token lifetime settings (unset keeps the application default), the Helm chart can switch metrics on for the web pods and size the database pool per component, and both Nginx configs also mask `token=` query values in their access logs. The Helm chart documents how to scrape metrics pod by pod and how many database connections each example can open.
- Inbound call setup reads the database less: the agent is no longer read twice by the same webhook (a first delivery went from 17 to 13 statements, a redelivery from 12 to 10), a redelivery looks up only the call's state, and the call-claim is one statement. The database pool is now configurable (`DB_POOL_*`, defaults unchanged, invalid values stop the process), has wait/hold/statement metrics, and can open some connections at start (`DB_POOL_WARM_CONNECTIONS`, off by default). `docs/deployment/scaling` shows how to check the connection budget before adding workers.
- A carrier that sends the same inbound-call webhook twice (after a timeout, or twice at once) no longer starts
  two calls: the second delivery gets the same call back and takes no extra concurrency slot or quota. Needs
  one new database table (`inbound_call_claims`, migration `b7d3e9f1c2a4`).
- Requests to telephony providers and sign-in services now have deadlines (connect 3 s, lookups 10 s,
  actions such as placing a call 20 s; `PROVIDER_HTTP_*` settings, invalid values stop the API at start)
  instead of aiohttp's 300 s default, and share one connection pool per process instead of opening a
  new connection for every request. A timeout after a request was sent is reported as "outcome unknown,
  not retryable", so a call is never placed twice because of it. Nothing is retried automatically.
- Metrics (off by default, `ENABLE_PROMETHEUS_METRICS`): call setup by stage, interruption latency, tool time,
  call lifecycle, refusals, call endings by reason, provider errors by category, event-loop lag and the
  database pool; a new "Metrics and latency" page says exactly where each timer starts and stops.
  `/api/v1/metrics` is now answered with 404 by the shipped nginx configs. Phone numbers in log lines keep
  only their last two digits, and `LOG_LEVEL` now defaults to `INFO` (set `DEBUG` on purpose).
- Account types (business, developer, enterprise): chosen when you set up your
  company, switchable in Settings, settable and lockable per company by a
  platform admin.
- Sign-up in three steps: account, about you and your company, what your business
  does. Business type is required; the rest is optional and editable in Settings.
- New sign-in and sign-up design, with Continue with Google and GitHub.
- Business accounts open on an Overview with the prepaid wallet; Quick setup is
  now four steps. The admin sets a one-time trial credit for new businesses.
- Admin panel shows each company's name, type, phone and monthly calls.
- The app signs out and shows the sign-in page when the backend rejects the session.
- Marketing-site demo conversations are in English, with Hindi as a toggle on the home page.
- Running Quick setup again now saves a new Cal.com key and settings, and renaming
  the business no longer creates a second Exotel configuration.
- Business Overview shows calls answered, bookings and minutes for the last 7 or 30
  days, a bar per day and the latest calls.
- The ready-made agent takes a message when the caller does not want a booking (name and
  message are emailed to the owner). Fix: the owner email and the WhatsApp confirmation were
  keyed on an outcome (`qualified`) that Quick setup never turned on, so they would not
  have been sent; the agent now lists its own outcomes (`appointment_booked`, `message_left`).
- Business Overview has a "Test my agent" button that opens the browser tester (call or chat) beside the page. The owner is emailed once when a call takes the wallet under 10 minutes
  (`BILLING_LOW_BALANCE_MINUTES`) and once when calls start being refused; the wallet card
  shows the same warning.
- Quick setup can take opening hours and holidays: the agent knows the time and weekday of
  each call, answers "are you open?" and does not book a closed time.
- Quick setup now uses Plivo instead of Exotel: Auth ID, Auth Token and the number are enough.
  Ringent creates the Plivo application, checks the number is yours and links it, so no step is
  left in the Plivo console. Exotel is still available under Telephony.
- Owner dashboard counts phone calls only; browser tests and text chats are left out.
- Quick setup can take the owner's phone number: a caller who asks for the owner is put through,
  and the agent takes a message when nobody picks up.
- Edit my agent: change the ready-made agent's name, language, details, opening hours, emails and
  phone number later from `/agent-settings`, without running Quick setup again.
- Business FAQ: questions and answers the ready-made agent gives to callers.
- Flag a call that went wrong (with a note); flagged calls are listed on the owner Overview.
- Ready-made agent speaks Hinglish, Marathi, Tamil, Telugu, Bengali and Kannada as well as Hindi and English; on managed models the voice and
  the transcriber switch to the agent's language. The regional languages are beta until a native speaker has read them.
- Setup checklist on the business Overview (agent, number, wallet, browser test, first real call, then optional extras).
- Callers who cannot be put through (empty wallet, agent switched off, lines busy) now hear one short polite sentence instead of the technical message meant for the account owner.
  A call to a number whose agent was archived is refused instead of being answered by it.
- Every ready-made agent keeps baseline settings (call outcomes, longest call, reply wait); the Edit page lets the owner set the longest call and the reply speed.
- Overview warns in plain words when callers cannot get through (empty wallet, agent or phone account switched off, lost call outcomes).
- Telephony media WebSocket hardening: tokens now expire (default 5 minutes) and are bound to one run; enforcement is on by default; a production or SaaS deployment refuses to start
  without a strong `TELEPHONY_WS_TOKEN_SECRET`; the token is masked in logs; the setup scripts generate the secret. Tokens from before this change are not accepted.
- `docs/api-reference/openapi.json` brought up to date.
- Security scan passes: Pillow 13 is installed through `api/overrides.txt`.

## 0.1.0

First Ringent release, built on the open-source Dograh platform
(BSD-2-Clause, see `LICENSE`).

- Independent of any Dograh-hosted service: agent generation, knowledge-base
  document processing (Docling), recording transcription and voice catalogs
  run in-house.
- Prepaid wallet billing with Razorpay top-ups.
- Hindi-first defaults (Groq LLM, Sarvam voice, Deepgram multilingual STT).
