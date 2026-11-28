# Before production: what must be live

Working list, kept up to date as things change. `[x]` done and checked, `[ ]` not done,
`[?]` not looked at yet. Every line says how we know. Last updated: 2026-10-24.

## 1. Blockers (do not launch without these)

- [ ] **Paid Groq plan.** Free tier is 8000 tokens per minute and 1000 requests per day on
  `openai/gpt-oss-120b`. One call of the booking agent uses about 7,000 tokens, so two
  calls at once make the agent go silent (HTTP 429). *Seen in live tests, 2026-10-09.*
- [ ] **Paid Sarvam (voice) plan.** Currently a free account. Quota and price per minute not checked.
- [ ] **Deepgram credit/plan checked.** Current balance and rate not looked at.
- [ ] **Public HTTPS/WSS address for the API.** `BACKEND_API_ENDPOINT` is `http://localhost:8000`
  locally; Exotel cannot reach it. `get_backend_endpoints()` has a cloudflared fallback that
  has not been tried. Production needs a real domain with TLS.
- [ ] **One real phone call end to end** (Plivo number -> agent -> hang up). Never done; every
  test so far was the browser test or text chat.
- [ ] **`/setup` page viewed in a browser** and a full run with a real Plivo Auth ID, Auth Token and a KYC'd India number (typed by the owner in the form).
  Quick setup moved from Exotel to Plivo on 2026-10-23: only unit tests and the form were exercised, no real Plivo account yet.
