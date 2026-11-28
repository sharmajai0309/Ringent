"""Set up logging before importing anything else"""

import sentry_sdk

from api.constants import (
    CORS_ALLOWED_ORIGINS,
    DEPLOYMENT_MODE,
    ENABLE_TELEMETRY,
    OSS_JWT_SECRET,
    SENTRY_DSN,
)
from api.logging_config import ENVIRONMENT, setup_logging

# Set up logging and get the listener for cleanup
setup_logging()


if SENTRY_DSN and (
    DEPLOYMENT_MODE != "oss" or (DEPLOYMENT_MODE == "oss" and ENABLE_TELEMETRY)
):
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        send_default_pii=True,
        environment=ENVIRONMENT,
    )
    print(f"Sentry initialized in environment: {ENVIRONMENT}")


import asyncio
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
from pipecat.audio.vad.silero import preload_silero_session
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.constants import (
    DB_POOL_WARM_CONNECTIONS,
    REDIS_URL,
    TELEPHONY_WS_TOKEN_ENFORCE,
    TELEPHONY_WS_TOKEN_SECRET,
)
from api.db import db_client, pool_instrumentation
from api.mcp_server import mcp
from api.routes.main import router as main_router
from api.services.auth.admin_bootstrap import ensure_default_admin_exists
from api.services.http_client import close_shared_session
from api.services.pipecat.tracing_config import (
    handle_langfuse_sync,
    load_all_org_langfuse_credentials,
)
from api.services.pipecat.tts_cache.runtime import close_speech_cache
from api.services.telephony.ws_auth import require_telephony_ws_auth
from api.services.worker_sync.manager import (
    WorkerSyncManager,
    set_worker_sync_manager,
)
from api.services.worker_sync.protocol import WorkerSyncEventType
from api.tasks.arq import get_arq_redis
from api.utils.auth import require_strong_session_secret
from api.utils.background_tasks import cancel_all
from api.utils.tunnel import TunnelURLProvider

API_PREFIX = "/api/v1"

