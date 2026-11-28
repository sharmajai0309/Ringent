# Staging validation runbook (Phase 8B)

Nothing in this file has been run against a real carrier. Every result below is
**NOT RUN** until someone with an authorized staging environment fills it in. A local
test, a mock, an XML assertion or a local HTTP server is not a result here.

## 0. Gate: do not start without all of these

- [ ] A staging environment that is explicitly not production, with its own database, Redis and credentials.
- [ ] Staging carrier accounts or sub-accounts (one per provider tested) and a test budget someone approved.
- [ ] Approved test numbers: one inbound number per provider, one or two caller phones, one transfer destination. Never a customer number.
- [ ] A person who can answer, speak, interrupt and listen on the caller phone (audio can only be judged by ears).
- [ ] The public HTTPS URL the carriers will call, with a certificate they accept.

If any box is empty, stop. Do not simulate a result.

## 1. Preflight (read-only, no calls)

```
set -a; . api/.env; set +a            # the STAGING api environment
python scripts/staging_preflight.py --api-url https://<staging-host> \
    --web-replicas N --arq-replicas N --max-web-replicas N --max-arq-replicas N
```

It prints PASS / FAIL / WARN / UNKNOWN per check and never a secret. Fix every FAIL before
a call; read every UNKNOWN as "not established". It checks: not the local OSS mode; media
token secret strong and enforced; lifetime in range; metrics on only with a long secret; the
effective `PROVIDER_HTTP_*`, `DB_POOL_*`, `INBOUND_*` values (invalid ones stop the
process); database reachable, `max_connections` read from the real database, the
worst-case connection budget (every uvicorn and ARQ worker, the ARI manager and the
orchestrator, at the replica counts you state); migration head applied and
`inbound_call_claims` present; Redis reachable; and, with `--api-url`, that `/api/v1/health`
answers, `/api/v1/metrics` is refused from outside, and four synthetic unauthenticated POSTs
to the transfer and events routes are refused. It cannot see nginx: run `nginx -t` in the
proxy container, confirm the access log shows `[REDACTED]` for a media URL, and confirm the
error log is readable only by operators.

Also check, by hand, that the API and the ARI manager (if used) receive the same
`TELEPHONY_WS_TOKEN_SECRET` (compare a hash of the value on each, never print it).
Take the baseline with the shipped defaults: do not change pool sizes or timeouts first.

## 2. What to record for every call (no secrets)

Safe correlation: the Ringent `workflow_run_id`, the carrier call id (last 4 characters in
notes), UTC timestamps. Never record tokens, signed URLs, full numbers, raw webhook bodies
or transcripts. Observation points:

- Runs and claims: `select count(*) from workflow_runs where ...` for the call; `select state, attempts, workflow_run_id from inbound_call_claims where provider=... and external_call_id=...` (expect one row per call).
- Concurrency slot: Redis key `concurrent_calls:<organization_id>` (value rises by one at answer, falls at hangup); watch it with `redis-cli`, do not scan the keyspace.
- Transfer state: `transfer:context:<id>`, `transfer:result:<id>`, `transfer:step:<id>:*` (Redis, 5 min TTL).
- Latency and reliability: the metrics in `docs/developer/observability.mdx` (scrape each worker from inside the network). State each timer's own start and stop; do not call an audio-write event "the caller heard it".
- Logs: grep the application, nginx access and nginx error logs for the media token, the carrier call id, and `token=` after every call.

## 3. Provider integration checklists (from the source)

### Plivo (inbound first: the one controlled call)

How it is built: answer URL on the Plivo Application; signature `X-Plivo-Signature-V3`
with `X-Plivo-Signature-V3-Nonce`, HMAC-SHA256 over the request URL + sorted POST params +
nonce with the account auth token (`PlivoProvider.verify_webhook_signature`); the URL is
`str(request.url)`, so the scheme and host come from `X-Forwarded-*` and are trusted only
from peers in `FORWARDED_ALLOW_IPS` (compose and Helm set `*`, which is acceptable only
while the API port is reachable from the proxy alone: `API_BIND` defaults to loopback).
Answer XML is `<Stream bidirectional="true" keepCallAlive="true" contentType="audio/x-mulaw;rate=8000">` with
the media URL `wss://<host>/api/v1/telephony/ws/<workflow>/<org>/<run>/<expiry>.<hmac>`.

Steps, in order; stop at the first failure and diagnose before a second call:

