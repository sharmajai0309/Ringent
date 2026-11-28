{{/*
Common helpers.
*/}}

{{- define "ringent.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "ringent.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "ringent.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "ringent.labels" -}}
helm.sh/chart: {{ include "ringent.chart" . }}
{{ include "ringent.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "ringent.selectorLabels" -}}
app.kubernetes.io/name: {{ include "ringent.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "ringent.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "ringent.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Component-specific names.
*/}}
{{- define "ringent.web.fullname" -}}{{ include "ringent.fullname" . }}-web{{- end }}
{{- define "ringent.arqWorker.fullname" -}}{{ include "ringent.fullname" . }}-arq-worker{{- end }}
{{- define "ringent.ariManager.fullname" -}}{{ include "ringent.fullname" . }}-ari-manager{{- end }}
{{- define "ringent.campaignOrchestrator.fullname" -}}{{ include "ringent.fullname" . }}-campaign-orchestrator{{- end }}
{{- define "ringent.ui.fullname" -}}{{ include "ringent.fullname" . }}-ui{{- end }}
{{- define "ringent.coturn.fullname" -}}{{ include "ringent.fullname" . }}-coturn{{- end }}
{{- define "ringent.migrate.fullname" -}}{{ include "ringent.fullname" . }}-migrate{{- end }}

{{- define "ringent.configMapName" -}}{{ include "ringent.fullname" . }}-config{{- end }}
{{- define "ringent.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{- .Values.secrets.existingSecret -}}
{{- else -}}
{{- include "ringent.fullname" . }}-secret
{{- end -}}
{{- end }}

{{/*
Image reference.
*/}}
{{- define "ringent.image" -}}
{{- $registry := .Values.image.registry | default "docker.io" -}}
{{- printf "%s/%s:%s" $registry .Values.image.repository .Values.image.tag -}}
{{- end }}

{{- define "ringent.ui.image" -}}
{{- $registry := .Values.ui.image.registry | default "docker.io" -}}
{{- printf "%s/%s:%s" $registry .Values.ui.image.repository .Values.ui.image.tag -}}
{{- end }}

{{- define "ringent.coturn.image" -}}
{{- $registry := .Values.coturn.image.registry | default "docker.io" -}}
{{- printf "%s/%s:%s" $registry .Values.coturn.image.repository .Values.coturn.image.tag -}}
{{- end }}

{{/*
Subchart enabling — flips top-level chart-dependency `enabled` flags from mode.
Called from each template via `include "ringent.deps.resolved" .` (no-op output).
*/}}
{{- define "ringent.deps.resolved" -}}
{{- /* compute whether internal deps are enabled */ -}}
{{- end }}

{{/*
In-cluster service references for internal deps.
*/}}
{{- define "ringent.postgresHost" -}}{{ .Release.Name }}-postgresql{{- end }}
{{- define "ringent.redisHost" -}}{{ .Release.Name }}-redisinternal-master{{- end }}
{{- define "ringent.minioHost" -}}{{ .Release.Name }}-minio{{- end }}

{{/*
Resolved passwords for the bundled internal deps.
Precedence: explicit value in values.yaml wins; else reuse the value already
stored in the Secret (so `helm upgrade` does NOT rotate the password and desync a
running datastore); else generate a fresh one. `lookup` returns empty during
`helm template` (no cluster), so dry renders get a throwaway random value — fine.
Each is materialized in exactly one place (the dep's Secret); every other
reference is a secretKeyRef, so the generated value is stable within a render.
*/}}
{{- define "ringent.postgresPassword" -}}
{{- if .Values.postgresql.auth.password -}}
{{- .Values.postgresql.auth.password -}}
{{- else -}}
{{- $s := lookup "v1" "Secret" .Release.Namespace (printf "%s-postgresql" .Release.Name) -}}
{{- if and $s $s.data (index $s.data "password") -}}
{{- index $s.data "password" | b64dec -}}
{{- else -}}
{{- randAlphaNum 24 -}}
{{- end -}}
{{- end -}}
{{- end }}

{{- define "ringent.redisPassword" -}}
{{- if .Values.redisinternal.auth.password -}}
{{- .Values.redisinternal.auth.password -}}
{{- else -}}
{{- $s := lookup "v1" "Secret" .Release.Namespace (printf "%s-redisinternal" .Release.Name) -}}
{{- if and $s $s.data (index $s.data "redis-password") -}}
{{- index $s.data "redis-password" | b64dec -}}
{{- else -}}
{{- randAlphaNum 24 -}}
{{- end -}}
{{- end -}}
{{- end }}

{{- define "ringent.minioRootPassword" -}}
{{- if .Values.minio.auth.rootPassword -}}
{{- .Values.minio.auth.rootPassword -}}
{{- else -}}
{{- $s := lookup "v1" "Secret" .Release.Namespace (printf "%s-minio" .Release.Name) -}}
{{- if and $s $s.data (index $s.data "root-password") -}}
{{- index $s.data "root-password" | b64dec -}}
{{- else -}}
{{- randAlphaNum 24 -}}
{{- end -}}
{{- end -}}
{{- end }}

{{/*
Default DATABASE_URL when database.mode=internal.
The bundled Postgres (templates/internal-postgres.yaml) stores the app-user
password in the <release>-postgresql Secret under key `password`; ringent.dbEnv
projects it into $(POSTGRES_PASSWORD), which this URL interpolates at runtime.
Auth username/database default to `ringent` (see values.postgresql.auth).
*/}}
{{- define "ringent.databaseUrl" -}}
{{- if eq .Values.database.mode "internal" -}}
postgresql+asyncpg://{{ .Values.postgresql.auth.username }}:$(POSTGRES_PASSWORD)@{{ include "ringent.postgresHost" . }}:5432/{{ .Values.postgresql.auth.database }}
{{- else -}}
$(DATABASE_URL)
{{- end -}}
{{- end }}

{{- define "ringent.redisUrl" -}}
{{- if eq .Values.redis.mode "internal" -}}
redis://:$(REDIS_PASSWORD)@{{ include "ringent.redisHost" . }}:6379
{{- else -}}
$(REDIS_URL)
{{- end -}}
{{- end }}

{{/*
Database / Redis connection env for backend workloads (web, arq, singletons,
migrate).

ORDER IS LOAD-BEARING. POSTGRES_PASSWORD / REDIS_PASSWORD are declared BEFORE
DATABASE_URL / REDIS_URL because Kubernetes only expands a $(VAR) reference to
an env var defined *earlier* in the same container's env list — a forward
reference is left as the literal string "$(VAR)". DATABASE_URL / REDIS_URL
embed $(POSTGRES_PASSWORD) / $(REDIS_PASSWORD) (see ringent.databaseUrl /
ringent.redisUrl), so the password vars must come first or the composed URLs
ship with a literal "$(POSTGRES_PASSWORD)" as the password.
*/}}
{{- define "ringent.dbEnv" -}}
{{- if eq .Values.database.mode "internal" }}
- name: POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Release.Name }}-postgresql
      key: password
{{- end }}
{{- if eq .Values.redis.mode "internal" }}
- name: REDIS_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Release.Name }}-redisinternal
      key: redis-password
{{- end }}
- name: DATABASE_URL
  value: {{ include "ringent.databaseUrl" . | quote }}
- name: REDIS_URL
  value: {{ include "ringent.redisUrl" . | quote }}
{{- if eq .Values.storage.mode "internalMinio" }}
{{- /* Internal MinIO creds come from the <release>-minio secret, the same
       source the MinIO server uses (no ordering constraint — no composition). */}}
- name: MINIO_ACCESS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Release.Name }}-minio
      key: root-user