- [ ] **Plivo India account + KYC** (GST / Certificate of Incorporation / Udyam) done for the account that will carry live traffic (customer's own, or ours). Check that `BACKEND_API_ENDPOINT` is public HTTPS, and that media runs in India.
- [ ] **Margin check (done on paper, confirm with real invoices).** Managed price is now **Rs 6/minute, GST included** (`BILLING_MANAGED_PRICE_PER_MINUTE_MINOR=600`; it was 4).
  Cost per minute used: Rs 2.30 for the models (measured: Rs 9.55 for 249 s, voice 1.51, listening 0.65, DeepSeek about 0.1) plus Rs 0.45 for the phone line (Plivo India Rs 0.38 a minute in 30-second steps, rounded up; check the pulse size and the Rs 200 a month number rental on Plivo's pages). GST 18% comes out of the price, about 2.5% payment fee (assumed, not checked with Razorpay). At Rs 4 that left 16%; at Rs 6, 43%. These are **contribution margins** (price after GST, the payment fee on the GST-inclusive payment, and the Rs 2.75 variable cost). They are not a fully loaded gross margin: paid TTS, the real Plivo bill, number rental, infrastructure and support are not in them and are not confirmed yet.
  Top-up bonus on the whole payment (`BILLING_TOPUP_BONUS_TIERS`): Rs 1,000 +5%, Rs 2,500 +10%, Rs 5,000 +15%, Rs 10,000 +20%, so a minute costs the customer Rs 6.00 down to Rs 5.00 (32.1% contribution margin at the top). Plans (`api/services/platform/default_plans.py`, seed with `scripts/seed_plans.py`, nothing is seeded automatically): Starter Rs 1,999 (350 minutes), Growth Rs 4,999 (1,000), Business Rs 14,999 (3,000); minutes beyond a plan come from the wallet. `test_billing_pricing.py` fails if any tier or plan drops under a 30% margin on these figures.
  Still to confirm: the real Razorpay fee, Plivo's pulse size, whether GST is due when credit is bought or when it is used (ask the accountant), and the paid Sarvam voice rate (the account is free today, so real voice cost may differ). Own-keys calls stay Rs 2/minute. A 7-day Starter trial plus the signup credit costs about Rs 46 per Rs 100 of credit used.
  Customers on the old Rs 4 rate: the new price applies to every call after the deploy.
- [ ] **Razorpay webhook events and refunds (built, not verified with real Razorpay).** In the Razorpay dashboard the webhook must send `payment.captured`, `order.paid`, `payment.failed` and `refund.processed` to the existing `POST /billing/razorpay/webhook` route (under the API prefix). The event names and payload shapes come from Razorpay's documentation and the unit tests, not from a real delivery: check each with a test-mode payment and refund. A *full* refund takes back the purchase and its bonus (the wallet can go below zero if the credits were spent, and calls are then refused). A *partial* refund changes nothing and only logs a warning: the owner must decide that policy. `service.reconcile()` lists orders and wallets whose ledger disagrees (nothing calls it on a schedule yet).
- [ ] **Included minutes do not roll over (current behaviour, owner decision pending).** Each plan period starts with the plan's full `included_minutes`; unused minutes are lost at renewal, and a plan change starts a new period with a fresh allowance. The monthly hard cap (`call_minutes`) is checked when a call starts, not during a call, so calls already running can pass it.

## 2. Configuration and secrets

- [x] Server refuses to start in production with a default or short `OSS_JWT_SECRET`. *Audit fix, tested.*
- [x] MinIO bucket private; files served by signed URL. *Audit fix, checked against live MinIO.*
- [ ] `DEPLOYMENT_MODE` and `ENVIRONMENT` set for production. Not reviewed.
- [ ] `TELEPHONY_WS_TOKEN_SECRET` set (random, 32+ characters) on the api and, if used, the ari-manager. Required now: the API refuses to start in production without it, and with `TELEPHONY_WS_TOKEN_ENFORCE=false`. Tokens expire after `TELEPHONY_WS_TOKEN_TTL_SECONDS` (300). Needs one real Plivo call to prove Plivo dials the tokenised `wss://` URL back unchanged.
- [ ] `BILLING_ENABLED=true` with Razorpay keys, or a decision to launch without billing.
      Locally `false`. Razorpay lines in `api/.env` are still commented.
- [ ] Email provider (Resend or SMTP) instead of `EMAIL_PROVIDER=log`, so invites and
      verification mails really send.
- [ ] `ENABLE_ARI_MANAGER=false` unless Asterisk is used (saves about 225 MB RAM).
- [ ] Production database backup and restore tried. Not looked at.
- [ ] Monitoring/alerts (errors, 429s, failed calls). Not looked at.
- [ ] Secrets rotated: the Groq, Deepgram, Sarvam and OpenAI keys were pasted into the local
      `api/.env`; use fresh production keys and keep this file out of git (it is ignored).

## 3. Product readiness

- [x] Ready-made booking agent for 9 business types (Hindi/English), tested by text chat for
      salon, real estate, clinic (incl. emergency), restaurant. *2026-10-11.*
- [ ] Remaining industries (gym, coaching, car service, shop, other) text-chatted once each.
      They build and validate; no conversation run yet.
- [ ] Cal.com booking against a real Cal.com account. Tested only against a fake server.
- [ ] WhatsApp confirmation against real Meta. Tested only with Meta mocked; Meta's template
      approval takes time, start it early.
- [ ] Booking result reaches the business owner (notification by email/WhatsApp, or a
      calendar). Today the detail only appears in the call record.
- [ ] Voice sounds acceptable on a real phone line (8 kHz). Only browser audio heard.
- [ ] Managed LLM quality at scale: gpt-oss-120b sometimes drops a step or says a placeholder. DeepSeek
      and GPT-4o followed the flow cleanly in 2 to 3 conversations each (DeepSeek adds an extra recap
      sentence after the goodbye). Pick a default and re-run the conversations on it; small sample.

- [x] Dynamic agent builder ("Plan my agent", `docs/voice-agent/plan-my-agent.mdx`): a description is cut at its headings,
      a model (DeepSeek) groups sections into topics, code builds a menu + one step per topic. Text-chat checked
      2026-10-21 on a phone-store description: topic jumps, off-topic callers, unknown prices; both DeepSeek and gpt-oss-120b.
- [ ] Dynamic builder on more descriptions: only one real description (phone store) was tried. Try a clinic, real estate,
      school admissions, a long description without headings (paragraph chunks), and Hindi text.
- [ ] Dynamic builder is inbound only. Outbound still uses Quick create.
- [ ] Each jump from one topic to another costs two model calls (menu, then topic), so it is a little slower than staying put.
- [ ] Topic text is capped at 6,000 characters. A whole product catalogue belongs in the Knowledge Base, which needs an
      embeddings key (the OpenAI key has no credits yet).
- [ ] Planning calls the platform's DeepSeek key (paid, a few thousand tokens per plan; limited to 30 plans per hour per company).
- [ ] DeepSeek sometimes calls a function that does not exist (saw `budget_received`); the call carried on, but watch for it.

- [x] Public marketing site at `/`, `/product`, `/solutions/businesses`, `/developers`, `/enterprise`, `/pricing`
      (plus `/robots.txt`, `/sitemap.xml`, `/og`). Rendered on the server without the app's providers; checked in a
      browser at desktop and 390 px width (no horizontal scroll), production build passes. *2026-10-22.*
- [ ] Set `NEXT_PUBLIC_DOCS_URL`. Until then every docs link (and the "Docs" nav item) is hidden on purpose: the GitHub
      repository is private, so falling back to it would give visitors a 404.
- [ ] Set `NEXT_PUBLIC_SUPPORT_EMAIL`. It turns on "Talk to the team" on `/enterprise` and "Contact" in the footer. There is
      no contact form, so nothing appears without it.
- [ ] Set `NEXT_PUBLIC_APP_URL` to the public origin (canonical and Open Graph URLs). It defaults to
      `https://app.ringent.in`, which did not resolve from the dev machine on 2026-10-22.
- [ ] Check `ringent.in`, `/privacy-policy` and `/terms-of-service` are live. The marketing footer links to the same URLs the
      app footer already uses; they could not be reached from the dev machine.
- [ ] The SDKs are not on PyPI or npm (both 404 on 2026-10-22) and the repository is private, so the developer page shows SDK code
      with no install command. Publish the packages, or adjust the page.
- [ ] Founder review of the marketing copy and positioning. Pricing shows no rate on purpose (rates are set per deployment and
      shown on the in-app Billing page).
- [ ] Signed-out visitors now see the marketing page at `/` instead of the sign-in page. A self-hosted install that wants the old
      behaviour has no switch yet.
- [x] Marketing polish pass *2026-10-22*: pointer cursor, 44 px touch targets (touch devices for footer and copy buttons), 12 px minimum
      text, fixed logo size, visible amber focus ring, contrast computed for every token pair (lowest 4.67:1), no horizontal scroll
      at 375, 768, 1024 and 1440 px on all six pages, keyboard tab order and menu Esc.
- [ ] Not done: screen-reader test, Lighthouse score, a real phone or tablet. Checked in a desktop browser and an iframe at set widths only.

- [x] Account types (business / developer / enterprise): chosen at sign-up, switchable in Settings, set and
      lockable per company by a superuser (`/superadmin/companies`). Backend suite and a real sign-up on a
      throwaway database checked 2026-10-22; business menu, `/setup` landing and the Settings card not seen in a browser.
- [x] Trial credit for new business accounts: the amount is set by a superuser on `/superadmin` (default 0 = none),
      granted once at business sign-up only. Checked on a throwaway database 2026-10-23. Decide the amount before launch.
- [ ] Sign-up from the marketing pages with Stack auth does not carry `?type=` (local auth only today). If Stack
      is used in production, add a "what describes you?" screen after sign-in.

- [ ] Continue with Google / GitHub: code, tests and the redirect to the provider checked locally with fake
      credentials (2026-10-23). Needs real OAuth apps (client id and secret for each, redirect URIs from
      `docs/developer/environment-variables.mdx`) and one real sign-in each. Accounts that sign in this way have no
      password until they use "Forgot password"; an unverified password account with the same email loses its password.

- [x] Sign-up profile steps (name, company, business type, optional details), business wallet on `/overview` and the 4-step
      Quick setup: checked in a browser on a throwaway database 2026-10-23, backend suite 4252 passed. Settings cards and the
      superadmin trial-credit card checked by tests/API only.
- [ ] A new business is shown the own-keys price (₹2/min) until it is on Ringent Managed models (₹4/min). Decide whether Quick setup
      should switch the organization to Managed, so the wallet shows the price it will really pay.
- [ ] `HANDOFF.md` is the starting point for whoever continues; keep it current.

- [x] Renamed to Ringent in code, docs, UI and config (2026-10-23); tests and builds checked. Admin login `ringsaathi@gmail.com` kept.
- [ ] Brand follow-ups outside the code: a sharper (SVG or high-resolution) wordmark file if available, GitHub repo rename to `eryon-ai/ringent`, `ringent.in` DNS and the `app.`/`api.`/`docs.`
      subdomains, `no-reply@` and support mailboxes, OAuth / Razorpay / Exotel URLs pointed at the new API address. See `HANDOFF.md`.

### Call security and audit follow-ups (added 2026-10-24)
- [x] Media WebSocket: token is expiring (5 min), tied to workflow, org and run, checked before any DB lookup, enforced by default; production
  refuses to start without a strong `TELEPHONY_WS_TOKEN_SECRET`; token masked in app and nginx logs. Backend suite 5,282 passed; 17 of 18 deliberate breakages caught
  (the survivor is harmless). Committed locally (`70566cc5`), **not pushed**.
- [ ] **Proof with real Plivo.** Nothing here was run against Plivo. After the first real inbound call: the call connects; logs show `/ws/.../[REDACTED]`;
  opening the same URL again gets 4409; a URL older than 6 minutes gets 4401; a URL without token gets 4401. If Plivo does not dial the tokenised URL, stop and ask Plivo support.
- [ ] **Upgrading an existing install:** add `TELEPHONY_WS_TOKEN_SECRET` (`openssl rand -hex 32`) to the api and ari-manager, and `secrets.telephonyWsTokenSecret` in Helm.
  Do it at a quiet time: calls ringing during the upgrade carry an old token and drop. Never set `TELEPHONY_WS_TOKEN_ENFORCE=false` in production (the server refuses).
- [ ] **Outbound calls that ring longer than 5 minutes** would have an expired token. Raise `TELEPHONY_WS_TOKEN_TTL_SECONDS` (max 3600) if that happens.
- [ ] **`/agent-stream/{provider}/{workflow_uuid}`** is a second socket that starts a run on the workflow UUID alone. Not touched. Decide: sign it too, or turn it off if unused.
- [ ] **The socket is accepted before the token is checked** (then closed 4401). A short window for an unauthenticated peer; to close it, reject during the handshake. Tests currently rely on accept-then-close.
- [ ] **Token is still in the URL.** Masked in our logs and nginx; a third-party proxy or CDN in front would log it. Do not put one in front of the media path without masking.
- [ ] nginx `nginx.remote.conf.template` was not syntax-tested as a whole (placeholders); `deploy/local/gateway.conf` was. Run `nginx -t` on the rendered file on the server.
- [x] **Phone numbers in logs** are masked to their last two digits for every log line (Phase 3, tested on sample lines and the log patcher). [ ] Still to check on a real server: a real log file after a real call has no full number (other formats, e.g. numbers inside JSON blobs without a key, may slip through).
- [x] **Inbound webhook idempotency** (Phase 5, 2026-10-24). A durable claim (`inbound_call_claims`, unique per organization + carrier + call id) is written after the signature check and before the slot, run or quota, and is tied to the run in the same transaction that creates it. `/inbound/run` and the legacy `/inbound/{workflow_id}` both use it. Tested on real PostgreSQL with 20 racing connections and through the dispatcher with 24 concurrent deliveries; 19 deliberate breakages caught. **No real carrier has redelivered a webhook to it yet.**
- [ ] **Run the migration.** `alembic upgrade head` creates `inbound_call_claims` (revision `b7d3e9f1c2a4`): a new empty table, no backfill, safe to apply before or with the deploy; old code ignores it. Downgrade drops it (and with it the protection).
- [ ] **Prove it with each real carrier.** Replay one real signed answer webhook twice (or let the carrier retry) and check: one run, one slot, the second gets usable instructions. Not known for any carrier: what it does with the `503 Retry-After` a too-early repeat gets (Twilio and Plivo have fallback URLs; the rest are untested), and whether it accepts rebuilt instructions on a retry.
- [ ] **A dead request holds its slot for up to 20 minutes.** If a worker dies after taking a Redis slot but before binding it, the claim is recovered after `INBOUND_CLAIM_LEASE_SECONDS` (30 s) and the call proceeds, but the orphaned slot only disappears with the stale-slot timeout (20 minutes). Watch for orgs that look full after a crash.
- [ ] **No clean-up of old claims.** Rows are small, but nothing deletes them. Add a sweep (for example claims older than 30 days) before volume grows.
- [ ] **Not covered by this guard:** Asterisk ARI calls (events on the ARI manager's connection; a replayed StasisStart was not checked), status and hangup callbacks, outbound and campaign calls, `/agent-stream`. Billing is charged once per run (the sweep says so), but that was not re-tested here.
- [ ] **A webhook with no usable call id is not deduplicated.** It proceeds as before and is counted as `no_identity`. Check on real traffic that Exotel and Cloudonix actually send one.
- [x] `INBOUND_*` are now passed by both compose files and Helm (Phase 7).
- [ ] **Telnyx answer failure leaks a run (existing).** `start_inbound_stream` returns an error response when answering fails, but the route still treats the call as started, so the run stays `initialized` and holds its slot until the stale timeout. Not changed here.
- [ ] **Rate limit on `/inbound/run`** (it is public, signature-checked but unthrottled).
- [x] **Provider REST deadlines and one shared session per process** (Phase 4, 2026-10-24). 76 telephony and auth call sites no longer use aiohttp's 300 s default or open a connection per request; connect 3 s, lookups 10 s, actions 20 s (`PROVIDER_HTTP_*`, invalid values stop the API at start). Tested against a real loopback server, 15 deliberate breakages caught. **Nothing measured against a real provider.**
- [ ] **Tune the deadlines with real data.** 3 / 10 / 20 s and the pool limits (100 total, 50 per host) are starting points. After real calls read `ringent_provider_http_duration` p95/p99 per provider and `ringent_provider_http_requests_total` by `outcome`. A provider whose create-call is slower than 20 s now fails where it used to wait.
- [x] `PROVIDER_HTTP_*` are now passed by both compose files and Helm (Phase 7); an unset value means the application default.
- [ ] **A timeout after a call-create request is "outcome unknown".** It is recorded as not retryable (`<provider>-timeout-unknown-outcome`) and nothing retries it, but nothing reconciles it either: check the provider's call list by hand. Check how the campaign dispatcher treats this exception on a real campaign.
- [ ] **Idle keep-alive connections.** aiohttp reuses connections for 15 s; a provider that closes earlier can produce one `client_error` on the next request. Watch for it on real traffic before adding any retry for GETs.
- [ ] **Not changed, and why:** VICIdial calls (own explicit deadline, still a session per request); the two streaming TTS sessions (MiniMax, Speechify: only a 3 s connect limit added, total stays 300 s, no read-idle limit); Deepgram, Groq, Sarvam and other SDK-managed HTTP; `httpx` clients (all but `tasks/webhook_delivery.py` and `campaign/sources/csv.py` set a timeout; those two use httpx's 5 s default).
- [x] **Database pool and inbound-setup reads** (Phase 6, 2026-10-25). The webhook no longer reads the same agent twice (a first delivery 17 to 13 SQL statements, a redelivery 12 to 10, counted on the same harness before and after), the claim is one statement, a redelivery reads only the run's state, the pipeline start reuses the workflow its socket handler just read. The pool is configurable (`DB_POOL_*`, defaults unchanged, invalid values stop the process) with wait, hold, statement and timeout metrics. Tests include real-connection pool exhaustion and cancellation; 14 deliberate breakages caught. **Nothing measured on real traffic.**
- [x] **Deployment configuration made consistent with Phases 1 to 6** (Phase 7, 2026-10-25). Both compose files and the Helm chart now pass `PROVIDER_HTTP_*`, `DB_POOL_*`, `INBOUND_*` and `TELEPHONY_WS_TOKEN_TTL_SECONDS` (unset means the application default; the default Helm render is unchanged), `ARQ_WORKERS` reaches the container that reads it, Helm can enable metrics on the web pods only (it refuses without a secret) and override the pool per component, both Nginx configs mask `token=` query values and log on every server block. 57 configuration tests, 16 deliberate breakages caught. **This is configuration validation; nothing was deployed and no staging environment was used.**
- [ ] **Database connections can exceed a default PostgreSQL.** At 15 per pod the Helm examples reach 75 to 105 at their steady replica counts and 150 to 240 at their autoscaling maximum (worked out in the chart README); the compose default is 4 processes x 15 = 60. PostgreSQL's default allows 97 usable. The real `max_connections` of the production database is **unknown**: confirm it before turning autoscaling on or raising worker counts.
- [ ] **One pool setting for every process in Docker Compose** (all processes share the container's environment). Only Helm can size the ARI manager and orchestrator differently.
- [ ] **No ServiceMonitor/PodMonitor.** Whether those CRDs can send the `X-Ringent-Devops-Secret` header was not confirmed (a search was inconclusive). Helm documents a pod-level Prometheus `kubernetes_sd_configs` scrape instead. The chart's ingress still forwards `/api/v1/metrics` (secret required); block it at the controller if you want it unreachable.
- [x] **nginx error log carried the raw request line** (found Phase 7, mitigated Phase 8A, 2026-10-25). Reproduced in a throwaway nginx with a made-up token and six upstream failures (refused, refused WebSocket upgrade, closed without answer, read timeout, no live upstreams, `limit_conn`): every one wrote the token into `[error]` lines. The credential-bearing routes (media/ARI sockets, Telnyx events, Twilio transfer audio, invite links, public embed/download/agent, public signaling, agent-stream) now log errors at `crit` only; status codes, proxying and the invite rate limit are unchanged, and the redacted access log gained `rt= upstream= upstream_status= upstream_time=` so failures stay diagnosable. Tests in `api/tests/test_nginx_token_logging.py` (also a route-enumeration test that fails when a route with a `token` path parameter is not covered).
- [ ] **Residual token exposure after Phase 8A.** (a) The `crit` threshold also hides the *useful* upstream `[error]` text for those routes; use the access-log fields. (b) Only the failure modes above were tried; an nginx error raised before a location is chosen (malformed request line, TLS handshake) was not. (c) Bearer tokens in URL paths (public embed, agent-stream, invites) remain visible in carrier/CDN/proxy logs and browser history by design. (d) A protocol change that moves credentials out of URLs (first-message auth) was considered and not done: the media socket must authenticate before it is accepted.
- [x] **Telnyx events token expires** (Phase 8A). It was an HMAC of the run id with no expiry; it is now `<expiry>.<hmac>` with a 2 h lifetime, domain-separated from the media token. Not single-use on purpose (Telnyx may repeat events; processing is idempotent); the Ed25519 signature and its 300 s window carry replay protection.
- [ ] **Telnyx retry behaviour is not verified.** The 2 h lifetime is a margin over a 20 min call plus ringing, not a carrier guarantee; Telnyx's published retry documentation is inconsistent and nothing here talked to Telnyx. On staging, place a Telnyx call, let one event fail, and confirm the redelivery is accepted; then shorten or lengthen `EVENTS_TOKEN_TTL_SECONDS` in `ws_auth.py` if the observed behaviour needs it.
- [ ] **Upgrade drops in-flight Telnyx events.** Old-format events URLs (no expiry) are refused after this change, so Telnyx calls ringing or in progress during the upgrade lose their status events. Upgrade while no Telnyx calls are active.
- [x] **`POST /api/v1/telephony/transfer-result/{transfer_id}` is now authenticated** (Phase 8A.1, 2026-10-25). It is Twilio's `StatusCallback` for the destination leg of a plain transfer; it had no check, and a forged `in-progress` made the agent end a live caller's call. It now requires the owning organization's `X-Twilio-Signature` (organization taken from the stored transfer, not the request), the destination leg's `CallSid`, and a transfer that is not using introduction callbacks; the first outcome wins (`only_if_pending`), so repeats and late failures publish nothing. Tests: `api/tests/telephony/test_transfer_result_auth.py`. **Not run against real Twilio.**
- [ ] **Twilio transfer callback: verify on staging.** The signature is computed over `str(request.url)`, as the other Twilio routes do; `FORWARDED_ALLOW_IPS="*"` is set in both compose files and Helm so the scheme/host match the public URL. Place one real Twilio transfer (answered, and one unanswered) and confirm there is no 401 in the log. Twilio's retry behaviour on this callback was not checked. A callback that arrives after the transfer context is gone (removed when the bridge completes, TTL 5 min) now gets 404 instead of 200, which is harmless.
- [x] **`POST /api/v1/telephony/telnyx/transfer-result/{transfer_id}` is now authenticated** (Phase 8A.2, 2026-10-25). It is the Ed25519-signed webhook of the transfer's destination leg (the dial sets it as `webhook_url`); it had no check, made Telnyx calls with the organization's API key (create a conference, hang up the caller) and logged the whole payload. Now, before any lookup of state or any command: the transfer must exist and be a Telnyx one (organization from the stored transfer), the raw body must verify against that organization's `webhook_public_key` (same verifier and 300 s window as the events route), and for acting events the signed payload must carry this transfer's `client_state` (new, sent with the dial) or the recorded leg id, because the signature does not cover the URL. Every rejection is the same 404. Each Telnyx command is claimed once in Redis (`SET NX`, kept after a failure) so repeats, concurrent duplicates and redeliveries after a timeout never send it twice; the first outcome wins; an answer after the transfer ended builds no conference. The raw-payload log and the full numbers in the dial logs are gone. Tests: `api/tests/telephony/telnyx/test_transfer_result_auth.py` (72, including real-Redis concurrency). **Not run against real Telnyx.**
- [ ] **Telnyx transfer webhook: verify on staging.** (a) Telnyx must echo the dial's `client_state` in the destination leg's webhooks; the leg id recorded with the transfer is the fallback, but the code comment says the live `call_control_id` can differ from the dial response after answer, so without the echo an answer would be refused (the transfer then times out). Place a real Telnyx transfer and check the events are accepted. (b) Transfers dialed before this upgrade have no `client_state`; upgrade while none is in progress. (c) The `webhook_public_key` must be configured on every Telnyx configuration that transfers (missing key = every event refused). (d) A refused event is a 404; whether Telnyx retries it was not checked.
- [ ] **Telnyx transfer commands are at-most-once, not exactly-once.** A timeout on the create-conference request is reported as `conference_create_failed` and is not retried; the conference may exist, and the destination leg is not hung up (pre-existing, nothing in the route does it). A hangup command whose outcome is unknown is not repeated either. If the process dies after claiming a step and before sending, the transfer times out through the existing path. Check Telnyx for orphan conferences after a failed transfer on staging.
- [x] **`POST /api/v1/telephony/cloudonix/transfer-result/{transfer_id}` now requires a transfer-bound token** (Phase 8A.3, 2026-10-25). It is Cloudonix's session callback for the destination leg; it had no check, so a forged `participant-join` made the agent move the caller into the conference and end its leg, and a forged failure cancelled the transfer. Cloudonix cannot sign it, so the URL given to Cloudonix (both the call's `callback` and the CXML `statusCallback`) now carries `?token=<expiry>.<hmac>` over provider + transfer id, 10 minutes, from `TELEPHONY_WS_TOKEN_SECRET`, checked before any lookup (404, same for every reason). After that the transfer must exist and belong to a Cloudonix configuration; the published event is built from the stored transfer (the body's `Session` is ignored); the first outcome wins. The `Session` token is no longer logged. nginx logs errors for this route at `crit` like the other credential routes. Tests: `api/tests/telephony/cloudonix/test_transfer_result_auth.py` (90, including real-Redis concurrency). **Not run against real Cloudonix.**
- [ ] **Cloudonix transfer callback: verify on staging.** (a) Cloudonix must keep the `?token=` query string when it calls the `callback` and the conference `statusCallback`; this was not confirmed (Telnyx does, Twilio does not for media URLs). Cloudonix's published docs (read 2026-10-25, via a page summarizer, not the raw pages) say nothing on it for either callback. They do say that `X-CX-APIKey` is sent with the *voice application request* and is the key the application uses to call the REST API, so it is not a callback credential and was not used as one; they document no auth header or signature for the conference `statusCallback`. If the query string is stripped, every callback is refused (fails closed) and transfers time out: place one real Cloudonix transfer, and if it is stripped move the token into the path (and add that path to the nginx masks). The documented conference-callback body names `CallSid` and `ConferenceSid`, while the route reads `StatusCallbackEvent` and `status` (and used to read `Session`): the field names the route depends on were not confirmed against a real callback. (b) Transfers ringing during the upgrade have no token and lose their callbacks; upgrade when none is in progress. (c) In a deployment without `TELEPHONY_WS_TOKEN_SECRET` (local OSS only) the route accepts unsigned callbacks, as before. (d) A token holder is trusted for that transfer only; the callback's contents (`participant-join`, `busy`...) are the carrier's claim and were not cross-checked against the Cloudonix API.
- [x] **Signed URLs no longer reach logs from two places** (Roadmap sweep, 2026-10-25). A campaign CSV download put the presigned storage URL in a log line and in the error returned to the user; httpx logged every request's full URL at INFO and the redaction only knew `token=`/`api_key=`. Now: the CSV error names only the failure kind, httpx/httpcore log at WARNING, and the redaction also covers signature, credential, security-token, sig, secret, password, access_token and apikey parameters (`test_csv_source_download.py`, `test_logging_config.py`). Any secret carried in a query parameter of another name is still written by code that logs a whole URL.
- [x] **Fire-and-forget tasks are held and their failures logged** (`api/utils/background_tasks.py`, 12 call sites; cancelled before the shared HTTP session closes at shutdown).
- [x] **Local multi-call load test run** (36 WebRTC calls, mocked providers, laptop; `loadtest/last-local-run.md`): all completed, nothing left active or in Redis. **Open:** at 10 and 20 concurrent calls a few calls got their first reply after 2.8-7 s (median 1.1 s); the cause was not found. Repeat on a server-sized machine with the callers elsewhere, then with real providers on a small stage.
- [ ] **Pipecat input queues are unbounded** (`transports/base_input.py`, `_audio_in_queue`). Measured: 1,036 bytes per queued 20 ms frame, ~31 MB per call for a 10-minute consumer stall. Left as is: bounding it would drop audio or push backpressure into the carrier socket. Decide with a load test that stalls STT.
- [ ] **`ui/node_modules` here is stale** (`eslint-config-next` 15.3.3 installed, ^16.4.2 required): run `cd ui && npm ci`. A clean install passes lint, `tsc --noEmit`, the 265 vitest tests and `next build`. The build runs out of memory with Node's default heap on an 8 GB machine; the Dockerfile sets `--max-old-space-size=4096`, use that locally.
- [x] **Frontend/backend contract checked** (2026-10-25). The regenerated OpenAPI document differs from the checked-in one only in the docstrings of the three provider transfer callbacks (no path, method or schema changed); the UI client was regenerated and `ui/src/client/contract.test.ts` fails if the client can call a route the backend does not publish (228 operations). Call initiation now returns a 504 with an honest message on a provider timeout (it was a bare 500 that the UI showed as a plain failure) and the call dialog no longer calls an unconfirmed outcome a failure.
- [ ] **UI behaviours not verified end to end:** the browser call path (WebRTC signaling, transcripts, interruption indicators), run-history states and the settings screens were not exercised against a running backend here, only type-checked and unit-tested; the telephony configuration forms are schema-driven and the "Telnyx webhook public key missing" warning already exists. No metrics page exists in the UI and none was added (metrics stay behind the devops secret).
- [x] **Deleted agents are removed after 30 days** (2026-10-26). Delete = archive with `archived_at`; the daily ARQ job (`purge_deleted_workflows`, 03:15) removes agents past `DELETED_AGENT_RETENTION_DAYS` (default 30) with their runs (their dependants cascade; billing ledger entries keep a NULL run), definitions, and the stored recording and transcript files (`adelete_file` added to the MinIO, S3 and local backends). One transaction per agent, row-locked and re-checked so a restore in the same instant wins; an agent used by a campaign is skipped and logged. 9 real-database tests, 9 table tests, 8 Settings tests.
- [ ] **Before this runs in an environment:** migration `c8e4f2a6b1d7` backfills `archived_at = now()` for agents archived earlier, so they get a full 30 days from the deploy (22 such agents in the local dev database). Stored-file deletion was tested with fakes only: it is untested against real S3 or MinIO. Files in a backend other than the one a run was written to are deleted through that backend's own client; a failure is logged and leaves an orphan file. Not covered: usage reports and billing history that were computed from deleted runs; a campaign that used the agent blocks its removal until the campaign is removed.
- [ ] **No real-carrier validation has been done (Phase 8B).** No staging environment, staging credentials or approved test numbers were available, so nothing was run against Plivo, Twilio, Telnyx, Cloudonix, Vonage, Exotel, Vobiz or ARI. What exists: `scripts/staging_preflight.py` (read-only readiness check, 17 tests; run once against the local dev stack only to prove the tool works, which is not a staging result) and `STAGING_VALIDATION.md` (the exact per-provider steps, what to observe, the questions only a real call answers, and a results table that is all NOT RUN). Do the preflight, then one controlled Plivo inbound call, before anything else.
- [x] **Wildcard proxy trust removed from production settings** (Roadmap, 2026-10-25). `deploy/hostinger/docker-compose.yaml` now requires `FORWARDED_ALLOW_IPS` (compose refuses to start without it; `.env.example` explains how to find the Traefik network), the Helm chart refuses to render without `web.forwardedAllowIps` and refuses any value containing `*`, and the root `docker-compose.yaml` defaults to loopback plus the private ranges Docker networks use (never a public client), overridable. **Operator action:** set the real proxy address/CIDR in each environment; the private-range default of the root compose is a convenience, narrow it to the nginx container in production. Tests in `test_deploy_config.py`.
- [x] **Cloudonix inbound webhook verification is enforced** (Roadmap, 2026-10-25). `verify_inbound_signature` returned True after logging a mismatch; it now returns the result of the constant-time `X-CX-APIKey` comparison with the stored bearer token and logs neither key nor tail (11 tests). **Needs a real call to confirm:** Cloudonix documents `X-CX-APIKey` as the API key of the invoked application on the voice-application request; that it equals the `bearer_token` stored in the configuration is the operator's setup. If it does not, every Cloudonix inbound call is refused (fail closed): check on the first staging call.
- [ ] **Staging must run with `ENVIRONMENT=production` (or a `DEPLOYMENT_MODE` other than `oss`).** The root `docker-compose.yaml` defaults to `ENVIRONMENT=local`, `DEPLOYMENT_MODE=oss`, which is the one combination allowed to run without `TELEPHONY_WS_TOKEN_SECRET`: a staging stack started from it without a secret has *unauthenticated media sockets*. The hostinger compose and the Helm chart default to production and cannot start without the secret; `start_docker`/`setup_*` scripts generate it.
- [ ] **Helm gives every backend pod and the migration job the whole Secret.** Narrowing it (for example only `DATABASE_URL` for the migration job) was not done because it could not be tested against a cluster here.
- [ ] **Not run here:** `alembic check` (it fails on an unrelated JSON-column comparison before comparing anything), `kubeconform`/`kubectl --dry-run` against a real cluster, and any run of the chart on Kubernetes. The Helm lint and render used a local helm container.
- [ ] **A rolling update was not exercised with live calls.** The new table is additive, so an old version running during the update ignores it, but zero-downtime behaviour is unverified; `alembic downgrade` removes the table and the repeated-webhook protection.
- [ ] `api/db/database.py` (unused engine with SQL echo on) is still there, as asked, for a separate clean-up.
- [ ] **Pick pool sizes from real data, not from this phase.** The connection budget is `(api + arq + 1 ARI + 1 orchestrator) x (DB_POOL_SIZE + DB_MAX_OVERFLOW)`; at the defaults that is 60 for one worker of each (fine) but **120 for three** (more than PostgreSQL's default 97 usable). The dev server reports `max_connections=100`; the production value is unknown. On staging read `ringent_db_pool_wait` p95, `ringent_db_connection_hold` p95 and `checkout_timeout` after about 20 real calls and a concurrent burst, and check `pg_stat_activity` while it runs.
- [x] Docker Compose (both files) and Helm now pass `DB_POOL_*` (see Phase 7 block above).
- [ ] **Cold connections cost about 100 ms, warm ones about 2 ms** (dev Postgres, loopback). `DB_POOL_WARM_CONNECTIONS` (off) opens some at API start. Decide whether to turn it on; it spends connections from the same budget.
- [ ] **Reads that remain, and why.** After the webhook: the socket handler re-reads the run and the agent (a separate request, so nothing may be carried over), `provider.handle_websocket` re-reads the run, `run_pipeline_telephony` re-reads the agent and the run. `get_telephony_provider_by_id` re-reads the provider config and the number list (3 statements) in the webhook and again for the socket; it also enforces "active, not parked", so replacing it needs a per-provider audit. `create_workflow_run` re-reads the agent inside its own transaction on purpose. A shared per-connection context would save about 7 more statements, but needs a change to every provider's `handle_websocket` or a context variable; left for its own phase.
- [ ] **Not audited: sessions held across slow work.** Only the webhook and call-start path was checked. `ringent_db_connection_hold` p95 on real traffic is the signal to look for a handler that keeps a transaction open while calling a provider.
- [ ] **Dead engine with SQL echo.** `api/db/database.py` creates a second engine with `echo=True` (it would log every statement with its parameters). Nothing imports it; delete it.
- [ ] **ARQ concurrency vs pool.** Each ARQ worker runs up to `max_jobs=10` jobs against a pool of 15; a burst of jobs can queue for connections. Watch the same wait metric.
- [ ] `DB_POOL_RECYCLE_SECONDS` is left at "never" (as before). Set it if a proxy or firewall between the app and PostgreSQL drops idle connections; `pool_pre_ping` already replaces a dead one on use.
- [ ] **Webhook idempotency** (see above) matters more now: a provider webhook can arrive for a call whose create request timed out.
- [x] The stale note about the media-socket token in `docs/developer/environment-variables.mdx` is corrected (Phase 7): masked in app and nginx access logs; **not** in nginx's error log or carrier-side logs (the error log is now handled for credential routes, see Phase 8A above).
- [ ] **Logs that still carry request detail:** `ari_manager.py` logs REST method, path and parameters on an error, and the Cloudonix session check logs the response body. Review before real traffic.
- [x] **Silero VAD session shared per process** (Phase 2, 2026-10-24). Code done and tested on this laptop: the ONNX session loads once per process (and once at API startup, off the event loop),
  each call keeps its own VAD state. Measured here: analyzer construction p50 24.6 ms to 0.06 ms (n=30, two runs), event-loop lag during 8 setups 68 ms to 0.7 ms. **Not committed**: see the next lines.
- [x] **Silero change is on the `pipecat/` submodule's `main`** (2026-10-25). Commit `edcd4780e` was fast-forwarded onto `origin/main` of `eryon-ai/pipecat` (it also exists as `origin/feat/silero-session-reuse`; no pull request, `gh` was not logged in) and the parent repo's pointer commit `2c88f48f` is pushed with branch `feat/rebrand-ringent`. A deploy built from that branch contains the change. **Still needed:** the parent branch is not merged into the parent `main`, which has moved 7 commits since this branch was cut (a trial merge showed no conflicts).
- [ ] **Silero on real servers.** The old "148 ms p50" from the dev logs was not reproduced (24.6 ms here), so it probably included more than session creation. On staging, read the
  "Loading Silero VAD model" to "Loaded Silero VAD" log gap on 20 calls and the loop-lag gauge; expect no model load after startup. `loadtest/` was not run.
- [ ] **Silero preload failure is not fatal.** If it fails at startup the API still starts and the first call raises (nothing half-loaded is kept). Watch the log for "Silero VAD preload failed"; consider failing the health check.
- [ ] **Silero memory:** one ONNX session per worker process (about 25 MB here). `scripts/run_web.sh` uses 1 worker; with more workers each loads its own copy.
- [ ] **Silero still creates one thread per call** (each analyzer has its own executor, closed by `cleanup()`). Not changed in this phase; revisit with the load test.
- [x] **Metrics written and tested** (Phase 3): call setup by stage, user-to-bot response (existing), interruption, tool time, lifecycle events, refusals, call endings by reason, provider errors by category, event-loop lag, database pool. Docs: `docs/developer/observability.mdx`. Backend tests, deliberate-breakage checks and a check that every dashboard query names a real metric and label all pass. **Nothing has been measured on a real call.**
- [ ] **Turn metrics on in staging:** `ENABLE_PROMETHEUS_METRICS=true`, a long random `RINGENT_DEVOPS_SECRET`, `LOG_LEVEL=INFO`, Prometheus and Grafana from `deploy/observability`. Then confirm `GET /api/v1/metrics` with the secret answers 200 and without it 403.
- [ ] **One scrape target per worker.** `targets.docker.json` lists only `api:8000`; with `FASTAPI_WORKERS` above 1 add `api:8001`, … or the numbers cover only the first worker. Helm can now enable metrics on the web pods (`web.metrics.enabled`, needs `secrets.devopsSecret`) and the chart README gives a per-pod scrape config; no ServiceMonitor is shipped (see Phase 7).
- [ ] **First real-call latency baseline.** After about 20 real calls read p50/p95 of `ringent_response_latency`, `ringent_interruption_latency`, `ringent_call_setup_latency` per stage and the p95 of `ringent_ai_latency` per service. Set no target before that. These are server-side timers: also listen to a recorded call to judge what the caller hears.
- [ ] **Look at the Grafana dashboard with real data.** Its queries are checked against the exported names only; layout and units were never seen filled.
- [ ] **Interruption latency needs a live check:** speak over the bot on a real call and confirm one observation appears, and that no observation appears when the bot finishes by itself. Time at the caller's ear is not measured.
- [ ] **Not measured, and why:** retries (not counted anywhere), provider timeouts as their own series (they show as `category=connectivity`), duplicate webhooks (no idempotency yet), database connection wait (SQLAlchemy offers no hook; watch `in_use` vs `limit`), telephony provider REST calls, provider request IDs on traces.
- [ ] **Media-socket handler now accepts, then times:** the first setup stage `run_created_to_media_connected` compares the stored creation time with this host's clock; check host clocks agree (or accept small skew; negative values are dropped).
- [ ] **`/api/v1/metrics` returns 404 when metrics are off even without the secret** (existing behaviour, tells a stranger metrics are disabled). The shipped nginx configs now answer 404 for the path anyway; the remote template change was not run through `nginx -t` as a whole file (the local gateway was).
- [ ] **Slow call setup:** the workflow is read about 6 times while a call starts. Cut the duplicate reads and measure.
- [ ] **Recordings and transcripts retention** policy (see Compliance below).

### Complex-business agent and DeepSeek (added 2026-10-30, see `OPTIMIZATION_NOTES.md`)

- [ ] **Real calls on the new agent 28** (full gym text, "request noted" wording, reply speed fast): about 20 calls, then read turn latency and listen for callers cut off by the 0.4 s reply speed.
- [ ] **`call_status` and the gym `captured` values** were unit tested only. Read them on a few real calls before the owner email relies on them.
- [ ] **Language text was reviewed by Claude, not a native speaker** (2026-11-01). Two errors fixed: Tamil "four hours" for "four o'clock", Bengali "which" for "any". Hindi, Marathi, Tamil, Telugu, Bengali and Kannada still need a person, listening to the real voice.
- [ ] **Calendar for real reservations** (Cal.com key and event type from the business); without it nothing is reserved and the agent now says so.
- [ ] **Discount approval path**: decide who approves above the limit and how the caller hears back; today it is only `manager_approval_pending` in the email.
- [ ] **DeepSeek tail latency**: rare 5 to 9 s turns. pipecat's `retry_on_timeout` likely does not catch them (headers arrive, tokens do not). Needs a first-token timer and a Groq fallback, measured on real calls first.
- [ ] **Not built, estimated only**: merging name and day-and-time into one step, warming STT and the model during the greeting, topic split above 12k characters. Bench each on agent 29 with `scripts/chat_bench.py` before changing the template.
- [ ] **Agent 29 (`hyroxfitness - bench v2`)** is a bench copy in the owner's organization, not on a number. Delete it when benchmarking is done.
- [ ] **DeepSeek is the default model everywhere since 2026-10-31** (`MANAGED_DEFAULT_LLM_MODEL`, the planner, knowledge-base shortening). Built: new calls move to the fallback model when the balance is empty (`llm_fallback.py`), a running call moves to it on 402, 5xx or no connection (pipecat `set_fallback`), `/superadmin/costs` warns under $1, and superusers get an email at most once a day (`tasks/platform_alerts.py`). The balance logic and email used a faked balance; the switch used a local server returning DeepSeek's 402 with real Groq behind it. The fallback is OpenRouter `openai/gpt-4o-mini`, then Groq; the OpenRouter key reports a free tier with a $100 limit, so confirm its real credit. **`EMAIL_PROVIDER` must be real in production or the alert only reaches the log.**
- [ ] **Calculator on total questions was measured on 3 scenarios, 3 runs each, in text chat.** Listen on real calls: that turn takes about 1.5 s longer, and a filler line may be wanted. Planned manual agents get it from the start and any manual agent can switch it in Agent essentials; on a manual agent only its tool description asks for it. One test gave the right total 3/3, without showing whether the tool was used.
- [ ] **Agents 2 and 9 have unpublished drafts**, so only their drafts moved to DeepSeek; they run on Groq until published.
- [ ] **`deepseek-chat` is not on DeepSeek's price page**; it answers as `deepseek-flash` with thinking off. If DeepSeek retires the name, change `MANAGED_DEFAULT_LLM_MODEL`, and check how to turn thinking off on the new name (`reasoning_effort: low` still used thinking tokens in one probe).

### Cost tracking and margin (added 2026-10-31)

Built: per-run cost (`api/services/billing/costs.py`, stored in `workflow_runs.cost_info`), Plivo's charge from the hangup callback, the customer's "This month" card on Billing and a "Charged" column on Usage, and `/superadmin/costs` (per company, per agent owner, by type, margin). Existing runs were backfilled with `scripts/backfill_run_costs.py`.

- [ ] **Rates were checked against provider records where possible** (`PRICING_AND_COSTS.md` section 8). Sarvam and real invoices are left; change a rate with `BILLING_PROVIDER_PRICES`, then `scripts/backfill_run_costs.py --all`.
- [ ] **The `pipecat/` submodule has local changes that are not committed** (`services/openai/base_llm.py`: `set_fallback`, `set_inference_usage_callback`). Commit them on the team's fork and update the submodule pointer before deploying; without them the app still runs (it checks with `hasattr`) but has no switch during a call and no after-call token count. After-call counting has not been seen on a real call, and the voicemail classifier's private LLM is not counted.
- [ ] **Prices were decided on the owner's request** (`PRICING_AND_COSTS.md` section 9). Have a CA check the GST wording on invoices.
- [ ] **`BILLING_ENABLED` is off locally**, so nothing has been charged yet and every margin shows as a loss. Turn it on in a staging run and check that charged and cost line up per run.
- [ ] **Runs older than the billing tier record** were costed by today's model setting; text chats always are (the tier is only recorded at call start).
- [ ] **`/superadmin/costs` was opened only with a non-superuser session**, which correctly got "Access denied". Its data was checked through the route on the real database; a superuser should look at the page once.
- [ ] **The Usage page is not shown to business accounts** (it redirects to Billing), so they see charges only on Billing; developer and enterprise accounts see the "Charged" column.
- [ ] **Per user means agent owner**: `workflow_runs` has no user column, so a run is counted for the user who owns the agent.

### Knowledge base and agent essentials (added 2026-10-31)

Built: "Knowledge base" in every account's menu; upload in Quick setup, Edit agent and manual create (`/knowledge-base/prepare-text` reads the file, the model shortens it to 12,000 characters, the owner edits, then saves); saved documents on an agent; "Agent essentials" in the editor's Settings for any agent (`/onboarding/agent-essentials/{id}`, saved as a draft, editor work kept); 8 languages and a real voice on manual agents; hours and FAQs in manual create; Plivo number linked from the Telephony page.

- [ ] **The limit is 12,000 characters, not words** (the owner said "words"; 12,000 words is about 70,000 characters and would go to the model on every turn). `MAX_KB_CHARS` in `api/services/knowledge_base_text.py`, `MAX_DETAILS` in `DetailsCount.tsx`. Confirm.
- [ ] **Search on its own is weak on Hindi and Hinglish**, and missed prices and hours on a real call. Documents up to 20,000 characters now go whole with each request (`MAX_WHOLE_KNOWLEDGE_CHARS`), about 6,800 prompt tokens: check the cost per call on real calls. Longer ones are searched with the question turned into English (one more model request a turn). That path was only tried by lowering the limit on a short file: try a truly long one. If the local model is down, DeepSeek picks from an outline (about 235 passages at most). Tokens of those picks and translations are not in a run's usage.
- [ ] **Knowledge-base search on managed models runs on a local model** (service `embeddings`, owner's decision, 2026-11-01). Before deploying: publish the image `ringent-embeddings` to the registry or build it on the server (`deploy/hostinger/docker-compose.yaml`), and check the 725 MB fits beside the rest on the 8 GB server. Moving to OpenAI later is possible: restore the platform key in `compile_managed_configuration` and process documents again. Compare the two on Hinglish first; OpenAI has not been tested.
- [ ] **Chunked Search has no 12,000 limit** on purpose (only the relevant parts are sent).
- [ ] **PDF and Word text for the upload editor is read in the ARQ worker** (`extract_knowledge_text`), with the request waiting up to 180 s. Tested end to end with an HTML file; not yet with a real scanned PDF (OCR is off by default).
- [ ] **The essentials language sets voice and listening only**; it does not translate an existing agent's prompts.
- [ ] **Facts that disagree are settled by the owner at save time** on Quick setup, Edit agent, manual create and Agent essentials; the answer goes in the prompt. Tested live, and the box on a real screen on manual create. Left: a conflict the check misses still lets the agent say either value (no rule fixes that on `deepseek-chat`; 12 texts checked so far, none missed, too few to promise), and chunked documents are not read by the check.
- [ ] **Manual agent owner email** goes out on every connected call; Quick setup's goes only on bookings and messages, because manual agents have no fixed call outcomes.
- [ ] **WhatsApp confirmation** stays Quick-setup-only (needs template approval).
- [ ] **Number +91 22 6998 0451 still points at agent 28, which is archived.** Attach a live agent before inbound calls can work.

## 4. Compliance (flagged, not researched)

- [ ] Rules for outbound calls in India (TRAI / DLT / do-not-disturb) if campaigns are sold.
- [ ] Wording that tells callers the call may be recorded; retention period for recordings
      and transcripts; privacy policy and DPDP obligations.
- [ ] Calling hours also for API-triggered calls (today only campaigns). Open decision.
- [ ] Embed widget: empty `allowed_domains` allows every site. Open decision.
- [ ] Cloudonix inbound signature check still passes always (`TODO` in code). Only matters if
      Cloudonix is offered.

## 5. Code and release

- [x] Backend suite: 4025 passed, 2 skipped, 0 failed (2026-10-11, on `feat/smb-managed-setup`
      before the industries commit; the industry tests were run separately and pass).
- [x] UI: type-check, lint, 206 tests pass.
- [x] `fix/audit-hardening` pushed (9 commits). No pull request opened yet.
- [ ] `feat/smb-managed-setup` pushed and reviewed (local only).
- [ ] Docs updated for the new setup page and endpoint (`POST /api/v1/onboarding/smb-setup`
      is in the API reference, no guide page).
- [ ] `scripts/setup_requirements.sh` fails on macOS (torch `+cpu` wheel); fine on Linux servers.
- [x] Pillow 12.3.0 had 24 known CVEs and pipecat-ai caps `Pillow<13`. `api/overrides.txt` now
      installs Pillow 13.0.0 (pipecat install steps and the Security scan). Backend suite passes on
      it (4195). Not checked on a real PDF through Docling (docling-core still declares `<13`).
      Remove the override once pipecat allows Pillow 13 itself.

## 6. Fake, mock or dev-only today: must be real in production

Each line: what it is now, what production needs, and how we know. Where a value was
judged only by how it looks (placeholder-like, localhost), the value itself was not
read out; check it.

### Integrations that were only tested against fakes
- [ ] **Exotel.** Tested only with fake credentials (it answers 400). No saved Exotel
  configuration in the dev database, no real KYC-passed number, no App Bazaar flow, no
  real call. Needs: real account, number, flow, one real call.
- [ ] **Cal.com.** Tested only against a fake local server. Needs: real account, event
  type id, API key, Google/Outlook calendar connected, one real booking.
- [ ] **WhatsApp.** Meta's API was mocked. Needs: real WhatsApp Business account and
  number, Meta-approved template with three variables, permanent token, one real message.
- [ ] **Email.** `EMAIL_PROVIDER` is `log`: verification, password-reset and invite mails
  are only written to the log. Needs: `resend` or `smtp` with its keys and `EMAIL_FROM`.
- [ ] **Opening hours in the ready-made agent.** The model compares `{{current_time_<TZ>}}` with the hours itself
  (no code check), so it needs a few text chats. Checked on 2026-10-24 on the managed model: a Sunday and an after-closing booking were
  refused and a Monday 3 pm booking went through. Not yet asked "are you open now?" or a holiday date.
- [ ] **Transfer to the owner** (optional "Your phone number" on `/setup`, Plivo only). Built and unit-tested; in a
  text chat the transfer always fails (not available in text), which showed the fallback works: the agent says the owner
  cannot pick up and offers to take a message. Needs one real call: ask for the owner, owner picks up (connected), and
  owner does not pick up (agent takes a message). Check how long the caller waits (tool timeout is 30 s).
- [ ] **Message path of the ready-made agent** (caller leaves a message instead of booking; owner gets a "New message" mail).
  Unit-tested only. Text-chat checked on 2026-10-24 (message, booking and closed-time requests behave); still needs one real call. Quick setup now saves the call outcomes
  `appointment_booked` / `message_left`; the mail and WhatsApp nodes are keyed on them (before, on `qualified`, which was never set).
- [ ] **Call outcome in text chats.** The engine log shows `end_call -> message_left` / `appointment_booked`, but the text-chat run
  is saved with `end_call` (it is stored before the outcome is refined). Not seen on voice calls yet: check the outcome
  of the first real call on the Calls page.
- [ ] **Edit my agent, FAQ and flag a call.** Unit, DB and HTTP-flow tested and looked at in a browser on the dev app. Needs one pass on the real
  stack: edit the greeting and hours, call the number and hear the change; add a FAQ and ask it on a call; flag a real call and see it on Overview.
- [ ] **New languages** (Hinglish, Marathi, Tamil, Telugu, Bengali, Kannada). Text-chat checked for Hinglish, Tamil and Marathi (replies in the right language and script).
  Needs: a native speaker to read the fixed lines in `smb_languages.py` (then drop the language from `BETA_LANGUAGES` and the UI note); one real call in each
  language you will sell, to hear the Sarvam voice and check Deepgram understands short replies. Gujarati, Malayalam, Punjabi need another transcriber.
- [ ] **Setup checklist.** Built, unit/DB/HTTP tested and looked at in a browser. It shows "wallet done" whenever billing is off; check it with billing on.
- [ ] **What a caller hears when a call cannot be taken** is one English sentence read by the provider's own voice (Plivo `Speak`). Hear it on a real call; consider
  Hindi, and a recorded line in the business's voice. Also check that Plivo does not play its own message before ours.
- [ ] **Health banner and routing** are tested against the real dispatcher with Plivo and Redis replaced. Needs one real call with the wallet at zero and one with the agent archived.
- [ ] **Booking email to the owner.** Built (Email Follow-up node, optional on `/setup`) and unit-tested with the mail
  sender mocked; with `EMAIL_PROVIDER=log` it only reaches the log (the result says `logged_only`). Needs a real provider, then one real mail.
- [ ] **Payments.** `BILLING_ENABLED=false`; Razorpay lines are commented out. Needs:
  real Razorpay keys and webhook secret, then one real top-up.
- [ ] **LLM and voice keys.** Groq and Sarvam are free-tier keys. DeepSeek and OpenRouter (GPT-4o)
  now work as managed models (live text-chat 2026-10-12, both passed). The **OpenRouter balance is
  nearly empty** (402: it could afford about 4,000 tokens) and the **OpenAI key has no credits** (429),
  so GPT-4.1 mini and knowledge-base embeddings fail until credits are added. Rename
  `MANAGED_GPT_4o_API_KEY_openrouter` to `MANAGED_OPENROUTER_API_KEY` (the old name still works).

### Settings that are localhost or placeholder-like (`api/.env`, `ui/.env`)
- [ ] `BACKEND_API_ENDPOINT`, `UI_APP_URL`, `NEXT_PUBLIC_BACKEND_URL`, `BACKEND_URL` are
  localhost. Needs: the real https domain. Exotel callbacks and signed recording links
  are built from these.
- [ ] `MINIO_ENDPOINT` and `MINIO_PUBLIC_ENDPOINT` are localhost; `MINIO_ACCESS_KEY` and
  `MINIO_SECRET_KEY` look like development defaults. Needs: real storage with new
  credentials and backups.
- [ ] `DATABASE_URL` and `REDIS_URL` point at local Docker containers. Needs: a backed-up
  Postgres and Redis with new passwords.
- [ ] `RINGENT_DEVOPS_SECRET` and `TURN_SECRET` look like placeholders. Needs: long
  random secrets.
- [ ] `TURN_HOST` is localhost. Needs: a real TURN server, or browser calls (embed
  widget) will fail over the internet.
- [ ] `OSS_JWT_SECRET`, `AUTH_PROVIDER`, `DEPLOYMENT_MODE` and `TELEPHONY_WS_TOKEN_SECRET`
  are not in `api/.env` at all (the code default is used). In production the server
  refuses to start on a weak session secret, so these must be set deliberately.
- [ ] `NEXT_PUBLIC_NODE_ENV=development` and the UI runs with `next dev`. Needs: a
  production build and `NEXT_PUBLIC_NODE_ENV=production`.
- [ ] `NEXT_PUBLIC_GTM_ID`, `NEXT_PUBLIC_META_PIXEL_ID`, `NEXT_PUBLIC_EVENT_BANNER` came
  from the `env.txt` that was supplied. Confirm they are the real production ids, or
  development traffic will pollute analytics.
- [ ] `ENABLE_SIGNUP`, captcha (Turnstile) and Langfuse are unset or commented. Decide
  whether signup is open and how bots are kept out.

### Data and how it runs
- [ ] The dev database holds test data: agents 1 to 8 (several archived test agents), the
  local account and fake runs. Production starts from a clean database.
- [ ] The backend runs through `scripts/start_services_dev.sh` with `uvicorn --reload`.
  Needs: the Docker images or a production process manager.
- [ ] The ARI manager runs although Asterisk is not used. Set `ENABLE_ARI_MANAGER=false`.
- [ ] Everything that was mocked (Meta, Cal.com, Exotel) gets one real end-to-end test.

## How to keep this file honest
When something is done, tick it and write how it was checked and the date. When a test or
an assumption turns out wrong, change the line rather than deleting it.

## FitZone exam (2026-11-01, see OPTIMIZATION_NOTES.md)

- [x] First question answered at once, every part answered, manager offered, no false "I will check the system". *Text chat, 3 runs each.*
- [ ] Run the exam on a real phone call: delay, interruptions, noise, and how a long reply feels
- [ ] Connect a real calendar for live availability; until then every slot is only a request
- [ ] Run the new rules in Hinglish scripts and other languages on real calls; digits were checked on the voice in Hindi only
- [ ] Long documents: Q7 leaves out the ₹200 limit, and each turn is about 1.2 s slower than the whole document path
- [ ] `python scripts/chat_bench.py --suite fitzone_exam` after any prompt change

## First phone call findings (2026-11-01, see OPTIMIZATION_NOTES.md)

- [ ] **Fixed public address.** The quick Cloudflare tunnel loses its address and stops calls. A named tunnel needs a domain on Cloudflare; production needs a server on our domain.
- [ ] **Phone test of the new ending and saved details.** Tested only in text chat so far: incoming and outgoing call, the agent ends the call, details saved, delay against 2.125 s.
- [ ] **"Caller is done" from every step can bring back false hang-ups.** The old free model hung up on unclear replies. Passed one run on DeepSeek. Watch `end_call` runs on real calls.
- [ ] **Fast reply speed on agent 113.** Listen for callers being cut off when they pause; go back to 0.6 s if so. Choose a default for other agents only after that.
- [ ] Say a real date for "परसों" when noting a request, and drop the word "authorized" from discount replies.
- [ ] Mobile Phone Sales Assistant (agent 10) and other older agents are not on the new ending. They do get saved details on hangup, as that is in the engine.

## Security foundation (Phase 0 and 0.1, 2026-11-02)

Done, with tests. Nothing below has run on a real deployment:
- [x] Secrets encrypted before storage, including flow node secrets and agent model overrides. Raw column values checked. *`test_credential_encryption_db.py`, `test_workflow_secret_encryption_db.py`, real test database.*
- [x] Key transition: dedicated key, old keys and the JWT fallback readable, migration resumable and repeatable, wrong key refused, two-factor included. *Same files.*
- [x] Model cannot replace presets or send undeclared arguments; other-step functions refused; output and logs reduced. *`test_tool_safety.py`.*
- [x] One outbound URL policy in every mode; connection pinned for tools, webhooks, MCP, ARI, VICIdial, OpenAI-compatible model clients. *`test_outbound_url_security.py`.*
- [x] Writes recorded in `external_operations`: repeats and redelivered jobs do not send twice; unknown stays unknown. At-most-once. *`test_external_operations_db.py`, fake writers.*
- [x] Document ownership, delete, restore, purge, reprocess, stuck recovery, last good version kept, owner screen. *`test_knowledge_lifecycle_db.py`, `DeletedDocuments.test.tsx`.*
- [x] Stored role decides on every auth provider. *`test_phase0_authorization.py`, no real Stack project.*
- [x] Audit entries carry the outcome. *`test_phase0_authorization.py`.*
- [x] Full CRM evaluation written: `architecture/08-business-workspace-crm-evaluation.md`. Nothing in it is built.

Before any deployment:
- [ ] **Set `DATA_ENCRYPTION_KEY` and back it up apart from the database.** Hosted API refuses to start without it; Helm requires `secrets.dataEncryptionKey`.
- [ ] **Run migrations** (`d1a7c3e9f5b2`). Without the table, writes through tools fail closed.
- [ ] **Back up the database, run `python -m scripts.encrypt_credentials`, then `--verify`.** Then empty `DATA_ENCRYPTION_KEYS_PREVIOUS` and set `ALLOW_PLAINTEXT_CREDENTIAL_READS=false`. Until then old secrets stay in clear.
- [ ] **Local dev database:** same steps. It has no dedicated key yet.
- [ ] **List private destinations in `OUTBOUND_URL_ALLOWED_HOSTS`:** PBX (ARI, VICIdial), local models (Ollama, Speaches), self-hosted tools. They now fail everywhere otherwise, OSS mode included.
- [ ] **Self-hosted Deepgram or an ElevenLabs proxy** must be listed too.
- [ ] **Stack Auth deployments:** set owners in `organization_users` before upgrading. Team routes are off there.
- [ ] Run one real inbound call per provider after the migration: routing now uses a keyed hash.

Open:
- [ ] **Headers typed into an HTTP tool (`tools.definition`) are in clear and unmasked.** Use a credential; encrypting them needs mask and merge in the tool UI.
- [ ] A secret in a webhook header with a name that does not look secret stays in clear. Use a credential.
- [ ] Deepgram, ElevenLabs and Hugging Face STT are limited to vendor hosts, not pinned. Other providers with a fixed vendor URL were not changed.
- [ ] A row marked `uncertain` has no screen: someone must read `external_operations` and check the other system.
- [ ] Protection is at-most-once. Nothing here was run against real Cal.com, WhatsApp, a CRM or a remote MCP server. Real S3, MinIO and Stack Auth: not verified.
- [ ] Model clients are not closed explicitly (`_pin_customer_endpoint`); watch for leaked connections under load.
- [ ] Explicit team and auth audit entries record no `outcome`: their action names already say what happened.
- [ ] ESLint does not run here: `eslint.config.mjs` cannot load `eslint-config-next/core-web-vitals`.

## Business platform (CRM, workspace, templates, Zoho, agent CRM tool, 2026-11-02)

Built and tested locally, not committed. Design: `architecture/08-business-workspace-crm-evaluation.md`; what was built is in its "Build status" section.

Done, with tests on the real test database (no external service):
- [x] Business roles manager, sales, front desk, staff; `crm.*`, `knowledge.*`, `integrations.*` permissions; record scope (all or assigned) enforced in every CRM query. *`test_crm_db.py`, `test_phase0_authorization.py`.*
- [x] Bulk invite and per-member record scope. *`test_team_bulk_invite.py`; the scope route needs local auth.*
- [x] Contacts and leads (one table, lifecycle), duplicate phone refused in any format, pipeline stages, sources, custom fields (25, typed), notes and history, tasks, appointments, CSV export. *`test_crm_db.py`.*
- [x] Staff without a login, weekly shifts, leave, free-slot search; double booking refused by the database (two racing requests: one wins). *`test_crm_db.py`.*
- [x] Gym and Real estate templates, additive install and upgrade; gym plans, memberships, attendance, dashboard from real rows; payment fields hidden without `crm.payments.view`. *`test_crm_db.py`.*
- [x] Knowledge collections, resolved to documents at call start, organization-checked. *`test_crm_db.py`.*
- [x] Agent CRM tool (8 opt-in operations), organization from the run, idempotent writes, membership details only after a full-name match. *`test_crm_db.py`, `test_crm_tool.py`.*
- [x] Zoho connector (OAuth, search, upsert, notes, refresh, revoke), outbox with retry, conflict, disconnect, field mapping. Tokens encrypted, never returned. *`test_crm_sync_db.py`, HTTP mocked.*
- [x] Screens: CRM (overview, contacts, record, pipeline, tasks, appointments, activity, gym, setup), Workspace, Integrations, knowledge collections, CRM tool type. *Vitest: `crm.test.ts`, `CrmToolConfig.test.tsx`, `TemplatePicker.test.tsx`, `integrations/page.test.tsx`.*

Before any deployment:
- [ ] **Run migration `e5c2b8f4a1d9`.** It creates `btree_gist` (a trusted extension; the database user must be the database owner or allowed to create it) and 20 tables, adds `organization_users.record_scope` and the `crm` tool category. Downgrade drops them and deletes CRM tools.
- [ ] **Zoho app:** register a server-based client in the Zoho API console, set `ZOHO_CLIENT_ID`, `ZOHO_CLIENT_SECRET`, `ZOHO_REDIRECT_URI` = `<API URL>/api/v1/crm/connections/zoho/callback`, optional `ZOHO_ACCOUNTS_SERVER` (default `https://accounts.zoho.in`). Without them the Integrations screen says Zoho is not set up.
- [ ] **ARQ worker must run** (`process_crm_sync_job`, sweeper every 5 minutes). Without it sync jobs stay pending; nothing is lost.
- [ ] After key rotation, `scripts/encrypt_credentials.py` now also re-encrypts `crm_connections.tokens`.
- [ ] Assign roles to existing members: everyone keeps their old role; nobody gets a business role automatically.

Open:
- [ ] **Not verified against a real Zoho org.** Request and response shapes follow Zoho's v8 documentation; field API names differ per org (mapping screen).
- [ ] **Two-way sync and Zoho webhooks are not built.** Changes made in Zoho do not come back; with Zoho authoritative, a later Ringent change stops as a conflict instead of overwriting.
- [ ] **No real phone call has used the CRM tool.** Tool time per turn is unmeasured; measure before turning it on for customers.
- [ ] Class timetables for gyms, and Real estate's own tables (properties, deals): not built; Real estate runs on the shared tables only.
- [ ] Reminders for due tasks and expiring memberships are lists, not notifications (no email or WhatsApp sent).
- [ ] Contact deletion is soft and has no restore screen; no CRM data export for a customer's own deletion request yet.
- [ ] Times typed into date fields in the browser use the browser's timezone; slots and lists use the organization's.
- [ ] Indian privacy law review for customer records, recordings and consent: flagged, not done.
- [ ] Screens were not clicked through in a browser this time (the test-account login could not be read); the same flows ran through the local API and Vitest.
- [ ] `test_billing.py::test_quota_check_reports_insufficient_credits` failed once in the full suite while local services were busy, and passes alone and in the earlier full run. Watch it.

## Phase 2: integration and end-to-end checks (2026-11-03)

Fixed, with tests:
- [x] **Quick setup agents can use Ringent's CRM** (`use_crm` on Quick setup and the agent page). The flow looks the caller up, saves a new caller as an enquiry before moving on, books real free slots from staff shifts when no Cal.com calendar is connected, and turns left messages into tasks. *`test_smb_crm_flow.py`; real model run below.*
- [x] **Every call goes on the customer's CRM history** after it ends (completion job; customers the agent touched, or an existing customer with the caller's number; nobody is created). *`test_smb_crm_flow.py`, run 1812.*
- [x] **The availability tool knows today's date.** A real model asked for "tomorrow" as 2025-06-11 and got "no free slots"; a past date now returns an error with today's date, and "today"/"tomorrow" are accepted. *`test_crm_tool.py`.*
- [x] **The name step called the next step without saving the caller** (real model): with the CRM the step now says to look up or create first. *Real model run 1811.*
- [x] **`./start.sh` left a running backend alone**, so the ARQ worker (no auto-reload) had been on 2 November code: CRM sync and the call history never ran locally. It now always restarts the backend services.
- [x] Local `ui/node_modules` was older than the lock (Sentry 10.63 without `@sentry/nextjs/config`), so the local UI would not start. `npm ci` fixed it; anyone pulling must run it too.
- [x] **A wait line before a booking** ("One moment, booking that now.", per language, editable on the CRM tool as "Said before booking"). It is spoken before `book_appointment` only, so a 5 s booking is not silent. *`test_crm_tool.py`, run 1813.*
- [x] **Booking was said twice.** An end step reached through a pathway with its own line now ends the call after that line, with no model reply (`pipecat_engine.py`). *`test_text_and_audio_playback.py`, run 1816.*
- [x] **Text chat saved `end_call` instead of `appointment_booked`.** The runner now waits for the engine's teardown, where the outcome is classified. *`test_workflow_text_chat.py`, run 1816.*
- [x] **Flaky voice test fixed:** checks wait for interruptions instead of reading counters at once; 24 of 24 runs under load. *`test_answer_supervisor_late_speech.py`.*
- [x] **A hard reload signed the user out and left the CRM feed loading.** Requests left before sign-in finished, got 401, and the 401 handler logged out. Requests now wait for sign-in, and a 401 on a request without a token is ignored. *`OrgConfigContext.test.tsx`, `apiClient.test.ts`.*
- [x] Tenant isolation through real routes for agents, runs, versions, credentials, tools, documents, content and CRM connections; secrets never in a response. *`test_tenant_isolation_db.py`.*

Real model runs (DeepSeek, text chat, local business test org, runs on agents 115-120, all archived afterwards, balance 1.81 USD before and after, so under 1 cent):
- Price answered from the business details (Rs 1500, free trial). Name, then phone (text chat has no caller ID), then a lead created by the agent; tomorrow's slots came from the trainer's 05:00-13:00 shift; trial booked; the call recorded as `appointment_booked`.
- Second run, same caller and slot: the existing contact was found (no duplicate), the booked 05:00 slot was not offered (06:00 booked instead), and the call was added to the history.
- Measured per turn (text, no STT or TTS): median 2.1-2.4 s; with a CRM lookup 2.2-3.4 s; lookup plus lead 4.4 s; booking 4.7-5.4 s.

Open:
- [ ] **No phone call has used the CRM tool.** Plivo needs the manual check below. On the first call also confirm the outcome is saved as `appointment_booked` and the caller hears the booking only once.
- [ ] Browser: CRM overview, contacts, a new contact and the activity feed were clicked through on a local test account. Not seen in a browser: Quick setup "Extras" step (needs Plivo credentials to get past step 2) and the "Said before booking" field on the CRM tool.

Manual phone check (Plivo, an approved test number, after `./start.sh`):
1. Inbound call to the Quick setup agent with "Save callers and bookings in Ringent CRM" on: ask the price, book a trial for tomorrow.
2. Check CRM: one contact with the caller's number (no "need phone" question, caller ID is used), one appointment with the trainer, the call on the history with its recording link.
3. Call again from the same number: the agent finds the caller, no second contact; ask for the same time: it is not offered.
4. Interrupt the agent mid-sentence (barge-in), stay silent 10 s, say goodbye: check the call ends and the disposition.
5. Note the turn delay on the booking step and that "One moment, booking that now" is heard before it.
6. Outbound: start a campaign call to the test number; check the run, recording, transcript and usage minutes in Agent Runs and Billing.

## Phase 3: pilot launch and SaaS operations (2026-11-04)

Built (migration `f3a9d1b7c2e4`; tests in `test_saas_platform_db.py`, real database and routes, mocked: card provider and email):
- [x] **Plans and subscriptions** (`api/services/platform/plans.py`). Plans live in `billing_plans` (limits: agents, team members, call minutes per period, storage MB, allowed integrations; a missing limit means none). An organization with no subscription has no plan limits, as before. Trials, plan change, cancel at period end, resume, renewal sweep (hourly ARQ job `sweep_subscriptions`), a few days of grace (`SUBSCRIPTION_GRACE_DAYS`, default 3), history in `subscription_events`. **No plan was seeded and no price was invented**: the platform creates plans in Platform → Plans.
- [x] **Limits are enforced on the server**, not in the UI: agent creation (all four routes, duplicate, MCP), invites and invite acceptance, Zoho connect, knowledge upload, and every call start (`quota_service`: plan in force and minutes left). An expired or cancelled plan blocks those with 402 but still lets the owner read the billing page. *Tests: the API route returns 402, another organization is untouched.*
- [x] **Charging is behind `SubscriptionProvider`.** `manual` (default): nothing is charged, a paid plan is switched by Ringent (the customer's request becomes a billing ticket, one per plan) and the platform records payments. `test`: always succeeds, moves no money, for local checks (`SUBSCRIPTION_PROVIDER=test`). **No card provider is wired.** Razorpay Subscriptions would need: plan ids per plan, `create/cancel` calls, a webhook that maps `subscription.charged/halted` to `renewed/payment_failed`, and a decision on GST invoices. Wallet top-ups (Razorpay orders) are unchanged and separate.
- [x] **Usage events** (`usage_events`, `api/services/platform/usage_events.py`): call seconds, LLM tokens, STT seconds, TTS characters, phone provider charge, written once per finished call. The key is the run and kind, so retries and the unbilled-run sweep cannot double count (database unique key; a real bug found by the test: a batch insert dropped the cost columns). Costs keep their source: `provider` (phone provider reported) and `estimated` (Ringent's rates in `billing/costs.py`, overridable with `BILLING_PROVIDER_PRICES`). No known rate, or the customer's own keys, is stored as empty, never zero. Totals by kind, provider, agent and day.
- [x] **Customer dashboard** (Overview): calls, answered, missed, talk time, agent activity, enquiries, appointments, follow-ups, CRM activity, knowledge documents, plan meters, and Gym / Real estate tiles. From stored rows, date range, one organization (tested).
- [x] **Onboarding**: the checklist is worked out from real data, so it cannot lose progress or duplicate anything; it now also tracks business profile, business type, team and knowledge (`percent`). Template install twice adds nothing (tested). **Preflight** (`GET /onboarding/preflight/{agent}`): published, first step, active, number, phone account, voice service, wallet, plan, tried in the browser; recommended: hours, knowledge, CRM. Shown on Overview. An agent is never shown ready while a required check fails. *Publishing is not blocked by it.*
- [x] **Platform admin** (`/superuser/platform/*`, UI `/superadmin/platform`): overview, customers (search, paging), plans, plan assignment, payment recording, usage, failed work (webhooks given up, CRM sync failures, integrations in error: error text only), health, support, pilots. Access is checked on the server per route: `is_superuser` = full; `users.platform_role` = `support` (read, tickets, pilot issues) or `viewer` (read). An organization owner has none (tested). Every change is audited (`platform.*`). Suspend and restore stay in Companies.
- [x] **Support**: tickets with category, priority, status, internal notes (never returned to the customer, tested), the customer's own call attached as facts (status, disposition, duration; no transcript), integration state for integration tickets. Ticket text is redacted for keys, tokens, passwords and card numbers before saving (checked in the real stack).
- [x] **Pilots**: mark an organization, stage, onboarding percent, usage, customer feedback and issues with resolution, Gym pilot checklist (ticked only when the data exists), CSV export (formula-safe). No fake customers or metrics are created.

Measured (test database, one organization with 50,000 calls and 200,000 usage events, PostgreSQL in Docker on a laptop): usage by kind over 30 days 25 ms median; by day 78 ms; the plan minutes check made on **every call start** 16 ms; dashboard call stats 51 ms (30 days) and 22 ms (7 days). Indexes used: `ix_usage_events_org_kind_time`. At much larger volumes the minutes check should read a per-period counter instead of summing events. Not measured: concurrent load, Redis, worker throughput.

Security findings:
- [x] Subscription, limits, admin roles and organization isolation are enforced on the server and tested (see above). Suspension was already enforced in `get_user` and call start.
- [ ] **Platform staff cannot be given the `support` or `viewer` role from the UI.** Set `users.platform_role` in the database for now.
- [ ] **No full data export or organization deletion.** What exists: CRM contacts CSV, usage CSV, soft delete of agents and documents with purge after `DELETED_*_RETENTION_DAYS` (30). **Call recordings, transcripts, tickets and usage events have no retention rule**, and nothing deletes automatically. A retention policy needs the owner's decision (suggested to decide: recordings and transcripts, ticket text, usage events, CRM data after cancellation) before anything is purged.
- [ ] Platform-admin reads of customer data (tickets) are not audited; writes are.
- [ ] Storage limit counts knowledge documents only. Recording size is not stored, and a document's size is set after processing, so a new upload is refused only once the plan is already full.
- [ ] Failed ARQ jobs are not listed in the admin area (ARQ keeps them in Redis only for a while). Webhook, CRM sync and integration failures are.
- [ ] Support has no email notification to the platform or to the customer yet; the customer sees status changes on `/support`.
- [ ] Alerts: operational alerts exist for the DeepSeek balance only. Nothing pages anyone on a rising failure rate.
- [ ] Backups, health checks and graceful shutdown already exist (`docs/deployment/production-checklist.mdx` §6, `/api/v1/health`, shutdown in `api/app.py`). A restore was not tested here.

Not verified in a browser: the Platform admin page (a platform admin account was not used; making one was refused earlier). Checked in a browser on a local test account: Subscription, Support, Overview dashboard and preflight. Quick setup still needs real Plivo credentials, so the full onboarding journey was not clicked through to a test call.

Before a real pilot customer:
1. Create the real plans (names, prices, limits) in Platform → Plans and decide how payments are collected; choose `manual` or wire a card provider.
2. Give platform staff roles; decide the retention policy; decide who answers tickets and how they are told.
3. Do the manual phone check in Phase 2 on a real number, then run the Gym pilot checklist for the first organization.

## RAG security hardening, retrieval and performance (2026-11-04, see architecture/10-rag-hardening.md and scripts/rag_eval/RESULTS.md)

Built and tested (real database, mutation-checked): per-organization and per-agent retrieval on every path, fail-closed empty assignment, uploads validated by
content (allowlist, magic bytes, Office archive limits, safe names, document id bound to the file key), worker organization check, documents with instruction-like text
held until the owner approves them, all retrieved text labelled as untrusted source material, "cannot verify" instead of guessing, LLM passage picking removed,
hybrid (dense + full-text) search with per-model relevance verdicts, tenant-integrity foreign key, scoped query-vector cache, all-or-nothing re-embedding, audit and metrics.
Deploy the migration `b5d7a2c9e4f1` with the code (the code reads the new columns). It was applied to the local dev and test databases only.

- [ ] **Run a virus scanner for uploads.** The hook is built (`CLAMAV_HOST`, `CLAMAV_PORT`, `CLAMAV_REQUIRED`); nothing is deployed, so today nothing is scanned. Add a clamd service to the compose file and set `CLAMAV_REQUIRED=true` once it runs.
- [ ] **Isolate the document parser.** Docling runs inside the ARQ worker with no CPU, memory or time limit. Give the worker container limits and a job timeout (`job_timeout` is not set in `tasks/arq.py`).
- [ ] **Re-calibrate the relevance thresholds on real questions** (`scripts/rag_eval/run_eval.py --calibrate`). The shipped numbers come from 48 synthetic questions, 8 of them unanswerable.
- [ ] **Decide on multilingual-e5-large.** It lifted Hinglish recall from 0.79 to 0.93 on the test corpus but needs 1.7 GiB RAM and about 4x the latency. Pilot it for one organization on real questions before any change; migrate with `api/services/knowledge_reembed.py`, then switch the setting.
- [ ] **Large organizations.** Search cost follows the organization's own passage count (110 ms at 20,000 passages, over a second at 16 concurrent searches). Keep each step's documents narrow, or store vectors 384-wide before onboarding an organization above about 10,000 passages.
- [ ] Prompt-injection scanning is a pattern list (English, Hinglish, Hindi). It is one layer; expect misses. Review the "Held for review" list in the pilot.
- [ ] No document version history (`updated_at` is the version). The duplicate-upload check has no unique index (two simultaneous uploads can both pass).
- [ ] Not done: Row-Level Security (reasons in architecture/10), contradiction detection, a reranker model, parent-child retrieval (no gain measured), `bge-m3` and OpenAI embeddings (not evaluated), SSRF check of Docling's HTML backend.
- [ ] Settings added: `KB_WHOLE_MAX_CHARS` (20000), `KB_WHOLE_MAX_DOCS` (5), `KB_EMBEDDING_CACHE_TTL_SECONDS` (600), `KB_EMBEDDING_CACHE_ENTRIES` (2048), `KB_RRF_K`, `KB_KEYWORD_STRONG/FLOOR`, `KB_DENSE_FLOOR/STRONG` (override for all models), `KB_MAX_FILE_BYTES`, `KB_MAX_ZIP_ENTRIES`, `KB_MAX_UNCOMPRESSED_BYTES`, `KB_MAX_COMPRESSION_RATIO`, `KB_MAX_EXTRACTED_CHARS`, `EMBEDDINGS_TOKEN` (embeddings server).

- [ ] **Voice timing tests still flake under full-suite load.** In one CI-like full run of 6,392 tests, `test_answer_supervisor_late_speech.py::test_human_during_screening_reply_is_retained_and_releases_workflow[False-screening_message1]` and `test_call_monitor.py::test_recorded_greeting_starts_idle_after_playback[False]` failed (playback finished before the check). Both passed 3 of 3 runs alone and in the four other full runs that day. They are the same race as the earlier note: the fake audio output needs to wait on events, not timers.

## Financial safety audit (2026-11-04, see architecture/11-financial-decision-report.md)

Audit and model only: no price, bonus tier, GST or ledger rule changed. Model: `scripts/finance/unit_economics.py`, guards: `api/tests/test_unit_economics.py`. Zero-loss is NOT claimed: provider invoices, Plivo CDRs and the Razorpay fee are unverified.

- [ ] **Owner decision: minimum call charge.** An answered call under about 8 s loses money at Rs 6/min (a caller hanging up in the greeting); a transfer leg or a crash that is not billed loses more. Options in the report (per second, 10 s minimum, 30 s minimum).
- [ ] **Wallet reservation.** `authorize_call` only checks balance >= Rs 2; parallel calls can overspend and no code clamps the wallet at zero. Build after the other session's billing edits are merged.
- [ ] **Spend circuit breaker, per-organization daily/monthly caps, high-cost-call alert.** None exist.
- [ ] **Store provider billed duration, call legs and number rental** (only Plivo `TotalCost` is kept) so estimates can be reconciled against provider cost. Plivo cost is converted at a fixed 84 INR/USD.
- [ ] **Bring evidence to upgrade ESTIMATED to VERIFIED:** a month of Plivo CDRs, Deepgram, Sarvam and DeepSeek usage/invoices, Razorpay settlement report (real fee, GST on fee, refunds), real server and database costs.
- [ ] **Test cheaper voice and speech models** on our own Hindi/Hinglish audio before any switch: Sarvam bulbul v4 flash (saves about 44 p/min at the regular Rs 2/1k price; the Rs 1 promo ends 12 Nov 2026), Soniox STT (about 47 p/min cheaper than Deepgram), Sarvam STT (about 15 p/min cheaper). Add the new model's rate to `api/services/billing/costs.py` first or its cost shows as unpriced. Details and prices: `architecture/12-cost-breakdown-and-model-options.md`.
- [ ] Read the prices not retrieved yet (Google Chirp 3, Azure TTS, OpenAI, Groq official table, Voyage/Cohere embeddings) and re-check every vendor price before launch.
- [ ] **Ask the CA:** GST timing on wallet top-ups (advance), bonus and unused credits, refunds and credit notes, input credit on provider GST, top-up invoice format.
- [ ] **Price and bonus config has no version or effective date** (environment values). Add before any future price change. Check production for balances bought at the old Rs 4/min before changing anything.
- [ ] Post-call LLM calls, embeddings, recordings and storage are not metered into call cost.

## Environment files (2026-11-05)

Fixed: `api/.env` name `MANAGED_GPT_4o_API_KEY_openrouter` is now `MANAGED_OPENROUTER_API_KEY` (code reads both); the stale backup `api/.env.bak-before-tunnel` had lowercase `pilvo_*` names; the managed price default was still 400 (Rs 4) in `api/.env`, `api/.env.example` and both docker-compose files and is now 600 (Rs 6). Naming rules are in `DEVELOPER_GUIDE.md` and enforced by `scripts/check_env_names.py` and `api/tests/test_env_naming.py`.

- [ ] **Razorpay test keys were pasted into the tracked `api/.env.example` twice** (once as `razorpay_API_KEY`, once as `Test_Key_ID`). Both times they were moved to the git-ignored `api/.env` and removed from the example; nothing was committed. Never put keys in `*.example`. Consider rotating the test secret anyway, because it sat in a tracked file.
- [ ] `RAZORPAY_WEBHOOK_SECRET` is empty: create the webhook in the Razorpay dashboard (URL `<BACKEND_API_ENDPOINT>/api/v1/billing/razorpay/webhook`, events `payment.captured`, `order.paid`), needs a public URL (tunnel) and its secret in `api/.env`. Until then a closed browser tab after payment is not recovered by the webhook.
- [ ] Browser checkout with a test card has not been run (needs a signed-in account); only order creation against Razorpay was verified.
- [ ] `ADMIN_EMAIL`/`ADMIN_PASSWORD` documented defaults (`ringsaathi@gmail.com` / `ring@123`) are public in `api/.env.example`; the seeded superuser uses them when unset. Set both in every real deployment.
- [ ] Boolean naming is mixed (`ENABLE_*` for 8 variables, `*_ENABLED` for 2). Not renamed: it would break existing deployments.
- [ ] The stale backup `api/.env.bak-before-tunnel` still holds old credentials; delete it when no longer needed (not deleted by me).

## Business workspaces, CRM and billing UI (2026-11-05, see architecture/13-business-workspaces.md)

- [ ] **Set `BILLING_TEST_MODE_ENABLED=false` (the default) in production.** The code also refuses when `ENVIRONMENT=production`; check the production environment really says so. Optional: `BILLING_TEST_MAX_GRANT_MINOR`, `BILLING_TEST_DAILY_CAP_MINOR`.
- [ ] **Open the new pages in a browser and walk them once** (businesses, gym, real estate, billing, billing test, subscription, support). They are covered by unit, API and database tests, not by a browser run.
- [ ] Run the workspace migration (`c7d4e1a9b3f6`, then `d8e2f5b1c7a3`, `e9a3c6d2b8f4`) on a copy of production first and read the `workspace_reconciliation` report: agents, numbers and documents that could not be assigned to one business stay unassigned and are shown as such. Take a backup first.
- [ ] Assign agents, phone numbers and knowledge documents to their businesses on `/businesses/[id]` for every organization that has more than one business; until then they are unassigned.
- [ ] Support tickets have no attachments (screenshots). Add upload with size and type limits and malware scanning before offering it.
- [ ] Real estate documents are records (name, type, reference), not uploaded files.
- [ ] Knowledge page: add All / Active / Processing / Failed / Archived sections; agent creation wizard does not show the business choice (it follows the sidebar business); numbers page has no assign control.
- [ ] A phone number shows as "connected" when it is routed to an agent in Ringent; it is not checked with the telephony provider.
- [ ] Member-level business assignment has an API (`/businesses/{id}/members`) but no screen yet.
- [ ] Gym and estate figures use the IST business day; confirm that is right for every customer before selling outside India.

## Gym simulation fixes (2026-11-05, run ids gymsim-final and gymsim-fix; tests in api/tests/gym_sim/)

Fixed and covered by tests: membership detail no longer shows payment amounts to roles without `crm.payments.view`; `/workflow/{id}/runs` (list, detail, flag, create) refuses an agent of another business (404); support tickets are visible only to their author and to `billing.view` roles (owner/admin), replies follow the same rule; deleting a customer needs the new `crm.contacts.delete` (owner, admin, manager; it was always a soft delete, payments and history stay); usage spend (`current-period`, `daily-breakdown`, run report) needs `billing.view`, the run list keeps durations but hides charges; lead to member conversion `POST /crm/gym/members/{id}/convert` (same contact, idempotent, no payment implied, audited); six agent CRM operations (`business_info`, `freeze_status`, `my_appointments`, `reschedule_appointment`, `cancel_appointment`, `log_complaint`); business opening hours and holidays are set on the business (`PATCH /businesses/{id}` with `hours`, `holidays`); a business clock (`api/services/clock.py`) so tests replay a month without touching the host clock; `scripts/gym_sim_cleanup.py` (dry run first).

- [ ] **Caller identity is still only the full name on the record** (`membership_status`, `freeze_status`, `my_appointments`, reschedule, cancel). A matching phone number alone is not enough, but a name is guessable. Add a second factor before real members use it (an OTP to the number on file, or a member code).
- [ ] **No Trainer role.** A trainer-like staff member sees no members and cannot open the member behind their own appointment; three strict xfail tests in `test_w4_security.py` document this. Needs a decision: a trainer role with "my members" scope.
- [ ] Staff roles (and so trainers) cannot raise a support ticket (`agents.view` is missing).
- [ ] **Knowledge base abstention is weak**: for a fact no document holds, the agent still receives 4 unrelated passages marked "weak". Add a similarity floor and test it with a live model.
- [ ] The business clock is used by gym attendance, expiry, freezes and the agent's date answers; other places still read the host time (reminders, campaigns, billing periods). Convert them when they are simulated.
- [ ] Hours and holidays have no screen yet (API only), and the agent wizard does not offer the six new operations by default; they appear in the CRM tool settings list.
- [ ] Not verified in a browser: the Register-as-member dialog and role-based page visibility. Real Plivo and Razorpay calls were not made.
- [ ] Simulation leftovers: organizations and users from the `gymsim-*` runs still exist in `test_db`; remove one run at a time with `ENVIRONMENT=test PYTHONPATH=. python scripts/gym_sim_cleanup.py <run id>` (dry run) and add `--confirm <run id>`.

## Caller identity, RAG relevance, opening hours, business clock, browser roles (2026-11-05)

Done and tested: private agent operations (membership, freeze days, own appointments, reschedule, cancel) now need a one-time code sent to the member's registered mobile and checked by the backend (`api/services/crm/verification.py`, table `crm_member_verifications`, migration `f1a7c3e9d2b4`; codes from `secrets`, stored as HMAC, 5 min, single use, 5 tries, 3 sends per call 30 s apart, proof bound to the call and contact for 30 min); a calibrated per-passage relevance bar for MiniLM (cosine 0.45 or 40% of the words); opening hours and holidays screen on the business page (`GET/PUT /businesses/{id}/hours`, shifts, closures over several days, overlap checks), the agent reads the same settings; the business clock now also drives plan periods and the renewal sweep, a campaign's calling window, campaign retries and claims, and overdue follow-ups.

- [ ] **No production OTP sender.** `OTP_SENDER=test` works only outside production. Until an SMS provider is wired (India needs a DLT-registered sender and template, e.g. Plivo or MSG91), the agent answers "verification unavailable" and shares nothing private. Pick the provider, register the template, implement the sender in `verification.py`.
- [ ] RAG relevance bar is a trade-off measured on 48 questions: 33/40 answerable keep the answer, 5/40 now abstain, 7/8 unanswerable abstain (was 2/8). Re-measure on real customer documents and calls; consider a cross-encoder re-ranker if abstention or recall is not good enough. Grounded answer correctness with a live model was NOT measured (DeepSeek spend).
- [ ] Virtual time does not travel to background workers (ARQ, campaign orchestrator processes); only the current task sees it. There is no reminder scheduler in the product yet.
- [ ] Browser checks used a local seeded organization (`scripts/seed_browser_roles.py`, provider ids `gymsim-browser-*` in the dev database). Remove it with the cleanup script when no longer needed. Mobile width was not checked (the window could not be resized).
- [ ] The viewer's "no access" message shows raw permission names (`crm.contacts.view`), and its "Try again" button cannot help. Reword it.
- [ ] Test database holds 37 simulation runs (1,880 organizations, 8,549 users, 11,183 rows); dry run in `scripts/gym_sim_cleanup.py`. Nothing was deleted.

## Pilot readiness (2026-11-05; backup /Users/jai/Desktop/ringent-backups/20261105-1831)

Done and tested: `trainer` role (assigned members = gym profile trainer or booked with them; manages own sessions; no money, billing or settings; email, address, emergency contacts and custom fields hidden); every member may raise support tickets (each sees their own); Plivo SMS sender for caller verification with DLT fields, retries on 5xx/network only, fail-closed, audited (`crm.caller_verification_*`), code never logged; wallet reservation (each running call holds `BILLING_CALL_RESERVE_MINUTES` x managed rate) and each call's maximum length cut to what the wallet can pay (`call_budget_seconds`); small tenants are searched exactly by the vector search, and the search settings now run inside a transaction (they were silently dropped before).

- [ ] **Live SMS**: set `OTP_SENDER=plivo` and the five `OTP_SMS_*` values from a DLT-registered header and template, then send one code to a team phone. Only mocked so far. Confirm the Plivo parameter names `dlt_entity_id` / `dlt_template_id` against Plivo's current docs.
- [ ] **Staging**: `PYTHONPATH=. python scripts/staging_checks.py` (Razorpay test order: PASS on 2026-11-05; webhook secret empty; Plivo needs `PLIVO_STAGING_AUTH_ID`/`TOKEN`). Then walk the manual list it prints (inbound, outbound, transfer, recording, failed call, browser checkout, webhook, refund).
- [ ] **Vector index**: rebuild `ix_kb_chunks_embedding_ivfflat` after the first real load of documents (`REINDEX INDEX ...`); an index built on an empty table gives wrong neighbours. Tenants under `KB_EXACT_SEARCH_MAX_CHUNKS` (20,000) are searched exactly and are not affected.
- [ ] RAG held-out set: an unanswerable question about another business ("Rival gym ka monthly plan") retrieves our own monthly-plan passage as STRONG; 3/20 answerable held-out questions abstain (Hinglish with low word overlap). Groundedness with a live model not measured.
- [ ] Wallet: a call may run up to 15 s past its budget (speech grace in the call monitor), so a balance can end a few paise below zero. Reservation does not cover calls started on different servers within the same instant (no lock across processes).
- [ ] Trainer UI: no dedicated "my schedule" page; trainers use Appointments and Members (both scoped).

