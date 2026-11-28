import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from loguru import logger
from pydantic import BaseModel

from api.routes.agent_stream import router as agent_stream_router
from api.routes.audit_log import router as audit_log_router
from api.routes.auth import router as auth_router
from api.routes.billing_webhooks import router as billing_webhooks_router
from api.routes.campaign import router as campaign_router
from api.routes.credentials import router as credentials_router
from api.routes.billing_test import router as billing_test_router
from api.routes.businesses import router as businesses_router
from api.routes.crm import router as crm_router
from api.routes.estate import router as estate_router
from api.routes.gym import router as gym_router
from api.routes.crm_connections import callback_router as crm_oauth_callback_router
from api.routes.crm_connections import router as crm_connections_router
from api.routes.do_not_call import router as do_not_call_router
from api.routes.folder import router as folder_router
from api.routes.knowledge_base import router as knowledge_base_router
from api.routes.node_types import router as node_types_router
from api.routes.oauth import router as oauth_router
from api.routes.onboarding import router as onboarding_router
from api.routes.organization import router as organization_router
from api.routes.organization_usage import router as organization_usage_router
from api.routes.platform_admin import router as platform_admin_router
from api.routes.public_agent import router as public_agent_router
from api.routes.public_download import router as public_download_router
from api.routes.public_embed import router as public_embed_router
from api.routes.public_embed_chat import router as public_embed_chat_router
from api.routes.reports import router as reports_router
from api.routes.s3_signed_url import router as s3_router
from api.routes.subscription import router as subscription_router
from api.routes.superuser import router as superuser_router
from api.routes.support import router as support_router
from api.routes.team import router as team_router
from api.routes.telephony import router as telephony_router
from api.routes.tool import router as tool_router
from api.routes.tts_cache import router as tts_cache_router
from api.routes.turn_credentials import router as turn_credentials_router
from api.routes.user import router as user_router
from api.routes.webrtc_signaling import router as webrtc_signaling_router
from api.routes.workflow import router as workflow_router
from api.routes.workflow_embed import router as workflow_embed_router
from api.routes.workflow_recording import router as workflow_recording_router
from api.routes.workflow_text_chat import router as workflow_text_chat_router
from api.services.auth import oauth
from api.services.auth.permissions import Permission as P
from api.services.auth.permissions import router_guard
from api.services.integrations import all_routers
from api.services.security import audit, captcha, rate_limit

router = APIRouter(
    tags=["main"],
    responses={404: {"description": "Not found"}},
)

# Team-role permissions (api/services/auth/permissions.py). Each guarded
# router maps reads and writes to a permission, with per-route exceptions.
# Routers left unguarded are public (webhooks, embeds), authenticate on their
# own (auth, superuser, signaling), or guard individual routes (telephony,
# user).


def _guarded(target, **guard) -> None:
    router.include_router(target, dependencies=[Depends(router_guard(**guard))])


router.include_router(telephony_router)
router.include_router(superuser_router)
router.include_router(billing_test_router)
# Platform admin: each route names its own platform access (api.services.platform.access).
router.include_router(platform_admin_router)
_guarded(
    workflow_router,
    read=P.AGENTS_VIEW,
    write=P.AGENTS_EDIT,
    rules={
        ("POST", "/workflow/{workflow_id}/validate"): P.AGENTS_VIEW,
        ("POST", "/workflow/{workflow_id}/runs"): P.AGENTS_TEST,
        ("GET", "/workflow/{workflow_id}/runs"): P.CALLS_VIEW,
        ("GET", "/workflow/{workflow_id}/runs/{run_id}"): P.CALLS_VIEW,
        ("GET", "/workflow/{workflow_id}/report"): P.CALLS_VIEW,
    },
)
_guarded(workflow_text_chat_router, read=P.AGENTS_TEST, write=P.AGENTS_TEST)
router.include_router(user_router)
_guarded(campaign_router, read=P.CAMPAIGNS_VIEW, write=P.CAMPAIGNS_MANAGE)
_guarded(
    credentials_router,
    read=P.AGENTS_VIEW,
    write=P.TOOLS_MANAGE,
    audit_failures_as="credential.change_not_applied",
)
_guarded(
    tool_router,
    read=P.AGENTS_VIEW,
    write=P.TOOLS_MANAGE,
    audit_failures_as="tool.change_not_applied",
)