mcp_app = mcp.http_app(path="/", stateless_http=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp_app.lifespan(app):
        # Seed a default superuser (ADMIN_EMAIL/ADMIN_PASSWORD) if none exists.
        await ensure_default_admin_exists()

        # warmup arq pool
        await get_arq_redis()

        # Resolve the cloudflared tunnel URL in the background so the first
        # /health request doesn't wait on it.
        TunnelURLProvider.warm_up()
        pool_instrumentation.log_pool(db_client.engine)
        await pool_instrumentation.warm(db_client.engine, DB_POOL_WARM_CONNECTIONS)

        # Load the Silero VAD session once, off the event loop, so no call pays
        # for it. A failure here is not fatal: the first call retries and raises.
        try:
            await asyncio.to_thread(preload_silero_session)
        except Exception:  # noqa: BLE001 - never block startup on the warm-up
            logger.exception("Silero VAD preload failed; calls will retry on first use")

        # Pre-register all org-specific Langfuse exporters so they're ready
        # before any pipeline runs, without per-call DB lookups.
        await load_all_org_langfuse_credentials()

        # Start cross-worker sync manager so config changes propagate to all workers
        sync_manager = WorkerSyncManager(REDIS_URL)
        sync_manager.register(
            WorkerSyncEventType.LANGFUSE_CREDENTIALS, handle_langfuse_sync
        )
        await sync_manager.start()
        set_worker_sync_manager(sync_manager)

        from api.services.observability import loop_exceptions, loop_lag, metrics
        from api.services.observability.call_events import (
            delivery as call_event_delivery,
        )

        call_event_delivery.start()

        # Event-loop lag gauge — per-pod saturation signal read off
        # /health/active-calls during autoscaling load tests.
        metrics.start()
        loop_lag.start()
        # Routes exceptions that escape tasks and timer callbacks; demotes one
        # known aioice teardown race and leaves everything else at ERROR.
        loop_exceptions.install()

        try:
            yield  # Run app
        finally:
            logger.info("Starting graceful shutdown...")
            # Fire-and-forget work (analytics events, cache warm-ups) must stop before
            # the shared HTTP session it may use is closed below.
            try:
                await asyncio.wait_for(cancel_all(), timeout=5)
            except Exception as error:  # noqa: BLE001 - shutdown must continue
                logger.warning(
                    "Background tasks did not stop cleanly: {}", type(error).__name__
                )
            await call_event_delivery.shutdown()
            try:
                await sync_manager.stop()
            finally:
                try:
                    await close_speech_cache()
                finally:
                    try:
                        await close_shared_session()
                    finally:
                        await loop_lag.stop()
                        metrics.stop()


app = FastAPI(
    title="Ringent API",
    description="API for the Ringent app",
    version="1.0.0",
    openapi_url=f"{API_PREFIX}/openapi.json",
    lifespan=lifespan,
    servers=[
        {"url": "https://app.ringent.in", "description": "Production"},
        {"url": "http://localhost:8000", "description": "Local development"},
    ],
)


@app.exception_handler(StarletteHTTPException)
async def _provider_errors_as_424(request: Request, exc: StarletteHTTPException):
    """Send a provider's failure (raised as 502/504) to the client as 424.

    Routes raise 502 when a telephony or model provider rejects a request
    (bad credentials, number not on the account). Cloudflare and other proxies
    replace any 502/504 from the origin with their own error page, so the
    user never saw why. 424 Failed Dependency keeps the detail visible.
    """
    if exc.status_code in (502, 504):
        exc = StarletteHTTPException(
            status_code=424, detail=exc.detail, headers=exc.headers
        )
    return await http_exception_handler(request, exc)


# Configure CORS.
# OSS is typically deployed with UI and API behind a single reverse proxy
# (same-origin, so CORS does not apply). Keep it permissive without
# credentials — wildcard + credentials is rejected by browsers and unsafe.
# SaaS deployments must set CORS_ALLOWED_ORIGINS to an explicit allowlist.
if DEPLOYMENT_MODE == "oss":
    cors_origins: list[str] = ["*"]
    cors_allow_credentials = False
else:
    if not CORS_ALLOWED_ORIGINS:
        raise RuntimeError(
            "CORS_ALLOWED_ORIGINS must be set to an explicit origin allowlist "
            "when DEPLOYMENT_MODE != 'oss'"
        )
    if "*" in CORS_ALLOWED_ORIGINS:
        raise RuntimeError(
            "CORS_ALLOWED_ORIGINS cannot contain '*' with credentialed requests"
        )
    cors_origins = CORS_ALLOWED_ORIGINS
    cors_allow_credentials = True

require_strong_session_secret(DEPLOYMENT_MODE, ENVIRONMENT, OSS_JWT_SECRET)
require_telephony_ws_auth(
    DEPLOYMENT_MODE,
    ENVIRONMENT,
    TELEPHONY_WS_TOKEN_SECRET,
    TELEPHONY_WS_TOKEN_ENFORCE,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _add_public_embed_cors_middleware() -> None:
    from api.routes.public_embed import PublicEmbedCORSMiddleware

    app.add_middleware(PublicEmbedCORSMiddleware, api_prefix=API_PREFIX)


_add_public_embed_cors_middleware()

from api.services.security.headers import SecurityHeadersMiddleware  # noqa: E402

app.add_middleware(SecurityHeadersMiddleware)

api_router = APIRouter()

# include subrouters here
api_router.include_router(main_router)

# main router with api prefix
app.include_router(api_router, prefix=API_PREFIX)

# Mount the MCP server — agents reach it at /api/v1/mcp over Streamable HTTP,
# authenticating with the same X-API-Key header used by the REST API.
# Mounted under /api/v1 so existing reverse-proxy rules (nginx etc.) route it
# without any extra configuration.
app.mount(f"{API_PREFIX}/mcp", mcp_app)
