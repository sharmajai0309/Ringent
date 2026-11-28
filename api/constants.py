import os
from pathlib import Path

from api.enums import Environment

ENVIRONMENT = os.getenv("ENVIRONMENT", Environment.LOCAL.value)
# Absolute path to the project root directory (i.e. the directory containing
# the top-level api/ package). Having a single canonical location helps
# when constructing file-system paths elsewhere in the codebase.
APP_ROOT_DIR: Path = Path(__file__).resolve().parent

VOICEMAIL_RECORDING_DURATION = 5.0

# Langfuse Configuration
LANGFUSE_HOST = os.getenv("LANGFUSE_HOST")
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY")
LANGFUSE_PROJECT_ID = os.getenv("LANGFUSE_PROJECT_ID")

# Tracing as a whole is optional, but a half-configured Langfuse silently
# produces dead trace links, so fail loudly at import instead.
if all([LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY]) and not (
    LANGFUSE_PROJECT_ID
):
    raise RuntimeError(
        "LANGFUSE_PROJECT_ID is required when LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY "
        "and LANGFUSE_SECRET_KEY are set. Find it in your Langfuse project URL "
        "(/project/<project_id>/...) or via GET <host>/api/public/projects."
    )

# URLs for deployment
#
# PUBLIC_BASE_URL is the single canonical origin a deployment is reached at
# (scheme + host, e.g. https://203-0-113-10.sslip.io). For a standard single-host
# install it is the only endpoint value an operator sets — the per-subsystem URLs
# below derive from it (and from PUBLIC_HOST for the TURN/ICE host). Each derived
# var can still be set explicitly to override it for a split deployment.
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL") or None
PUBLIC_HOST = os.getenv("PUBLIC_HOST") or None

# The server's own IPv4 address, as the operator supplied it to the setup
# script. Usually identical to PUBLIC_HOST, but kept distinct because it must
# stay a raw IP (coturn's external-ip needs one) while PUBLIC_HOST may be a
# hostname such as an sslip.io name. resolve_ice_filter_policies() classifies
# it to detect a private-LAN or CGNAT deployment (e.g. Tailscale, no public
# IP) and pick ICE candidate filtering accordingly, so an empty value here is
# read as "public deployment" — every consumer of this must be wired through
# docker-compose, or that detection silently misfires.
SERVER_IP = os.getenv("SERVER_IP", "")

# Public URL the backend builds webhook/callback/embed links from. Derives from
# PUBLIC_BASE_URL (public IP / domain), falling back to localhost for local dev.
# When this is a non-public address (localhost or a private/reserved IP) the host
# isn't reachable from the internet, so get_backend_endpoints() resolves a running
# Cloudflare tunnel's URL at runtime instead (see api/utils/common.py).
BACKEND_API_ENDPOINT = (
    os.getenv("BACKEND_API_ENDPOINT") or PUBLIC_BASE_URL or "http://localhost:8000"
)
UI_APP_URL = os.getenv("UI_APP_URL", "http://localhost:3010")

DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]

DEPLOYMENT_MODE = os.getenv("DEPLOYMENT_MODE", "oss")
CORS_ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()
]
AUTH_PROVIDER = os.getenv("AUTH_PROVIDER", "local")
ENABLE_SIGNUP = os.getenv("ENABLE_SIGNUP", "true").lower() == "true"
# "Continue with Google / GitHub" (local auth only). A provider is offered when
# both its client id and secret are set; see api/services/auth/oauth.py.
GOOGLE_OAUTH_CLIENT_ID = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "")
GOOGLE_OAUTH_CLIENT_SECRET = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "")
GITHUB_OAUTH_CLIENT_ID = os.getenv("GITHUB_OAUTH_CLIENT_ID", "")
GITHUB_OAUTH_CLIENT_SECRET = os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "")
# Calls need a verified email on the organization (local auth only). On by
# default for SaaS, where signups are anonymous; off for self-hosted installs,
# which usually have no email delivery configured.
# An empty value (e.g. passed through from an unset .env) means "default".
REQUIRE_EMAIL_VERIFICATION = (
    os.getenv("REQUIRE_EMAIL_VERIFICATION")
    or ("true" if DEPLOYMENT_MODE == "saas" else "false")
).lower() == "true"
# New organizations wait for a superuser to approve them before they can use
# the API or place calls. On by default for SaaS; off for self-hosted installs,
# where the first sign-up would otherwise have nobody to approve it.
REQUIRE_ORGANIZATION_APPROVAL = (
    os.getenv("REQUIRE_ORGANIZATION_APPROVAL")
    or ("true" if DEPLOYMENT_MODE == "saas" else "false")
).lower() == "true"