def _organization_change(path: str) -> str:
    if "/telephony-configs" in path:
        return audit.TELEPHONY_CHANGED
    if "/model-configurations" in path:
        return audit.MODELS_CHANGED
    return audit.SETTINGS_CHANGED


_guarded(
    organization_router,
    read=P.AGENTS_VIEW,
    write=P.SETTINGS_MANAGE,
    audit_writes=_organization_change,
    rules={
        ("PUT", "/organizations/model-configurations/v2"): P.MODELS_MANAGE,
        ("POST", "/organizations/model-configurations/v2/migrate"): P.MODELS_MANAGE,
        # Checked in the handler: calling hours alone need compliance.manage.
        ("PUT", "/organizations/preferences"): None,
        ("GET", "/organizations/langfuse-credentials"): P.SETTINGS_MANAGE,
        **{
            ("GET", path): P.TELEPHONY_VIEW
            for path in (
                "/organizations/telephony-configs",
                "/organizations/telephony-configs/{config_id}",
                "/organizations/telephony-configs/{config_id}/trunks",
                "/organizations/telephony-configs/{config_id}/phone-numbers",
                "/organizations/telephony-configs/{config_id}/phone-numbers/{phone_number_id}",
            )
        },
        **{
            (method, path): P.TELEPHONY_MANAGE
            for method, path in (
                ("POST", "/organizations/telephony-configs"),
                ("PUT", "/organizations/telephony-configs/{config_id}"),
                (
                    "POST",
                    "/organizations/telephony-configs/{config_id}/set-default-outbound",
                ),
                ("POST", "/organizations/telephony-configs/{config_id}/reactivate"),
                ("DELETE", "/organizations/telephony-configs/{config_id}"),
                ("POST", "/organizations/telephony-configs/{config_id}/trunks"),
                (
                    "PUT",
                    "/organizations/telephony-configs/{config_id}/trunks/{trunk_id}",
                ),
                (
                    "DELETE",
                    "/organizations/telephony-configs/{config_id}/trunks/{trunk_id}",
                ),
                ("POST", "/organizations/telephony-configs/{config_id}/phone-numbers"),
                (
                    "PUT",
                    "/organizations/telephony-configs/{config_id}/phone-numbers/{phone_number_id}",
                ),
                (
                    "POST",
                    "/organizations/telephony-configs/{config_id}/phone-numbers/{phone_number_id}/set-default-caller",
                ),
                (
                    "DELETE",
                    "/organizations/telephony-configs/{config_id}/phone-numbers/{phone_number_id}",
                ),
            )
        },
    },
)
# The handler checks each permission the whole setup needs (it reuses handlers
# that would otherwise be guarded one by one).
_guarded(
    onboarding_router,
    read=P.AGENTS_VIEW,
    write=P.TELEPHONY_MANAGE,
    audit_writes=lambda path: (
        audit.SETTINGS_CHANGED if path.endswith("/profile") else audit.TELEPHONY_CHANGED
    ),
    rules={
        # Checked in the handler: it saves the person's own details too, which
        # every member may do, and the company's, which needs settings.manage.
        ("PUT", "/onboarding/profile"): None,
        ("GET", "/onboarding/profile"): None,
    },
)
_guarded(audit_log_router, read=P.AUDIT_VIEW, write=P.AUDIT_VIEW)
# Invites, roles and removals are checked per action in services/auth/account.py.
_guarded(team_router, read=P.TEAM_VIEW, write=None)
_guarded(
    do_not_call_router,
    read=P.CAMPAIGNS_VIEW,
    write=P.COMPLIANCE_MANAGE,
    audit_writes=lambda path: "compliance.do_not_call_changed",
)
_guarded(
    s3_router,
    read=None,
    write=(P.AGENTS_EDIT, P.TOOLS_MANAGE, P.CAMPAIGNS_MANAGE),
)
_guarded(
    organization_usage_router,
    read=P.CALLS_VIEW,
    write=P.BILLING_MANAGE,
    # Spend is billing information: call duration stays with calls.view, money needs billing.view.
    rules={
        ("GET", "/organizations/billing/credits"): P.BILLING_VIEW,
        ("GET", "/organizations/usage/current-period"): P.BILLING_VIEW,
        ("GET", "/organizations/usage/daily-breakdown"): P.BILLING_VIEW,
        ("GET", "/organizations/usage/runs/report"): P.BILLING_VIEW,
    },
)
router.include_router(billing_webhooks_router)
_guarded(reports_router, read=P.CALLS_VIEW, write=P.CALLS_VIEW)
router.include_router(webrtc_signaling_router)
router.include_router(turn_credentials_router)
# Anonymous endpoints: a per-IP request cap on top of their own token checks.
_public_ip_limit = [Depends(rate_limit.per_ip(rate_limit.PUBLIC_PER_IP))]
router.include_router(public_embed_router, dependencies=_public_ip_limit)
router.include_router(public_embed_chat_router, dependencies=_public_ip_limit)
router.include_router(public_agent_router, dependencies=_public_ip_limit)
router.include_router(public_download_router, dependencies=_public_ip_limit)
_guarded(workflow_embed_router, read=P.AGENTS_VIEW, write=P.AGENTS_EDIT)
_guarded(
    knowledge_base_router,
    read=(P.AGENTS_VIEW, P.KNOWLEDGE_READ),
    write=(P.TOOLS_MANAGE, P.KNOWLEDGE_MANAGE),
    audit_failures_as="knowledge.change_not_applied",
    rules={
        # Viewers see which documents exist; what is in them is for those who work on
        # agents, or answer customers from it. Testing an agent needs search, not the file.
        ("GET", "/knowledge-base/documents/{document_uuid}/content"): (
            P.AGENTS_EDIT,
            P.TOOLS_MANAGE,
            P.KNOWLEDGE_READ,
        ),
        ("POST", "/knowledge-base/search"): (
            P.AGENTS_EDIT,
            P.TOOLS_MANAGE,
            P.AGENTS_TEST,
            P.KNOWLEDGE_READ,
        ),
        ("GET", "/knowledge-base/deleted"): (P.TOOLS_MANAGE, P.KNOWLEDGE_MANAGE),
    },
)
# Plans, metered usage and the business dashboard. The dashboard needs only membership.
_guarded(
    subscription_router,
    read=P.BILLING_VIEW,
    write=P.BILLING_MANAGE,
    rules={("GET", "/organizations/dashboard"): None},
)
# Any member may raise a ticket or send feedback; each sees only their own tickets (owner/admin see all).
_guarded(support_router, read=None, write=None)
# Business CRM: each route names its permission through crm_actor, which also applies the
# member's record scope. The guard adds membership, the rate limit and refused-write audit.
# Business workspaces: each route checks its own permission and shows only the businesses
# the member may open.
_guarded(businesses_router, read=None, write=None)
_guarded(crm_router, read=None, write=None, audit_failures_as="crm.change_not_applied")
_guarded(gym_router, read=None, write=None, audit_failures_as="crm.change_not_applied")
_guarded(
    estate_router, read=None, write=None, audit_failures_as="crm.change_not_applied"
)
_guarded(
    crm_connections_router,
    read=None,
    write=None,
    audit_failures_as="crm.change_not_applied",
)
# Reached by the browser coming back from Zoho; authenticated by its signed state.
router.include_router(crm_oauth_callback_router, dependencies=_public_ip_limit)
_guarded(workflow_recording_router, read=P.AGENTS_VIEW, write=P.AGENTS_EDIT)
_guarded(tts_cache_router, read=P.AGENTS_VIEW, write=P.AGENTS_EDIT)
_guarded(folder_router, read=P.AGENTS_VIEW, write=P.AGENTS_EDIT)
router.include_router(auth_router)
router.include_router(oauth_router)
router.include_router(node_types_router)
router.include_router(agent_stream_router)

