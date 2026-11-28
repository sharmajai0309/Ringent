# 06. Security architecture

Scope: how Ringent protects tenants, calls, credentials and its own infrastructure. What is **implemented and tested** is
separated from what is **not verified against a real carrier** (no real-carrier validation of the hardening has been run;
the plan is `STAGING_VALIDATION.md`).

## 1. Trust boundaries

```mermaid
flowchart LR
    subgraph Untrusted["Untrusted"]
        Browser["Browser users"]
        Public["Public widget visitors"]
        Carrier["Carriers and PBX"]
        Net["Internet"]
    end
    subgraph Edge["Edge (operator-controlled)"]
        Proxy["Reverse proxy<br/>TLS, rate limits, redacted logs"]
    end
    subgraph Core["Trusted core"]
        API["API workers"]
        Worker["ARQ workers"]
        PG[("PostgreSQL")]
        RD[("Redis")]
        S3[("Object storage")]
    end
    subgraph Third["Third parties (called out to)"]
        Prov["Model providers, integrations,<br/>customer webhook targets"]
    end
    Browser -->|session or API key| Proxy
    Public -->|embed token| Proxy
    Carrier -->|signed or token-bound callbacks,<br/>media token| Proxy
    Net --> Proxy
    Proxy --> API
    API --> PG
    API --> RD
    API --> S3
    Worker --> PG
    API -->|deadlines, redacted logs| Prov
    Worker -->|SSRF-checked URLs| Prov
```

Every arrow from an untrusted actor has its own authentication; the frontend is never the security boundary.

## 2. Identity and sessions

| Mechanism | Where | Notes |
|---|---|---|
| Local accounts (password, JWT session) | `api/services/auth/depends.py`, `account.py` | Signing key `OSS_JWT_SECRET`; the app refuses a weak key in reachable deployments |
| Google and GitHub sign-in | `api/routes/oauth.py`, `services/auth/oauth.py` | Needs real OAuth apps (not verified live) |
| Stack Auth (optional) | `services/auth/stack_auth.py` | Sign-in only. Roles come from `organization_users` on every provider: whoever first brings a team is owner, others start as viewer. Team routes are off in this mode, so roles there can only be changed in the database (limitation) |
| API keys (`X-API-Key`) | `api_keys` table | Only a hash is stored (`key_hash`), plus a display prefix |
| Two-factor and session listing | `services/auth/mfa.py`, Settings > Security | |
| Sign-in abuse protection | `services/security/rate_limit.py`, nginx `ringent_auth` zone, `captcha.py` | Per-IP limits; invite links rate-limited like sign-in |
| Browser session | Next route handler sets an HTTP cookie; a 401 signs the user out | Cookie options in `ui/src/lib/auth/cookies.ts` |

## 3. Authorization

Roles: **owner, admin** (all permissions), **developer**, **supervisor**, **viewer**; an admin can assign developer, supervisor
and viewer; only the owner manages admins (`api/services/auth/permissions.py`).

| Permission | Developer | Supervisor | Viewer |
|---|:--:|:--:|:--:|
| agents.view, calls.view, campaigns.view, team.view | yes | yes | yes |
| agents.edit | yes | | |
| agents.test (place a test call, text chat) | yes | yes | |
| tools.manage, models.manage, api_keys.manage | yes | | |
| telephony.view | yes | yes | |
| campaigns.manage, compliance.manage, billing.view | | yes | |
| telephony.manage, settings.manage, billing.manage, team.manage, audit.view | owner and admin only | | |

Enforcement is server-side: `router_guard` in `api/routes/main.py` assigns each router a read and a write permission (writes to
workflows need `agents.edit`, runs and text chat need `agents.test`), with per-route overrides. The UI hides controls the user
cannot use (for example Delete and Restore without `agents.edit`) as a convenience only.

## 4. Tenant isolation

1. Every tenant-owned table has `organization_id`; DB client methods take it explicitly and filter in SQL.
2. A client-supplied foreign key is loaded under the caller's organization before it is stored.
3. Carrier and public callbacks derive the organization from stored routing data after a verified signature or token, never from
   the request body. Example: a transfer callback goes transfer → run → agent → organization, and the signature is checked with
   that organization's own credentials.
4. Object-storage keys are organization-prefixed and checked before signing URLs or processing documents.
5. Retrieval (knowledge base) filters by organization and embedding model.

## 5. Telephony security

### 5.1 Tokens and where they travel

