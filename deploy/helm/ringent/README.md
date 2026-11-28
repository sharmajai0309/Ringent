# Ringent Helm chart

Deploys Ringent on Kubernetes with decomposed backend workloads (web,
ARQ workers, telephony singleton, campaign singleton), Next.js UI, and
coturn for WebRTC media relay. Implements the architecture defined in
`HELM_DEPLOYMENT_PLAN.md` at the repo root.

## Status

v1, alpha. Validated with `helm lint` and `helm template`. Not yet
exercised against a live cluster.

## Quick start

```bash
cd deploy/helm/ringent

# Install with defaults (all internal deps, Gateway API exposure).
# The bundled Postgres/Redis/MinIO are in-chart manifests (official Postgres and
# Redis images, ringent's MinIO build) — no `helm dependency` / subchart pull step
# needed.
helm install ringent . \
  --set secrets.ossJwtSecret="$(openssl rand -hex 32)" \
  --set secrets.dataEncryptionKey="$(openssl rand -hex 32)" \
  --set secrets.turnSecret="$(openssl rand -hex 32)" \
  --set exposure.gatewayApi.gatewayClassName=istio
```

See `examples/values-single-node.yaml`, `examples/values-managed.yaml`,
and `examples/values-aws.yaml` for topology-specific overrides.

## Architecture summary

| Workload                     | Replicas    | Strategy        | Notes |
|------------------------------|-------------|-----------------|-------|
| `ringent-web`                 | 2 (HPA opt) | RollingUpdate   | Long-lived WS, graceful drain |
| `ringent-arq-worker`          | 1 (HPA opt) | RollingUpdate   | Stateless |
| `ringent-ari-manager`         | **1 fixed** | **Recreate**    | Telephony singleton |
| `ringent-campaign-orchestrator` | **1 fixed** | **Recreate**  | Campaign singleton (in-memory locks) |
| `ringent-ui`                  | 2 (HPA opt) | RollingUpdate   | Next.js SSR |
| `ringent-coturn`              | 1           | Recreate        | LoadBalancer Service, port-pinned |

HTTP traffic: Gateway API (default) or Ingress (fallback).
TURN traffic: dedicated L4 Service of type `LoadBalancer`.

## Decisions log

These are choices the chart made where `HELM_DEPLOYMENT_PLAN.md` was
silent. Each is exposed in `values.yaml` for operator override.

- **terminationGracePeriodSeconds for web: 1260s.** Covers a full-length
  (20-minute) call so scale-down / rolling updates drain instead of cutting
  it; tune to your call-length distribution.
- **preStop active-call drain (scripts/drain_web.sh).** Waits
  `preStopSleepSeconds` (15s) for the gateway to stop dispatching new
  connections, then polls /api/v1/health/active-calls and holds SIGTERM until
  the count hits 0 or `drainMaxWaitSeconds` (1200s). Falls back to a fixed
  sleep when the devops secret is unset.
- **Liveness probes on singletons: `exec` (`pgrep`).** No HTTP endpoint
  exists on ari-manager / campaign-orchestrator; process-alive check is
  the simplest correct signal.
- **HPA on web / workers / ui: CPU(/memory), disabled by default.**
  Templates exist for all three tiers (`web-hpa.yaml`,
  `arq-worker-hpa.yaml`, `ui-hpa.yaml`) but every `autoscaling.<tier>`
  block ships `enabled: false` — flip on per tier with a knowing eye.
  CPU/memory is a poor signal for the WS-heavy web tier and a coarse
  one for the IO-bound ARQ workers (plan: queue-depth / active-call
  scaling, see TODOs); it is a reasonable signal for the Next.js UI.
- **Singleton replica counts: hard-coded.** No `replicaCount` knob
  exposed on ari-manager / campaign-orchestrator. Prevents accidental
  `kubectl scale` corrupting in-memory dedup state.
- **MinIO browser exposure: shared host, path prefix `/voice-audio/`.**
  Mirrors current nginx behavior. Operators wanting a separate
  hostname can override by editing `httproute-minio.yaml` or
  `ingress.yaml` post-install.