# Seeds a platform superuser at startup when none exists yet (see
# api/services/auth/admin_bootstrap.py). Defaults to a known account so a
# fresh install always has one; override both in production.
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL") or "ringsaathi@gmail.com"
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD") or "ring@123"

# Transactional email (verification, password reset, team invites).
# EMAIL_PROVIDER: "resend", "smtp", or "log" (writes the email to the API log,
# for local development).
EMAIL_PROVIDER = (os.getenv("EMAIL_PROVIDER") or "log").lower()
EMAIL_FROM = os.getenv("EMAIL_FROM") or "Ringent <no-reply@ringent.in>"
RESEND_API_KEY = os.getenv("RESEND_API_KEY")
SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT") or "587")
SMTP_USERNAME = os.getenv("SMTP_USERNAME")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
SMTP_USE_TLS = (os.getenv("SMTP_USE_TLS") or "true").lower() == "true"
# Stack Auth public client config. These are safe to expose to the browser (the
# publishable client key is public by design, and the project id is non-sensitive),
# and are served to the UI at runtime via /api/v1/health so the frontend no longer
# needs them baked into the bundle at build time.
STACK_AUTH_PROJECT_ID = os.getenv("STACK_AUTH_PROJECT_ID")
STACK_PUBLISHABLE_CLIENT_KEY = os.getenv("STACK_PUBLISHABLE_CLIENT_KEY")
RINGENT_DEVOPS_SECRET = os.getenv("RINGENT_DEVOPS_SECRET") or None
ENABLE_PROMETHEUS_METRICS = (
    os.getenv("ENABLE_PROMETHEUS_METRICS", "false").lower() == "true"
)

# Storage Configuration
ENABLE_AWS_S3 = os.getenv("ENABLE_AWS_S3", "false").lower() == "true"

# MinIO Configuration
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "localhost:9000")
# Full URL (scheme + host) browsers use to reach object storage. Derives from
# PUBLIC_BASE_URL (remote nginx proxies /voice-audio/ to MinIO); set explicitly
# only to point object storage at a separate origin.
MINIO_PUBLIC_ENDPOINT = (
    os.getenv("MINIO_PUBLIC_ENDPOINT") or PUBLIC_BASE_URL or "http://localhost:9000"
)
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "minioadmin")
MINIO_BUCKET = os.getenv("MINIO_BUCKET", "voice-audio")
MINIO_SECURE = os.getenv("MINIO_SECURE", "false").lower() == "true"

# AWS S3 Configuration
S3_BUCKET = os.environ.get("S3_BUCKET")
S3_REGION = os.environ.get("S3_REGION", "us-east-1")
# Optional overrides for S3-compatible backends (e.g. MinIO, rustfs, Ceph).
# S3_ENDPOINT_URL: full URL of a custom S3 endpoint (e.g. "https://s3.example.com").
#   Leave unset to use AWS's default endpoint resolution.
# S3_SIGNATURE_VERSION: botocore signature version used to sign requests and
#   presigned URLs. Defaults to None (botocore's default, currently SigV2 for
#   presigned URLs). Set to "s3v4" for S3-compatible servers that require SigV4.
# S3_ADDRESSING_STYLE: "auto" (default), "path", or "virtual". Many S3-compatible
#   servers and TLS setups require "path".
S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL")
S3_SIGNATURE_VERSION = os.environ.get("S3_SIGNATURE_VERSION")
S3_ADDRESSING_STYLE = os.environ.get("S3_ADDRESSING_STYLE")

