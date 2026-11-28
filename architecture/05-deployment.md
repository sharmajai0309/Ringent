# 05. Deployment architecture

Sources: `docker-compose.yaml`, `docker-compose-local.yaml`, `deploy/hostinger/`, `deploy/helm/ringent/`,
`deploy/templates/nginx.remote.conf.template`, `deploy/local/gateway.conf`, `scripts/`.

## 1. Topologies

| Topology | Files | Use |
|---|---|---|
| **Local development** | `docker-compose-local.yaml` (Postgres, Redis, MinIO), `./start.sh`, `scripts/start_services_dev.sh`, `npm run dev` | One developer machine. `./start.sh` starts the containers, migrations, backend and a UI build on port 3100 |
| **Single host, Docker Compose** | `docker-compose.yaml` + `deploy/templates/nginx.remote.conf.template`, installers `scripts/setup_remote.sh`, `scripts/start_docker.sh` | A VPS with its own TLS (nginx), coturn for browser media, optional Cloudflare tunnel |
| **Managed host behind Traefik** | `deploy/hostinger/docker-compose.yaml` (+ `docker-compose.traefik.yaml`) | Hostinger-style VPS where Traefik terminates TLS; only coturn publishes ports; production mode fixed |
| **Kubernetes** | `deploy/helm/ringent/` with `examples/values-*.yaml` (single-node, k3s, managed, AWS) | Scaled, multi-replica, autoscaled |

## 2. Single-host topology (Docker Compose)

```mermaid
flowchart TB
    Internet(("Internet"))
    subgraph Host["Host"]
        NG["nginx :80 :443<br/>TLS, WebSocket upgrade,<br/>rate limits, redacted logs"]
        TURN["coturn :3478 :5349<br/>TURN for browsers"]
        CF["cloudflared<br/>(optional tunnel)"]
        subgraph Net["app-network (Docker bridge)"]
            UI["ui :3010"]
            API["api :8000..<br/>uvicorn workers + ARQ +<br/>ARI + orchestrator (one container)"]
            INIT["ringent-init<br/>migrations, runs first"]
            PG[("postgres")]
            RD[("redis")]
            MN[("minio")]
        end
    end
    Internet --> NG
    Internet --> TURN
    Internet -.-> CF
    NG --> UI
    NG --> API
    NG -->|/voice-audio/| MN
    CF --> API
    INIT --> PG
    API --> PG
    API --> RD
    API --> MN
    UI --> API
```

- `api` runs several processes from `scripts/start_services_docker.sh`: `FASTAPI_WORKERS` uvicorn workers on
  consecutive ports starting at 8000 (nginx balances them with `least_conn`), `ARQ_WORKERS` ARQ workers, the campaign
  orchestrator and, if enabled, the ARI manager (`ENABLE_ARI_MANAGER`, `ENABLE_CAMPAIGN_ORCHESTRATOR`).
- Database, Redis and MinIO are bound to `127.0.0.1` on the host; the API and UI ports are bound to loopback unless
  `API_BIND` or `UI_BIND` is set.
- The API container trusts `X-Forwarded-*` only from the ranges in `FORWARDED_ALLOW_IPS` (default: loopback and private
  ranges, never `*`), because carriers sign the public https URL and the app rebuilds it from those headers.

### nginx behaviour that is part of the design

| Concern | Rule |
|---|---|
| TLS | Port 80 redirects to 443 except the ACME challenge path |
| Long-lived sockets | `/api/v1/` proxies with HTTP/1.1, `Upgrade`, 3600 s read and send timeouts, buffering off |
| Failover | `proxy_next_upstream error timeout 502 503 504` across the worker upstreams |
| Abuse limits | `/api/v1/auth/` and invite links: 30 requests/min per IP, burst 20; a connection limit zone |
| Metrics | `/api/v1/metrics` answers 404 from outside; scrape workers directly from inside the network |
| Credential routes | Media socket, Telnyx events, Twilio transfer audio, Cloudonix transfer callback, invite links, public embed, signaling and agent-stream paths log errors at `crit` only (nginx prints the raw request line otherwise); the access log masks tokens and adds `rt= upstream= upstream_status= upstream_time=` |

