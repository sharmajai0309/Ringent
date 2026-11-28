"""External CRM connections: connect Zoho by OAuth, choose the mode, map fields, see sync
history, retry, disconnect. Tokens never leave the server.

The OAuth callback is reached by the browser, without the app's bearer token, so it is
authenticated by the signed ``state`` it was issued with (organization, user, ten
minutes), and the user must still hold integrations.manage there when it returns.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from api import constants
from api.db import db_client
from api.db.crm_models import (
    CrmConnectionModel,
    CrmContactModel,
    CrmCustomFieldDefinitionModel,
    CrmFieldMappingModel,
)
from api.services.auth.permissions import Permission as P
from api.services.auth.permissions import has_permission
from api.services.crm import sync, zoho
from api.services.crm.access import CrmActor, org_actor
from api.services.platform.guards import ensure_integration
from api.services.security import audit
from api.utils.auth import create_purpose_token, decode_purpose_token

router = APIRouter(prefix="/crm", tags=["crm-connections"])
callback_router = APIRouter(prefix="/crm", tags=["crm-connections"])

OAUTH_PURPOSE = "crm_oauth"
OAUTH_TTL = timedelta(minutes=10)


class ConnectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    status: str
    mode: str
    authority: dict[str, str]
    api_domain: str | None = None
    last_error: str | None = None
    last_synced_at: datetime | None = None
    disconnected_at: datetime | None = None
    created_at: datetime


class ConnectionsOut(BaseModel):
    connections: list[ConnectionOut]
    # False when the server has no Zoho app credentials: the Connect button explains it.
    zoho_configured: bool
    counts: dict[str, int]


class AuthorizeIn(BaseModel):
    mode: Literal["external_only", "hybrid"] = "hybrid"
    accounts_server: str | None = Field(default=None, max_length=100)


class AuthorizeOut(BaseModel):
    url: str


class ConnectionPatch(BaseModel):
    mode: Literal["external_only", "hybrid"] | None = None
    contact_authority: Literal["ringent", "zoho"] | None = None


class MappingIn(BaseModel):
    local_field: str = Field(max_length=60)
    external_field: str = Field(max_length=100, pattern=r"^[A-Za-z][A-Za-z0-9_]*$")


class MappingOut(BaseModel):
    mappings: list[MappingIn]
    is_default: bool
    local_fields: list[str]


class SyncJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    connection_id: int
    record_type: str
    local_id: int
    operation: str
    status: str
    attempts: int
    last_error: str | None = None
    external_id: str | None = None
    next_attempt_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class SyncJobPage(BaseModel):
    items: list[SyncJobOut]
    total: int


class RetryIn(BaseModel):
    resolution: Literal["retry", "keep_ringent", "keep_external"] = "retry"


class TestOut(BaseModel):
    ok: bool
    message: str


async def _connection(actor: CrmActor, connection_id: int) -> CrmConnectionModel:
    connection = await db_client.crm_get(
        CrmConnectionModel, actor.organization_id, connection_id
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found.")
    return connection


@router.get("/connections", response_model=ConnectionsOut)
async def list_connections(actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_VIEW))):
    connections = await db_client.crm_list(
        CrmConnectionModel,
        actor.organization_id,
        order_by=(CrmConnectionModel.id.desc(),),
        limit=20,
    )
    counts = await db_client.crm_sync_counts(actor.organization_id)
    return ConnectionsOut(
        connections=connections,
        zoho_configured=zoho.client_config() is not None,
        counts=counts,
    )


@router.post("/connections/zoho/authorize", response_model=AuthorizeOut)
async def authorize_zoho(
    body: AuthorizeIn, actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_MANAGE))
):
    await ensure_integration(actor.organization_id, "zoho")
    if zoho.client_config() is None:
        raise HTTPException(
            status_code=503,
            detail="Zoho isn't set up on this server yet (ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, ZOHO_REDIRECT_URI).",
        )
    state = create_purpose_token(
        OAUTH_PURPOSE,
        OAUTH_TTL,
        org=actor.organization_id,
        uid=actor.user_id,
        mode=body.mode,
    )
    try:
        url = zoho.authorize_url(state, body.accounts_server)
    except zoho.ZohoError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return AuthorizeOut(url=url)


def _back_to_app(**params: str) -> RedirectResponse:
    return RedirectResponse(
        f"{constants.UI_APP_URL.rstrip('/')}/integrations?{urlencode(params)}",
        status_code=302,
    )


@callback_router.get("/connections/zoho/callback", include_in_schema=False)
async def zoho_callback(
    request: Request,
    state: str = Query(max_length=2000),
    code: str | None = Query(default=None, max_length=500),
    error: str | None = Query(default=None, max_length=100),
):
    claims = decode_purpose_token(OAUTH_PURPOSE, state)
    if claims is None:
        return _back_to_app(crm_error="The connection link expired. Try again.")
    if error or not code:
        return _back_to_app(crm_error="Zoho access was not granted.")
    organization_id, user_id = int(claims["org"]), int(claims["uid"])
    user = await db_client.get_user_by_id(user_id)
    if user is None or not await db_client.is_user_member_of_organization(
        user_id, organization_id
    ):
        return _back_to_app(crm_error="You are no longer a member of that team.")
    user.selected_organization_id = organization_id
    if not await has_permission(user, P.INTEGRATIONS_MANAGE):
        return _back_to_app(crm_error="Your role can't connect apps.")
    accounts_server = (
        request.query_params.get("accounts-server") or zoho.DEFAULT_ACCOUNTS_SERVER
    )
    try:
        accounts_server = zoho.accounts_origin(accounts_server)
        tokens, api_domain = await zoho.exchange_code(code, accounts_server)
    except zoho.ZohoError as e:
        return _back_to_app(crm_error=str(e))
    mode = claims.get("mode") if claims.get("mode") in sync.MODES else "hybrid"
    previous = await sync.live_connection(organization_id)
    if previous is not None:
        await sync.disconnect(organization_id, previous.id)
    try:
        connection = await db_client.crm_create(
            CrmConnectionModel,
            organization_id,
            provider="zoho",
            status="connected",
            mode=mode,
            authority=sync.default_authority(mode),
            tokens=tokens,
            api_domain=api_domain,
            accounts_server=accounts_server,
            connected_by_user_id=user_id,
        )
    except Exception:
        return _back_to_app(
            crm_error="Another connection was made at the same time. Refresh."
        )
    await audit.record(
        audit.CRM_CONNECTED,
        user=user,
        organization_id=organization_id,
        target="zoho",
        details={"mode": mode, "connection_id": connection.id},
        request=request,
    )
    return _back_to_app(crm_connected="zoho")


@router.patch("/connections/{connection_id}", response_model=ConnectionOut)
async def update_connection(
    connection_id: int,
    body: ConnectionPatch,
    request: Request,
    actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_MANAGE)),
):
    connection = await _connection(actor, connection_id)
    if connection.disconnected_at is not None:
        raise HTTPException(status_code=400, detail="This connection is closed.")
    values: dict = {}
    if body.mode:
        values["mode"] = body.mode
        values["authority"] = sync.default_authority(body.mode)
    if body.contact_authority:
        values["authority"] = {
            **(values.get("authority") or connection.authority or {}),
            "contact": body.contact_authority,
        }
    updated = await db_client.crm_update(
        CrmConnectionModel, actor.organization_id, connection_id, **values
    )
    await audit.record(
        audit.CRM_CONNECTION_CHANGED,
        user=actor.user,
        target=f"{connection.provider} connection {connection_id}",
        details={"mode": updated.mode, "authority": updated.authority},
        request=request,
    )
    return updated


@router.post("/connections/{connection_id}/test", response_model=TestOut)
async def test_connection(
    connection_id: int, actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_MANAGE))
):
    connection = await _connection(actor, connection_id)
    if connection.disconnected_at is not None:
        return TestOut(ok=False, message="This connection is closed.")
    try:
        client = await sync.connector_for(connection)
        await client.current_user()
    except zoho.ZohoError as e:
        return TestOut(ok=False, message=str(e))
    return TestOut(ok=True, message="Zoho answered with the saved access.")


@router.delete("/connections/{connection_id}", response_model=ConnectionOut)
async def disconnect(
    connection_id: int,
    request: Request,
    actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_MANAGE)),
):
    await _connection(actor, connection_id)
    connection = await sync.disconnect(actor.organization_id, connection_id)
    await audit.record(
        audit.CRM_DISCONNECTED,
        user=actor.user,
        target=f"connection {connection_id}",
        request=request,
    )
    return connection


@router.get("/connections/{connection_id}/mappings", response_model=MappingOut)
async def get_mappings(
    connection_id: int, actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_VIEW))
):
    await _connection(actor, connection_id)
    rows = await db_client.crm_list(
        CrmFieldMappingModel,
        actor.organization_id,
        CrmFieldMappingModel.connection_id == connection_id,
    )
    custom = await db_client.crm_list(
        CrmCustomFieldDefinitionModel, actor.organization_id
    )
    local_fields = [*zoho.MAPPABLE_CONTACT_FIELDS, *(f"custom:{f.key}" for f in custom)]
    if rows:
        return MappingOut(
            mappings=[
                MappingIn(local_field=r.local_field, external_field=r.external_field)
                for r in rows
            ],
            is_default=False,
            local_fields=local_fields,
        )
    return MappingOut(
        mappings=[
            MappingIn(local_field=k, external_field=v)
            for k, v in zoho.DEFAULT_CONTACT_MAPPING.items()
        ],
        is_default=True,
        local_fields=local_fields,
    )


@router.put("/connections/{connection_id}/mappings", response_model=MappingOut)
async def set_mappings(
    connection_id: int,
    body: list[MappingIn],
    request: Request,
    actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_MANAGE)),
):
    await _connection(actor, connection_id)
    current = await get_mappings(connection_id, actor)
    allowed = set(current.local_fields)
    if len(body) > 40:
        raise HTTPException(status_code=400, detail="Up to 40 mapped fields.")
    seen: set[str] = set()
    for m in body:
        if m.local_field not in allowed:
            raise HTTPException(
                status_code=400, detail=f"Unknown Ringent field '{m.local_field}'."
            )
        if m.local_field in seen:
            raise HTTPException(
                status_code=400, detail=f"'{m.local_field}' is mapped twice."
            )
        seen.add(m.local_field)
    if not await db_client.replace_crm_field_mappings(
        actor.organization_id,
        connection_id,
        [(m.local_field, m.external_field) for m in body],
    ):
        raise HTTPException(
            status_code=409, detail="Mapping changed meanwhile. Reload."
        )
    await audit.record(
        audit.CRM_CONNECTION_CHANGED,
        user=actor.user,
        target=f"connection {connection_id} field mapping",
        details={"fields": len(body)},
        request=request,
    )
    return await get_mappings(connection_id, actor)


@router.post("/connections/{connection_id}/sync-contacts")
async def queue_all_contacts(
    connection_id: int,
    request: Request,
    actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_MANAGE)),
) -> dict[str, int]:
    """Queues every contact once (for a first sync). Repeats change nothing: jobs are keyed
    by the contact's version."""
    connection = await _connection(actor, connection_id)
    if connection.disconnected_at is not None or connection.status == "disconnected":
        raise HTTPException(status_code=400, detail="This connection is closed.")
    contacts = await db_client.crm_list(
        CrmContactModel,
        actor.organization_id,
        CrmContactModel.deleted_at.is_(None),
        limit=5000,
    )
    for contact in contacts:
        await sync.contact_changed(actor.organization_id, contact)
    await audit.record(
        audit.CRM_CONNECTION_CHANGED,
        user=actor.user,
        target=f"connection {connection_id} full sync",
        details={"contacts": len(contacts)},
        request=request,
    )
    return {"queued": len(contacts)}


@router.get("/sync-jobs", response_model=SyncJobPage)
async def list_sync_jobs(
    status: Literal[
        "pending", "running", "succeeded", "failed", "conflict", "cancelled"
    ]
    | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_VIEW)),
):
    items, total = await db_client.list_crm_sync_jobs(
        actor.organization_id, status, (page - 1) * page_size, page_size
    )
    return SyncJobPage(items=items, total=total)


@router.post("/sync-jobs/{job_id}/retry", response_model=SyncJobOut)
async def retry_sync_job(
    job_id: int,
    body: RetryIn,
    request: Request,
    actor: CrmActor = Depends(org_actor(P.INTEGRATIONS_MANAGE)),
):
    job = await sync.retry(
        actor.organization_id,
        job_id,
        None if body.resolution == "retry" else body.resolution,
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Sync job not found.")
    await audit.record(
        audit.CRM_SYNC_RETRIED,
        user=actor.user,
        target=f"sync job {job_id}",
        details={"resolution": body.resolution, "status": job.status},
        request=request,
    )
    return job