# Sentry configuration
SENTRY_DSN = os.getenv("SENTRY_DSN")

# PostHog configuration
POSTHOG_API_KEY = os.getenv("POSTHOG_API_KEY")
POSTHOG_HOST = os.getenv("POSTHOG_HOST", "https://us.i.posthog.com")


ENABLE_ARI_STASIS = os.getenv("ENABLE_ARI_STASIS", "false").lower() == "true"
SERIALIZE_LOG_OUTPUT = os.getenv("SERIALIZE_LOG_OUTPUT", "false").lower() == "true"

# Whether the end-of-call audio recordings (mixed / user / bot tracks) are
# uploaded to object storage. Deployments that must not retain call audio, or
# that simply do not want to pay for the storage, can turn this off. The
# transcript upload and every other artifact are unaffected. Audio is still
# buffered in memory during the call (integrations such as Noveum consume it);
# only the upload and the recording_url / recordings metadata are skipped.
ENABLE_CALL_RECORDING_UPLOAD = (
    os.getenv("ENABLE_CALL_RECORDING_UPLOAD", "true").lower() == "true"
)

# Telephony media WebSocket authentication.
# The carrier/connector dials back the media socket
# /api/v1/telephony/ws/{workflow_id}/{organization_id}/{workflow_run_id}, whose
# id triple is otherwise a guessable bearer capability. When a secret is set,
# providers append a signed, expiring token to that URL as a trailing path segment
# (carriers strip query strings; ARI is the exception and passes ?token=) and the
# handler verifies it before anything else (see api/services/telephony/ws_auth.py).
#   * secret unset            -> feature off, URLs unchanged. Allowed only for a
#                                local OSS run; a reachable deployment (production,
#                                or DEPLOYMENT_MODE other than oss) refuses to start
#   * secret set, enforce on  -> invalid/missing/expired tokens rejected (WS close
#                                4401). This is the default once a secret is set
#   * secret set, enforce off -> tokens verified but only logged. Rollout/dev aid,
#                                never accepted in a reachable deployment
TELEPHONY_WS_TOKEN_SECRET = os.getenv("TELEPHONY_WS_TOKEN_SECRET") or None
TELEPHONY_WS_TOKEN_ENFORCE = (
    os.getenv("TELEPHONY_WS_TOKEN_ENFORCE") or "true"
).lower() == "true"
# How long a minted token stays valid, in seconds. It only has to outlive the time
# between answering the webhook (or placing the call) and the carrier connecting
# the media socket; it is checked once, at connect. Clamped to 30..3600.
TELEPHONY_WS_TOKEN_TTL_SECONDS = max(
    30, min(3600, int(os.getenv("TELEPHONY_WS_TOKEN_TTL_SECONDS") or "300"))
)

# Logging configuration
LOG_FILE_PATH = os.getenv("LOG_FILE_PATH", None)