- name: MINIO_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Release.Name }}-minio
      key: root-password
{{- end }}
{{- end }}

{{/*
Common env block for backend workloads (web, arq, singletons, migrate).
References the ConfigMap + Secret via envFrom. DATABASE_URL and REDIS_URL
are added inline because they may need composition from subchart secrets.
*/}}
{{- define "ringent.backendEnvFrom" -}}
- configMapRef:
    name: {{ include "ringent.configMapName" . }}
- secretRef:
    name: {{ include "ringent.secretName" . }}
{{- end }}

{{/*
Per-component database pool override. Takes that component's `dbPool` map; renders
nothing for a null field, so the shared ConfigMap value (config.dbPool) applies. A
container's `env` wins over `envFrom`, which is what makes this an override.
*/}}
{{- define "ringent.dbPoolEnv" -}}
{{- with . }}
{{- if not (kindIs "invalid" .size) }}
- name: DB_POOL_SIZE
  value: {{ .size | int | quote }}
{{- end }}
{{- if not (kindIs "invalid" .maxOverflow) }}
- name: DB_MAX_OVERFLOW
  value: {{ .maxOverflow | int | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Peers uvicorn believes X-Forwarded-* from. The chart refuses to render without an
explicit value, and refuses a wildcard: provider webhook signatures are checked against
the URL rebuilt from those headers.
*/}}
{{- define "ringent.forwardedAllowIps" -}}
{{- $value := trim (toString .Values.web.forwardedAllowIps) -}}
{{- if not $value -}}
{{- fail "web.forwardedAllowIps is required: set the CIDR of your ingress controller / pod network (for example 10.42.0.0/16). It is not guessed, and \"*\" is refused." -}}
{{- end -}}
{{- if contains "*" $value -}}
{{- fail "web.forwardedAllowIps must not contain \"*\": a client could then set the URL that provider signatures are verified against. Use the ingress/pod network CIDR." -}}
{{- end -}}
{{- $value -}}
{{- end -}}