## 3. Kubernetes topology (Helm)

```mermaid
flowchart TB
    Users(("Users, carriers"))
    subgraph K["Cluster"]
        ING["Ingress or Gateway API<br/>(exposure.mode)"]
        subgraph Apps["Deployments"]
            WEB["web (API)<br/>replicas, HPA or KEDA,<br/>PDB, preStop drain"]
            UIX["ui<br/>HPA, PDB"]
            WRK["arq-worker<br/>HPA"]
            ARIM["ari-manager<br/>1 replica"]
            ORCH["campaign-orchestrator<br/>1 replica"]
            TURNX["coturn"]
        end
        MIG["migrate-job<br/>post-install / pre-upgrade hook"]
        subgraph Dep["Dependencies (mode switch)"]
            PGX[("PostgreSQL<br/>internal or external")]
            RDX[("Redis<br/>internal or external")]
            S3X[("MinIO, external MinIO or S3")]
        end
        CM["ConfigMap (non-secret settings)<br/>Secret (credentials)"]
    end
    Users --> ING --> WEB
    ING --> UIX
    WEB --> PGX
    WEB --> RDX
    WEB --> S3X
    WRK --> PGX
    WRK --> RDX
    ORCH --> RDX
    ARIM --> RDX
    MIG --> PGX
    CM -.-> WEB
    CM -.-> WRK
    CM -.-> ARIM
    CM -.-> ORCH
```

- `envFrom` delivers the ConfigMap and Secret to every backend pod; container `env` entries override them (for example
  `FORWARDED_ALLOW_IPS`, `WEB_PORT`, drain timings).
- **Web autoscaling** has two modes: CPU/memory HPA, or KEDA on `/health/autoscale-metric`
  (`desiredPods = ceil((fleet_active_calls + bufferCalls) / callsPerPod)`; `callsPerPod` defaults to a placeholder of 2 and
  must come from a load test). Scale-down is call-safe only through the preStop drain (`scripts/drain_web.sh`,
  `web.preStopSleepSeconds`, `drainMaxWaitSeconds`, `terminationGracePeriodSeconds`; the chart refuses an inconsistent set).
- The ARI manager and the campaign orchestrator are single instances by design.
- **The chart refuses to render** without `secrets.ossJwtSecret`, a database URL when `database.mode=external`, a Redis URL when
  `redis.mode=external`, a non-empty `web.forwardedAllowIps` without `*`, a devops secret when metrics or KEDA are enabled, and
  `config.telephonyWsTokenEnforce=true` (schema constant).

## 4. Process map and ports

| Process | Port | Exposed | Notes |
|---|---|---|---|
| UI (Next.js) | 3010 (container); 3100 with `start.sh`; 3000 with `npm run dev` | Through the proxy | |
| API uvicorn workers | 8000, 8001, ... (`UVICORN_BASE_PORT`) | Through the proxy; each worker has its own metrics | Metrics are per process |
| ARQ workers | none | no | Redis only |
| Orchestrator, ARI manager | none | no | ARI connects out to Asterisk |
| PostgreSQL | 5432 | loopback or internal | |
| Redis | 6379 (password) | loopback or internal | |
| MinIO | 9000 API, 9001 console | loopback, plus nginx path `/voice-audio/` | |
| coturn | 3478 udp/tcp, 5349, relay range | public | Needed for browser calls across NAT |
| cloudflared | 2000 metrics | outbound tunnel | Gives local installs a public https URL |

## 5. Configuration and secrets

Settings are read once at import (`api/constants.py`); invalid values stop the process rather than silently disabling a limit.
The complete list is `docs/developer/environment-variables.mdx`. The ones that decide whether a deployment is safe:

| Setting | Required when | Purpose |
|---|---|---|
| `OSS_JWT_SECRET` | always (strong value outside local OSS) | Local session signing |
| `TELEPHONY_WS_TOKEN_SECRET` | any reachable deployment (`ENVIRONMENT=production` or `DEPLOYMENT_MODE` not `oss`) | Media, Telnyx-events and transfer-callback tokens; the app refuses to start without it |
| `TELEPHONY_WS_TOKEN_ENFORCE` | must stay `true` there | Reject connections without a valid token |
| `DATA_ENCRYPTION_KEY` | always outside a local OSS run; the API refuses to start without it | Encrypts stored credentials and two-factor secrets. Back up apart from the database |
| `DATABASE_URL`, `REDIS_URL` | always | Backing stores |
| `BACKEND_API_ENDPOINT` | when carriers must reach you | The public https base URL carriers call and are told to dial back |
| `FORWARDED_ALLOW_IPS` / `web.forwardedAllowIps` | required in Hostinger compose and Helm | The proxy addresses trusted for `X-Forwarded-*` |
| `ENABLE_PROMETHEUS_METRICS` + `RINGENT_DEVOPS_SECRET` | to expose metrics (secret at least 32 characters) | Per-process metrics behind a header secret |
| `PROVIDER_HTTP_*`, `DB_POOL_*`, `INBOUND_*` | optional | Deadlines, pool sizes, claim lease |
| `DELETED_AGENT_RETENTION_DAYS` | optional (default 30) | Restore window for deleted agents |
| `TURN_SECRET`, `TURN_HOST` | browser voice across NAT | coturn credentials |

Secrets are passed by reference (compose `${VAR}`, Helm Secret or `existingSecret`), never written into files; tests assert it.

## 6. Start-up order and readiness

1. Dependencies healthy (Postgres, Redis, MinIO).
2. Migrations (`ringent-init` in compose, `migrate-job` in Helm, `run_migrate.sh` locally).
3. API workers start; they validate security settings, preload the VAD model, warm the pool (optional) and then serve.
4. ARQ workers, orchestrator and ARI manager start.

Health: `GET /api/v1/health` (liveness and basic config), `GET /api/v1/health/active-calls` (this worker's live calls and loop lag,
devops secret), `GET /api/v1/health/autoscale-metric` (fleet-wide active calls for KEDA). `scripts/staging_preflight.py` checks a
configured environment (mode, token settings, effective settings, database limits and migration head, Redis, public URL) before any call.

## 7. Database connection budget

Every API worker, ARQ worker, the orchestrator and the ARI manager holds its own pool of up to `DB_POOL_SIZE + DB_MAX_OVERFLOW` connections.

```
max connections ≈ (uvicorn workers × web replicas + ARQ workers × worker replicas + 2) × (DB_POOL_SIZE + DB_MAX_OVERFLOW)
```

The `+ 2` is the ARI manager and the orchestrator. Compare the result at the **maximum** autoscaled replica counts with the database's
`max_connections` minus `superuser_reserved_connections` (the preflight script does the arithmetic and reads the real limit).
The production database's limit is **unknown** and must be read from it, not assumed. With the code defaults a single-worker
stack needs about 60 connections; three workers of each kind exceed PostgreSQL's default.

## 8. Upgrade and rollback

- Upgrade: run migrations first, then roll the web pods; the drain hook keeps live calls until they end or the grace period passes.
- Old Telnyx events URLs (no expiry) and Cloudonix transfers that were ringing during an upgrade lose their callbacks: upgrade when idle.
- Rollback of code is safe against the current schema (all recent migrations are additive). A migration downgrade drops what the migration added
  (the claims table with its duplicate-webhook protection, or the `archived_at` column and with it the restore dates of deleted agents).
- Zero-downtime behaviour of a rolling update with live calls has **not** been exercised.