def _http_setting(name: str, default: float, low: float, high: float, cast=float):
    """Read a provider-HTTP setting; a bad value stops the process, never disables the limit."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = cast(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None
    if not (low <= value <= high):
        raise ValueError(f"{name} must be between {low} and {high}, got {value}")
    return value


# How long a deleted (archived) agent can be restored before the daily cleanup removes it
# for good, together with its call history.
DELETED_AGENT_RETENTION_DAYS = _http_setting(
    "DELETED_AGENT_RETENTION_DAYS", 30, 1, 365, cast=int
)

# How long a deleted knowledge document can be restored before the daily cleanup removes
# its file and passages for good.
DELETED_DOCUMENT_RETENTION_DAYS = _http_setting(
    "DELETED_DOCUMENT_RETENTION_DAYS", 30, 1, 365, cast=int
)

# Outbound provider REST calls (telephony control plane, auth, tunnel lookups).
# Connect covers waiting for a pooled connection plus TCP/TLS setup, so a request
# that fails there was never sent. See api/services/http_client.py for the classes.
PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS = _http_setting(
    "PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS", 3.0, 0.5, 60.0
)
PROVIDER_HTTP_TIMEOUT_SECONDS = _http_setting(
    "PROVIDER_HTTP_TIMEOUT_SECONDS", 10.0, 1.0, 120.0
)
PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS = _http_setting(
    "PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS", 20.0, 1.0, 120.0
)
PROVIDER_HTTP_POOL_LIMIT = _http_setting("PROVIDER_HTTP_POOL_LIMIT", 100, 1, 2000, int)
PROVIDER_HTTP_POOL_LIMIT_PER_HOST = _http_setting(
    "PROVIDER_HTTP_POOL_LIMIT_PER_HOST", 50, 1, 2000, int
)
if PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS > min(
    PROVIDER_HTTP_TIMEOUT_SECONDS, PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS
):
    raise ValueError(
        "PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS must not exceed the total timeouts"
    )


# Database pool, per process. Every API worker, ARQ worker, the ARI manager and the
# campaign orchestrator is its own process with its own pool, so the most
# connections one install can hold open is
#     (api workers + arq workers + ari manager + campaign orchestrator)
#         x (DB_POOL_SIZE + DB_MAX_OVERFLOW)
# and that must stay under PostgreSQL's max_connections (see docs/deployment/scaling).
# The defaults are SQLAlchemy's own, unchanged: nothing has been measured that
# justifies a bigger pool. Invalid values stop the process at start.
DB_POOL_SIZE = _http_setting("DB_POOL_SIZE", 5, 1, 100, int)
DB_MAX_OVERFLOW = _http_setting("DB_MAX_OVERFLOW", 10, 0, 200, int)
DB_POOL_TIMEOUT_SECONDS = _http_setting("DB_POOL_TIMEOUT_SECONDS", 30.0, 1.0, 120.0)
# -1 keeps connections until the server or a failed ping drops them (as before).
DB_POOL_RECYCLE_SECONDS = _http_setting("DB_POOL_RECYCLE_SECONDS", -1, -1, 86400, int)
# Connections the API opens at start so the first calls do not each pay for opening
# one (about 100 ms against 2 ms on a warm connection, measured). 0 keeps the old
# behaviour. Never more than DB_POOL_SIZE; it comes out of the same budget.
DB_POOL_WARM_CONNECTIONS = _http_setting("DB_POOL_WARM_CONNECTIONS", 0, 0, 100, int)
if DB_POOL_WARM_CONNECTIONS > DB_POOL_SIZE:
    raise ValueError("DB_POOL_WARM_CONNECTIONS must not exceed DB_POOL_SIZE")
if DB_POOL_RECYCLE_SECONDS == 0 or 0 < DB_POOL_RECYCLE_SECONDS < 30:
    raise ValueError("DB_POOL_RECYCLE_SECONDS must be -1 or between 30 and 86400")

# Inbound-call idempotency (api/services/telephony/inbound_idempotency.py).
# How long a claim that never produced a run is believed before another delivery
# may take it over, and how long a duplicate waits for a request still working.
INBOUND_CLAIM_LEASE_SECONDS = _http_setting(
    "INBOUND_CLAIM_LEASE_SECONDS", 30.0, 5.0, 600.0
)
INBOUND_DUPLICATE_WAIT_SECONDS = _http_setting(
    "INBOUND_DUPLICATE_WAIT_SECONDS", 3.0, 0.0, 30.0
)

# DEBUG can include call transcripts and generated speech, so it is opt-in.
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

# Log rotation configuration
LOG_ROTATION_SIZE = os.getenv("LOG_ROTATION_SIZE", "100 MB")
LOG_RETENTION = os.getenv("LOG_RETENTION", "7 days")
LOG_COMPRESSION = os.getenv("LOG_COMPRESSION", "gz")
ENABLE_TELEMETRY = os.getenv("ENABLE_TELEMETRY", "false").lower() == "true"


def _get_version() -> str:
    """Read version from pyproject.toml."""
    try:
        import tomllib

        pyproject_path = APP_ROOT_DIR / "pyproject.toml"
        with open(pyproject_path, "rb") as f:
            pyproject = tomllib.load(f)
        return pyproject.get("project", {}).get("version", "dev")
    except Exception:
        return "dev"


# Application version (read from pyproject.toml)
APP_VERSION = _get_version()

# Country code mapping: ISO country code -> international dialing prefix
COUNTRY_CODES = {
    "US": "1",  # United States
    "CA": "1",  # Canada
    "GB": "44",  # United Kingdom
    "IN": "91",  # India
    "AU": "61",  # Australia
    "DE": "49",  # Germany
    "FR": "33",  # France
    "BR": "55",  # Brazil
    "MX": "52",  # Mexico
    "IT": "39",  # Italy
    "ES": "34",  # Spain
    "NL": "31",  # Netherlands
    "SE": "46",  # Sweden
    "NO": "47",  # Norway
    "DK": "45",  # Denmark
    "FI": "358",  # Finland
    "CH": "41",  # Switzerland
    "AT": "43",  # Austria
    "BE": "32",  # Belgium
    "LU": "352",  # Luxembourg
    "IE": "353",  # Ireland
}

# Floor at 1 so a misconfigured env var (0 or negative) can't silently block
# every call in the deployment.
DEFAULT_ORG_CONCURRENCY_LIMIT = max(
    1, int(os.getenv("DEFAULT_ORG_CONCURRENCY_LIMIT", "10"))
)
# Outlast both the dispatcher's 240-second timeout and ARQ's 300-second deadline.
CAMPAIGN_PROCESSING_CLAIM_TIMEOUT_SECONDS = 360

DEFAULT_CAMPAIGN_RETRY_CONFIG = {
    "enabled": True,
    "max_retries": 1,
    "retry_delay_seconds": 120,
    "retry_on_busy": True,
    "retry_on_no_answer": True,
    "retry_on_voicemail": False,
}


# Outbound webhook delivery: bounded retry with exponential backoff.
# Delivery is persisted (see WebhookDeliveryModel) and retried by an ARQ task so a
# transient network error can't permanently drop a final webhook. After
# ``max_attempts`` transient failures the delivery is parked as ``dead_letter``.
DEFAULT_WEBHOOK_DELIVERY_CONFIG = {
    "max_attempts": int(os.getenv("WEBHOOK_DELIVERY_MAX_ATTEMPTS", 5)),
    "base_delay_seconds": int(os.getenv("WEBHOOK_DELIVERY_BASE_DELAY_SECONDS", 30)),
    "max_delay_seconds": int(os.getenv("WEBHOOK_DELIVERY_MAX_DELAY_SECONDS", 600)),
    "timeout_seconds": int(os.getenv("WEBHOOK_DELIVERY_TIMEOUT_SECONDS", 30)),
}

# Text chats have no transport disconnect event, so a periodic worker closes
# sessions that have stopped changing. Workflows can override this default.
MIN_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS = 60
TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS = 1800
TEXT_CHAT_INACTIVITY_SWEEP_INTERVAL_MINUTES = 5
TEXT_CHAT_INACTIVITY_SWEEP_LOOKBACK_SECONDS = 3 * 60 * 60
MAX_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS = (
    TEXT_CHAT_INACTIVITY_SWEEP_LOOKBACK_SECONDS
    - TEXT_CHAT_INACTIVITY_SWEEP_INTERVAL_MINUTES * 60
)
TEXT_CHAT_INACTIVITY_SWEEP_PAGE_SIZE = 500
TEXT_CHAT_INACTIVITY_SWEEP_MAX_PAGES = 10
TEXT_CHAT_INACTIVITY_SWEEP_ENQUEUE_LIMIT = 500


# Circuit breaker defaults for campaign call failure detection
DEFAULT_CIRCUIT_BREAKER_CONFIG = {
    "enabled": True,
    "failure_threshold": 0.5,  # 50% failure rate trips the breaker
    "window_seconds": 120,  # 2-minute sliding window
    "min_calls_in_window": 5,  # Don't trip until at least 5 outcomes
}


# Whether this deployment runs a TURN server (coturn).
ENABLE_COTURN = os.getenv("ENABLE_COTURN", "false").lower() == "true"
TURN_SECRET = os.getenv("TURN_SECRET")
# Host browsers dial for TURN/ICE. Derives from PUBLIC_HOST; set explicitly only
# when the TURN server runs on a separate host from the app.
TURN_HOST = os.getenv("TURN_HOST") or PUBLIC_HOST or "localhost"
TURN_PORT = int(os.getenv("TURN_PORT", "3478"))
TURN_TLS_PORT = int(os.getenv("TURN_TLS_PORT", "5349"))
TURN_CREDENTIAL_TTL = int(os.getenv("TURN_CREDENTIAL_TTL", "86400"))
# Diagnostic flag: when true, strip all non-relay ICE candidates from the
# answer SDP so every media path must traverse the TURN server. Use for
# verifying TURN connectivity end-to-end; expect connection failures if
# TURN is misconfigured or unreachable.
FORCE_TURN_RELAY = os.getenv("FORCE_TURN_RELAY", "false").lower() == "true"

# OSS Email/Password Auth
OSS_JWT_SECRET = os.getenv("OSS_JWT_SECRET", "change-me-in-production")

# Encrypts stored credentials and two-factor secrets. Anything reachable refuses to start
# without a real key; only a local OSS run may still encrypt with OSS_JWT_SECRET. Losing this
# key loses every stored credential, so back it up apart from the database.
DATA_ENCRYPTION_KEY = os.getenv("DATA_ENCRYPTION_KEY") or None
# Old keys, comma separated, still accepted for reading during a rotation. Rows move to the
# current key with scripts/encrypt_credentials.py; after --verify passes, remove them.
DATA_ENCRYPTION_KEYS_PREVIOUS = tuple(
    k.strip()
    for k in os.getenv("DATA_ENCRYPTION_KEYS_PREVIOUS", "").split(",")
    if k.strip()
)
# Rows from before encryption stay readable until scripts/encrypt_credentials.py has run.
ALLOW_PLAINTEXT_CREDENTIAL_READS = (
    os.getenv("ALLOW_PLAINTEXT_CREDENTIAL_READS") or "true"
).lower() == "true"


def require_data_encryption_key(
    key: str | None,
    *,
    deployment_mode: str,
    environment: str | None,
    jwt_secret: str | None = None,
) -> None:
    if not key:
        if deployment_mode == "oss" and environment != "production":
            return
        raise RuntimeError(
            "DATA_ENCRYPTION_KEY must be set outside a local OSS run: it encrypts stored "
            "credentials. Generate one with `openssl rand -hex 32` and back it up apart "
            "from the database."
        )
    # Checked in every mode: a weak key set on purpose is a mistake wherever it is.
    if len(key) < 32 or len(set(key)) < 10:
        raise RuntimeError(
            "DATA_ENCRYPTION_KEY is too weak: use at least 32 random characters. Generate "
            "one with `openssl rand -hex 32`."
        )
    if key == jwt_secret:
        raise RuntimeError(
            "DATA_ENCRYPTION_KEY must not be the same as OSS_JWT_SECRET."
        )


require_data_encryption_key(
    DATA_ENCRYPTION_KEY,
    deployment_mode=DEPLOYMENT_MODE,
    environment=os.getenv("ENVIRONMENT"),
    jwt_secret=OSS_JWT_SECRET,
)

# Hosts a customer's tool, webhook or MCP URL may reach although they are private, for
# a self-hosted service on purpose. Comma separated, "host" or "host:port". Exact match.
OUTBOUND_URL_ALLOWED_HOSTS = frozenset(
    h.strip().lower()
    for h in os.getenv("OUTBOUND_URL_ALLOWED_HOSTS", "").split(",")
    if h.strip()
)
OSS_JWT_EXPIRY_HOURS = int(os.getenv("OSS_JWT_EXPIRY_HOURS", "720"))  # 30 days

TUNER_BASE_URL = os.getenv("TUNER_BASE_URL", "https://api.usetuner.ai")