for _integration_router in all_routers():
    router.include_router(_integration_router)


class HealthResponse(BaseModel):
    status: str
    version: str
    backend_api_endpoint: str
    # Public URL the deployment is reachable at when it sits behind a Cloudflare
    # tunnel (the host has no public IP). null for a directly-reachable deployment.
    # The UI shows this so operators know the URL telephony providers should call.
    tunnel_url: str | None = None
    deployment_mode: str
    auth_provider: str
    turn_enabled: bool
    force_turn_relay: bool
    signup_enabled: bool
    # Public Stack Auth client config — only populated when auth_provider == "stack".
    # The UI reads these at runtime to initialize Stack, so they no longer need to
    # be baked into the browser bundle at build time. Both are public values.
    stack_project_id: str | None = None
    stack_publishable_client_key: str | None = None
    # Cloudflare Turnstile site key when CAPTCHA is on (public value).
    captcha_site_key: str | None = None
    # Providers the sign-in page may offer ("google", "github"); public values.
    oauth_providers: list[str] = []


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    from api.constants import (
        APP_VERSION,
        AUTH_PROVIDER,
        BACKEND_API_ENDPOINT,
        DEPLOYMENT_MODE,
        ENABLE_COTURN,
        ENABLE_SIGNUP,
        FORCE_TURN_RELAY,
        STACK_AUTH_PROJECT_ID,
        STACK_PUBLISHABLE_CLIENT_KEY,
    )
    from api.utils.common import get_backend_endpoints, is_local_or_private_url

    backend_endpoint, _ = await get_backend_endpoints()
    # tunnel_url is set only when a Cloudflare tunnel was actually resolved: the
    # configured address isn't publicly reachable, but get_backend_endpoints found
    # a public tunnel URL for it. This is the URL the UI shows for inbound webhooks.
    # It stays null for a directly-reachable (public IP / domain) deployment, where
    # backend_api_endpoint itself is the public URL.
    tunnel_url = (
        backend_endpoint
        if is_local_or_private_url(BACKEND_API_ENDPOINT)
        and not is_local_or_private_url(backend_endpoint)
        else None
    )
    is_stack = AUTH_PROVIDER == "stack"
    return HealthResponse(
        status="ok",
        version=APP_VERSION,
        backend_api_endpoint=BACKEND_API_ENDPOINT,
        tunnel_url=tunnel_url,
        deployment_mode=DEPLOYMENT_MODE,
        auth_provider=AUTH_PROVIDER,
        turn_enabled=ENABLE_COTURN,
        force_turn_relay=FORCE_TURN_RELAY,
        signup_enabled=ENABLE_SIGNUP,
        captcha_site_key=captcha.site_key() if captcha.enabled() else None,
        oauth_providers=oauth.enabled_providers() if not is_stack else [],
        stack_project_id=STACK_AUTH_PROJECT_ID if is_stack else None,
        stack_publishable_client_key=(
            STACK_PUBLISHABLE_CLIENT_KEY if is_stack else None
        ),
    )