| Token | Form | Lifetime | Bound to | Carried in | Verified |
|---|---|---|---|---|---|
| Media socket | `<expiry>.<HMAC>` over `ws1:{workflow}:{org}:{run}:{expiry}` | `TELEPHONY_WS_TOKEN_TTL_SECONDS`, default 300 s (30 to 3600) | One run | URL path segment (`?token=` for Asterisk) | Before any database read; then the run is claimed once (`initialized` → `running`) so it is single-use across workers |
| Telnyx events | `<expiry>.<HMAC>` over `telnyx-events2:{run}:{expiry}` | 2 hours | One run | `?token=` of the events URL | Before any database read, then the Ed25519 signature (300 s window) |
| Transfer callback (Cloudonix) | `<expiry>.<HMAC>` over `transfer-callback1:{provider}:{transfer}:{expiry}` | 10 minutes | One provider and one transfer | `?token=` of the callback URL | First thing the route does |
| Embed token | Random, stored in `embed_tokens`, can be deactivated | Until deactivated | One agent | Widget URL | Per request |
| Invite token | Random, stored, expiring | Expiry | One invitation | Link path | Per request, rate-limited |

All HMAC tokens use `TELEPHONY_WS_TOKEN_SECRET` with different message prefixes, so one cannot stand in for another; rotating the
secret invalidates all of them. A reachable deployment cannot start without a strong secret and enforcement.

### 5.2 Carrier callback verification

| Provider | Inbound webhook | Transfer callback | Status |
|---|---|---|---|
| Plivo | V3 signature (URL + sorted params + nonce, HMAC-SHA256, Base64) | Same signature | Compared with the published algorithm and SDK logic; not run with a real request |
| Twilio | `X-Twilio-Signature` over URL and form | Same; callback `CallSid` must be the destination leg | Signature URL depends on `FORWARDED_ALLOW_IPS`; not run live |
| Telnyx | Ed25519 over `timestamp|raw body`; key from the organization's configuration, never from the request | Ed25519, signed payload must carry the transfer's `client_state` (or recorded leg id); one-time commands claimed | Whether Telnyx echoes `client_state` is unconfirmed |
| Cloudonix | `X-CX-APIKey` compared in constant time with the stored bearer token; missing or wrong is refused | Transfer-bound token; event built from stored state | Whether Cloudonix keeps the query string and sends that key is unconfirmed |
| Vonage, Exotel, Vobiz | Provider code | Provider code | Not exercised live |

Common rules: authenticate before reading state or sending any provider command; answer an unauthenticated or unknown request with the
same neutral response; publish one outcome per transfer (first wins); never trust a status, leg id or organization id from the body.

### 5.3 Duplicate and replayed callbacks

A valid signature proves who sent a request, not that it is new. Carriers retry, so: inbound webhooks are deduplicated by the durable
claim; transfer outcomes are first-wins; one-time provider commands use an atomic Redis claim kept after failure (at most once);
Twilio and Plivo signatures contain no timestamp, so replay is bounded by the 5-minute transfer record and the first-wins rule;
Telnyx adds a 300 s timestamp window.

### 5.4 Reverse-proxy trust

Carrier signatures cover the public https URL, so the app rebuilds it from `X-Forwarded-Proto` and `Host`. uvicorn believes those
headers only from addresses in `FORWARDED_ALLOW_IPS`. Production configs must name the proxy: the Hostinger compose file and the
Helm chart refuse to start or render without it and refuse `*`; the default compose file trusts loopback and private ranges
only. If a pod or port were reachable by anything else, a client could influence the URL the signatures are checked against.

## 6. Data protection

| Asset | Protection |
|---|---|
| Provider, tool, model and webhook-header credentials, flow node secrets, agent model overrides | Encrypted by the column types before reaching the database (`api/db/encrypted_json.py`, NaCl SecretBox); a changed value or missing key raises instead of returning data. Flows and settings encrypt only their named secret fields, so the graph stays plain JSON. Inbound routing finds an account id through a keyed hash, across known keys. Masked on read, for MCP clients too; masked values preserved on save. **Not encrypted:** headers typed into an HTTP tool (`tools.definition`) |
| Encryption keys | One dedicated `DATA_ENCRYPTION_KEY`, at least 32 characters, not the JWT secret; a reachable deployment refuses to start without it. Each value names its key. Reads also accept `DATA_ENCRYPTION_KEYS_PREVIOUS` and `OSS_JWT_SECRET`, the old local fallback, so setting or rotating the key breaks nothing. **Rotate:** back up, set the new key, put the old one in `DATA_ENCRYPTION_KEYS_PREVIOUS`, restart, run `scripts/encrypt_credentials.py`, then `--verify`, then empty the previous list. Two-factor secrets move with them. Key loss loses the data: back it up apart from the database |
| Secrets in deployment files | By reference only (compose `${VAR}`, Helm Secret); tests reject literal secrets |
| Recordings and transcripts | Object storage with organization-prefixed keys and short-lived presigned URLs |
| Passwords | Hashed (local accounts) |
| Deleted agents | Restorable for the retention period, then removed with call history and stored files |
| Logs | Phone numbers masked to the last two digits; query-string secrets (token, api_key, signatures, credentials, passwords) masked; httpx request logging off; media tokens redacted in app and nginx access logs; nginx error log at `crit` on credential routes; Cloudonix and Telnyx logs carry no payloads or session tokens |
| Metrics | Off by default; per-process endpoint needs `X-Ringent-Devops-Secret`; 404 through the public proxy |
| Browser | `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy` set by `SecurityHeadersMiddleware`; CORS never `*` with credentials; the public embed has its own CORS middleware |