1. The genuine webhook reaches the public URL (nginx access log line, status 200).
2. Signature valid with the right account/sub-account token. If invalid: compare the URL Plivo signed (console) with the URL the app rebuilt (log its scheme/host/path, never the params); suspect proxy trust first.
3. Exactly one `workflow_runs` row and one `inbound_call_claims` row (`state` reaches `run_created`).
4. `concurrent_calls:<org>` rises by exactly one.
5. The XML contains the media URL with a token.
6. Plivo connects to that URL: nginx logs the upgrade; the application log shows the run claimed once; the token is not altered (a rewritten path or dropped segment shows as a 4401 close).
7. Negative, from a test client you control (not the carrier): an invalid token and an expired token are refused (4401) and change no state.
8. Caller speaks: STT receives audio (metrics for the STT stage move).
9. The assistant answers; **the tester hears it**. Record yes/no and what was heard in words, not a transcript.
10. Caller interrupts mid-sentence: bot audio stops. Record how long it kept playing (by ear or recording); the interruption metric measures only the server side.
11. Hang up from each side in separate calls: slot released, run completed, usage recorded once.
12. Logs and metric labels carry no token, number or key.

Unmeasured boundary to state in the result: the time between the server writing audio to the
socket and the phone playing it.

### Twilio (transfer)

`X-Twilio-Signature` over `str(request.url)` and the form (`TwilioProvider.verify_inbound_signature`).
The transfer's `StatusCallback` is `<public>/api/v1/telephony/transfer-result/<transfer_id>`
(no query string; with introduction audio it is `.../twilio/transfer-status/<id>` instead).
Record the exact URL Twilio shows in its debugger and the URL the app computed (scheme, host, path).
Cases: destination answers; destination fails (busy or no answer). Check: 200 and not 401;
`CallSid` is the destination leg's; the first outcome wins (a second callback changes nothing);
what Twilio does after a non-2xx (record, do not assume).

### Telnyx (transfer)

Ed25519 over `<timestamp>|<raw body>` with the configuration's `webhook_public_key`, 300 s
window. The dial sets `webhook_url=<public>/api/v1/telephony/telnyx/transfer-result/<id>`
and `client_state` (base64 of `ringent-transfer:<id>`). The call events use
`<public>/api/v1/telephony/telnyx/events/<run>?token=<expiry>.<hmac>`.
**Questions only a real transfer answers:** does `client_state` come back, unchanged, in the
`call.answered` and `call.hangup` payloads of the destination leg? Is the `call_control_id`
in `call.answered` the one the dial returned, or a new one? (The code accepts either the
echoed `client_state` or the recorded leg id; if neither matches, the answer is refused and the
transfer times out: that is the failure to look for.) Also: does the events URL's query
string reach the app? Record the exact `status` of every delivery, whether Telnyx retries a 404,
and that exactly one conference is created (Telnyx conference list) and one caller hangup is sent.

### Cloudonix (transfer)

The destination is dialed with `callback=<public>/api/v1/telephony/cloudonix/transfer-result/<id>?token=<expiry>.<hmac>`,
and the same URL is the CXML `statusCallback` of the conference. **The key test:** does Cloudonix
keep `?token=` when it calls both? Look for `Cloudonix transfer-result rejected: missing or
invalid capability token` in the application log (and a 404 in the nginx access log) right
after the destination answers or fails.
- If the token arrives: answer and failure both publish one event; a repeated callback publishes nothing more; the caller is moved once.
- If it is missing or altered: **do not disable the check.** Record the exact observation, stop the transfer tests, and use the fallback in `PRODUCTION_CHECKLIST.md` (token in the path, plus the nginx masks).
- Also record which body fields arrive (`StatusCallbackEvent`, `status`, `CallSid`, `Session`); the route depends on the first two.
`X-CX-APIKey` is documented for the voice-application request only; it is not used here.

### Not validated

Vonage, Exotel, Vobiz and Asterisk ARI have **not** been exercised against a real carrier or
PBX in this work and must not be labelled validated. Each needs its own provider-specific run.

## 4. Duplicate-delivery tests (approved staging calls only)

Per provider, find the supported way to get a redelivery (the carrier's console "resend",
a deliberately slow first response that triggers the carrier's retry, or a failover URL).
Do not assume one provider's retry rules for another, and do not replay anything at
production. For each: no second `workflow_runs` row, no second slot, no second conference or
hangup, the carrier's exact response recorded, and whether it retries, honours
`Retry-After`, uses a failover URL or drops the callback. Negative tests (unsigned or edited
requests) are synthetic requests you send yourself to staging routes for a transfer id that is
not live; never to a live call's URL.

## 5. Results (fill in; leave NOT RUN until observed)

| Check | Result | Evidence (safe ids, time) |
|---|---|---|
| Preflight, staging | NOT RUN | |
| Plivo inbound, steps 1-12 | NOT RUN | |
| Plivo duplicate webhook | NOT RUN | |
| Twilio transfer: answer / failure / duplicate | NOT RUN | |
| Telnyx transfer: `client_state` echoed, leg id, one conference, one hangup | NOT RUN | |
| Cloudonix transfer: token preserved by both callbacks | NOT RUN | |
| Latency baseline (metrics, 20+ calls, default settings) | NOT RUN | |
| Vonage / Exotel / Vobiz / ARI | NOT RUN | |

A passing staging run does not show zero-downtime deployment, production readiness, or the
production database's `max_connections`.