class ActiveCallsResponse(BaseModel):
    active_calls: int
    # Event-loop lag over the recent window (ms). The per-pod saturation signal
    # for autoscaling load tests; see api/services/observability/loop_lag.py.
    loop_lag_p95_ms: float = 0.0
    loop_lag_max_ms: float = 0.0


class AutoscaleMetricResponse(BaseModel):
    # Fleet-wide active calls plus the warm buffer. KEDA divides this by the
    # per-pod target (K) to get desiredPods = ceil((calls + buffer) / K).
    value: int


RINGENT_DEVOPS_SECRET_HEADER = "X-Ringent-Devops-Secret"


def _verify_devops_secret(
    configured_secret: str | None,
    provided_secret: str | None,
) -> None:
    if not configured_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Devops secret is not configured",
        )
    if not provided_secret or not secrets.compare_digest(
        provided_secret,
        configured_secret,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden",
        )


@router.get("/health/active-calls", response_model=ActiveCallsResponse)
async def active_calls(
    x_ringent_devops_secret: Annotated[
        str | None,
        Header(alias=RINGENT_DEVOPS_SECRET_HEADER),
    ] = None,
) -> ActiveCallsResponse:
    """In-flight call count for THIS worker — the drain signal for deploys.

    A deploy orchestrator polls this per worker and waits for zero before
    sending SIGTERM, because uvicorn force-closes live call WebSockets (close
    code 1012) on SIGTERM and would cut calls mid-conversation otherwise. The
    count is per-process: one uvicorn per VM port (scripts/rolling_update.sh)
    or per Kubernetes pod (preStop hook). See api/services/observability/active_calls.py.
    """
    from api.constants import RINGENT_DEVOPS_SECRET
    from api.services.observability import loop_lag
    from api.services.observability.active_calls import active_call_count

    _verify_devops_secret(RINGENT_DEVOPS_SECRET, x_ringent_devops_secret)
    lag = loop_lag.stats()
    return ActiveCallsResponse(
        active_calls=active_call_count(),
        loop_lag_p95_ms=lag["p95_ms"],
        loop_lag_max_ms=lag["max_ms"],
    )