## 7. Outbound requests

Every customer-configured URL is refused if it reaches anything not public, under one policy in every deployment mode
(`api/utils/url_security.py`): loopback, private, link-local and metadata addresses, IPv4 wrapped in IPv6, other schemes. A private host
someone runs on purpose (local model, PBX, self-hosted tool) needs an exact entry in `OUTBOUND_URL_ALLOWED_HOSTS`, set by the operator. The
deployment's own `MANAGED_EMBEDDINGS_URL` is the only other exception.

| Outbound path | Check | Connection fixed to the checked address |
|---|---|---|
| HTTP tools, transfer resolver, pre-call fetch, webhooks, LeadSquared, MCP | `guarded_transport`, every request and redirect | Yes |
| OpenAI-compatible model clients at a customer URL, embeddings | Same, via `_pin_customer_endpoint` | Yes. Requests to the vendors' own hosts are not guarded |
| ARI REST, VICIdial, MiniMax (aiohttp) | `GuardedConnector`, every connection and redirect, no DNS cache | Yes |
| ARI WebSocket | `pinned_websocket_target`, on each connect | Yes |
| Deepgram, ElevenLabs, Hugging Face STT (their client opens the connection) | Host must be the vendor's or listed | No, so limited to vendor hosts |

The model chooses only the parameters a tool declares (`custom_tool._validated_llm_arguments`): the owner's preset values
win, undeclared names are dropped, types are checked. A function not offered in the current step is refused. What comes back
is cut to 8,000 characters with secret-named fields redacted (`tool_safety.py`), and argument values are not logged at INFO.
A write to an outside system is recorded in `external_operations` first (`api/services/external_operations.py`, scope: organization, run, operation). This is
**at-most-once, not exactly-once**: bookings, HTTP writes, MCP tools not marked read-only, and post-call CRM, WhatsApp and email. A repeat gets the stored result. No answer
(timeout, 5xx, cancelled, worker died) stays uncertain and is not sent again in that run; the agent is told to say the team will confirm. A certain failure may be retried. HTTP
tools also send `Idempotency-Key`, which gives idempotent retry only on servers that honour it.

Audit entries say what happened: router-level entries are written after the handler, with `outcome` (`succeeded`, `rejected`, `failed`), and `credential.`, `tool.`
and `knowledge.change_not_applied` record writes that did not go through.

## 8. Threat model (STRIDE, abridged)

| Threat | Example | Control | Residual |
|---|---|---|---|
| Spoofing | Forged carrier callback ends a live call | Signatures or transfer-bound tokens, checked first; first-outcome-wins | Real-carrier behaviour unverified; Cloudonix relies on a URL token |
| Spoofing | Someone connects a media socket for another call | Expiring run-bound token, single-use claim | Token travels in a URL; redacted in our logs, visible in carrier logs |
| Tampering | Edited webhook body | Signature over the raw body (Telnyx) or the parameters (Twilio, Plivo) | |
| Repudiation | Who deleted an agent or changed a role | Audit events for sign-ins, roles, keys, settings | Agent delete and restore are not in the audit log yet (proposal) |
| Information disclosure | Tenant A reads tenant B's data | Org-scoped queries, ownership checks on keys | An omitted org filter is a defect; rule enforced by review and tests |
| Information disclosure | Secrets in logs | Redaction, no payload logging, quiet httpx | A secret in a query parameter with an unlisted name is still logged by code that logs a full URL |
| Denial of service | Webhook floods, concurrent-call exhaustion | Per-org slots and rate, nginx limits, deadlines on every provider call | Pipecat queues are unbounded; no load test at production scale |
| Denial of service | Slow provider ties up resources | Deadlines, one session pool per loop, timeouts classified as unknown outcome | |
| Elevation of privilege | Viewer deletes an agent | Server-side `agents.edit` on the route; UI hides the button | |
| SSRF | Customer tool, webhook or MCP URL targets an internal address, directly, by redirect or by DNS change | Every hop checked and pinned | Deepgram and ElevenLabs sockets are limited to vendor hosts, not pinned |

## 9. Open security items (details in PRODUCTION_CHECKLIST.md)

- Real-carrier validation of every signature and token path.
- Telnyx `client_state` echo and Cloudonix query-string and API-key assumptions.
- Audit-log entries for agent deletion and restore.
- Helm gives every backend pod the whole Secret; narrowing it was not done.
- Media tokens in URLs remain visible to carriers and any intermediary proxy by protocol design.