- **NetworkPolicy: not in v1.** TODO below.
- **ServiceMonitor: still not shipped.** Metrics can be switched on and scraped (see
  "Metrics" below), but a Prometheus Operator `ServiceMonitor`/`PodMonitor` was not added:
  the endpoint needs a custom `X-Ringent-Devops-Secret` header, and whether those CRDs can
  send an arbitrary header could not be confirmed (a search found only an old thread saying
  they cannot). Check `kubectl explain servicemonitor.spec.endpoints` on your operator
  version before relying on one.
- **TURN TLS (turns://): not in v1.** Original docker-compose exposed
  port 5349 but never wired certs. Chart scopes v1 to plain TURN.

## Metrics

Off by default. To turn them on set `web.metrics.enabled=true` **and** `secrets.devopsSecret`
(or the `RINGENT_DEVOPS_SECRET` key in `secrets.existingSecret`); the chart refuses to render
the first without the second. Only the web pods serve `GET /api/v1/metrics`, and the endpoint
answers only to a request carrying that secret in the `X-Ringent-Devops-Secret` header.

Metrics are kept per pod, so Prometheus must scrape **every web pod**, never the Service
(which would answer from a different pod each time). Something like this in the Prometheus
configuration, with the secret mounted as a file:

```yaml
scrape_configs:
  - job_name: ringent
    metrics_path: /api/v1/metrics
    http_headers:
      X-Ringent-Devops-Secret:
        files: [/etc/prometheus/secrets/ringent_devops_secret]
    kubernetes_sd_configs:
      - role: pod
        namespaces: { names: [ringent] }          # the release namespace
    relabel_configs:
      - source_labels: [__meta_kubernetes_pod_label_app_kubernetes_io_component]
        regex: web
        action: keep
      - source_labels: [__meta_kubernetes_pod_container_port_number]
        regex: "8000"                             # web.port
        action: keep
```

`http_headers` needs Prometheus 2.55 or newer. Nothing here changes the Ingress or Gateway
routes: `/api/v1/` still forwards to the web pods, so `/api/v1/metrics` is reachable from
outside **with the secret**. The bundled nginx configs answer 404 for that path; with an
ingress controller, block it there if you do not want it reachable at all (for the nginx
ingress controller, a `location = /api/v1/metrics { return 404; }` snippet).

## Database connections

Every web pod, ARQ worker pod, the ARI manager and the campaign orchestrator opens its own
pool. The most connections a release can hold is

    (web.replicaCount + workers.replicaCount + 1 + 1) x (size + maxOverflow)

Defaults are `size=5`, `maxOverflow=10` (15 per pod). Two web pods, one worker and the two
singletons is 5 x 15 = 75, and autoscaling raises the replica counts. Keep the total under the
database's `max_connections` with room for the migration job and anything else that connects.
Set `config.dbPool.*` for all components, or `web.dbPool`, `workers.dbPool`, `ariManager.dbPool`
and `campaignOrchestrator.dbPool` (`size`, `maxOverflow`) to give one component a different
size; leave them `null` to inherit. The defaults are unchanged from before the settings
existed: no value here is a measured recommendation.

Worked from the example values files (15 per pod, every pod using its full pool; real use is
lower, and PostgreSQL's default `max_connections` is 100, of which 97 are usable):

| Example | Steady-state maximum | With autoscaling at its maximum |
|---|---|---|
| `values-single-node.yaml` | 75 | 225 (web 2 to 12) |
| `values-aws.yaml` | 90 | 225 (web 3 to 12) |
| `values-k3s-prod.yaml` | 30 | 150 (web and ARQ 1 to 5) |
| `values-managed.yaml` | 105 | 240 (web 3 to 12) |

The bundled PostgreSQL sets no `max_connections` of its own. For a managed database the limit
depends on the instance and **was not looked up**; confirm it before choosing a pool size or
turning on autoscaling.

## `/tmp` audit (review fix #6)

Resolved. End-of-call artifacts (recordings, transcript) are uploaded to
object storage directly from the web process
(`api/services/workflow_run_artifacts.py`) before the ARQ completion job
is enqueued; the job carries only the workflow run id. No file handoff
crosses a pod boundary, so web and arq-worker pods need no shared
volume. The remaining `/tmp` uses (`audio_file_cache.py`,
`knowledge_base_processing.py`) write and read within a single process.

## Open TODOs (deferred from v1)

- **Leader election for singletons.** Adopt Kubernetes lease-based
  leader election so `ari-manager` / `campaign-orchestrator` can run
  HA. Until then, replicas remain hard-coded to 1.
- **Connection-count HPA metric.** Expose active WS sessions per pod
  (Prometheus or KEDA) and replace CPU/memory HPA target.
- **NetworkPolicy.** Add default-deny + explicit egress to Postgres,
  Redis, MinIO/S3, and (for ari-manager) Asterisk.
- **ServiceMonitor / PodMonitor.** Add once the operator version in use is
  confirmed to support a custom request header (or the endpoint accepts one it can
  send).
- **TURN TLS (turns://).** Wire certificate paths through coturn config
  and document the cert-manager pattern.
- **MinIO public route via separate hostname.** Make `/voice-audio/`
  path-prefix the default but allow operators to opt into a dedicated
  hostname.
- **KEDA for ARQ workers.** When a queue-depth or active-calls metric
  is available, switch ARQ from CPU HPA to KEDA-driven scaling. Keep
  `autoscaling.workers.enabled=false` when a KEDA ScaledObject owns the
  Deployment so the chart doesn't render a competing HPA.

## Validation

```bash
cd deploy/helm/ringent

helm lint .
helm template test-release . > /tmp/render-default.yaml
helm template test-release . -f examples/values-single-node.yaml > /tmp/render-single.yaml
helm template test-release . -f examples/values-managed.yaml > /tmp/render-managed.yaml
helm template test-release . -f examples/values-aws.yaml > /tmp/render-aws.yaml
helm template test-release . -f examples/values-k3s-prod.yaml > /tmp/render-k3s.yaml
```

Spot-check expectations:
- `Deployment/<release>-ari-manager` has `replicas: 1` and
  `strategy.type: Recreate`.
- `Deployment/<release>-campaign-orchestrator` has `replicas: 1` and
  `strategy.type: Recreate`.
- `Deployment/<release>-web` has `terminationGracePeriodSeconds: 1260`
  and a `lifecycle.preStop` exec hook running `./scripts/drain_web.sh`.
- Liveness probe on ari-manager / campaign-orchestrator uses `exec`,
  not `httpGet`.

## Layout

```
deploy/helm/ringent/
├── Chart.yaml
├── values.yaml             # heavily commented
├── values.schema.json      # enforces mode enums
├── README.md               # this file
├── examples/
│   ├── values-single-node.yaml
│   ├── values-managed.yaml
│   ├── values-aws.yaml
│   └── values-k3s-prod.yaml
└── templates/
    ├── _helpers.tpl
    ├── NOTES.txt
    ├── serviceaccount.yaml
    ├── configmap.yaml
    ├── secret.yaml
    ├── migrate-job.yaml
    ├── web-deployment.yaml
    ├── web-service.yaml
    ├── web-hpa.yaml
    ├── web-pdb.yaml
    ├── arq-worker-deployment.yaml
    ├── arq-worker-hpa.yaml
    ├── ari-manager-deployment.yaml
    ├── campaign-orchestrator-deployment.yaml
    ├── ui-deployment.yaml
    ├── ui-service.yaml
    ├── ui-hpa.yaml
    ├── ui-pdb.yaml
    ├── coturn-deployment.yaml
    ├── coturn-service.yaml
    ├── coturn-configmap.yaml
    ├── gateway.yaml
    ├── httproute-api.yaml
    ├── httproute-ui.yaml
    ├── httproute-minio.yaml
    └── ingress.yaml
```