@router.get("/health/autoscale-metric", response_model=AutoscaleMetricResponse)
async def autoscale_metric(
    buffer: int = 0,
    x_ringent_devops_secret: Annotated[
        str | None,
        Header(alias=RINGENT_DEVOPS_SECRET_HEADER),
    ] = None,
) -> AutoscaleMetricResponse:
    """Fleet-wide autoscaling signal for KEDA: total active calls + warm buffer.

    Unlike /health/active-calls (a per-worker drain signal), this is the whole
    fleet's active-call count read from Redis, so a single scrape drives the
    ScaledObject. ``buffer`` (query param, in calls) is the warm headroom: KEDA
    divides value by the per-pod target K, giving desiredPods =
    ceil((calls + buffer) / K). All scaling policy — K, buffer, min/max — lives
    in the ScaledObject; this endpoint is pure signal.

    When the fleet count cannot be read (Redis down) this responds 503, NOT 0:
    a failed scrape makes KEDA's HPA hold the current replica count, while a
    successful scrape of 0 would instruct it to scale toward minReplicas.
    """
    from api.constants import RINGENT_DEVOPS_SECRET
    from api.services.call_concurrency import call_concurrency

    _verify_devops_secret(RINGENT_DEVOPS_SECRET, x_ringent_devops_secret)
    try:
        calls = await call_concurrency.get_fleet_active_calls()
    except Exception as e:
        logger.error(f"Fleet active-call count unavailable: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Fleet call count unavailable",
        )
    return AutoscaleMetricResponse(value=calls + max(0, buffer))


@router.get("/metrics", include_in_schema=False)
def prometheus_metrics(
    x_ringent_devops_secret: Annotated[
        str | None,
        Header(alias=RINGENT_DEVOPS_SECRET_HEADER),
    ] = None,
) -> Response:
    """Prometheus exposition for this worker; scrape each worker directly."""
    from api.constants import RINGENT_DEVOPS_SECRET
    from api.services.observability.metrics import get_runtime

    runtime = get_runtime()
    if runtime is None:
        raise HTTPException(status_code=404, detail="Metrics are disabled")
    _verify_devops_secret(RINGENT_DEVOPS_SECRET, x_ringent_devops_secret)
    from prometheus_client import CONTENT_TYPE_LATEST

    # A synchronous handler runs collection/serialization in FastAPI's thread
    # pool, away from the audio event loop. No database or Redis calls occur.
    return Response(
        content=runtime.render(),
        headers={"Content-Type": CONTENT_TYPE_LATEST, "Cache-Control": "no-store"},
    )
