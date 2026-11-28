"""Business workspaces: several independent businesses inside one organization
(architecture/13-business-workspaces.md).

Listing shows only the businesses the member may open. Everything else needs a permission:
creating, renaming, archiving and installing a template need ``settings.manage``; choosing
who may open a business needs ``team.manage``.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from api.db import db_client
from api.db.business_context import use_business
from api.db.models import UserModel
from api.db.workspace_client import DuplicateBusinessError
from api.services.auth.depends import get_user
from api.services.auth.permissions import Permission as P
from api.services.auth.permissions import check_permission
from api.services.crm import availability
from api.services.crm import business as business_access
from api.services.crm import hours as business_hours
from api.services.crm import templates
from api.services.security import audit

router = APIRouter(prefix="/businesses", tags=["businesses"])


class BusinessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str
    template_key: str | None
    status: str
    created_at: datetime


class BusinessCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    template_key: Literal["gym", "real_estate"] | None = None


class Holiday(BaseModel):
    day: date
    until: date | None = Field(
        default=None, description="Last day of a closure over several days."
    )
    hours: str = Field(
        default="closed",
        description="'closed' or shifts like '06:00-12:00,17:00-21:00'",
    )
    note: str | None = Field(default=None, max_length=120)

    @field_validator("hours")
    @classmethod
    def _valid(cls, value):
        return business_hours.normalise(value)

    @model_validator(mode="after")
    def _order(self):
        if self.until is not None and self.until < self.day:
            raise ValueError("'until' is before the first day")
        return self


class Hours(BaseModel):
    """Weekly hours and holidays the phone agent quotes. Days left out are "not set", never assumed."""

    hours: dict[str, str] = Field(default_factory=dict)
    holidays: list[Holiday] = Field(default_factory=list, max_length=100)
    timezone: str | None = None

    @field_validator("hours")
    @classmethod
    def _valid_hours(cls, value):
        out = {}
        for day, text in value.items():
            if day not in business_hours.DAYS:
                raise ValueError(f"'{day}' is not one of mon..sun")
            try:
                out[day] = business_hours.normalise(text)
            except ValueError as e:
                raise ValueError(f"{day}: {e}") from e
        return out

    @model_validator(mode="after")
    def _no_double_dates(self):
        seen: set[date] = set()
        for h in self.holidays:
            span = {
                h.day + timedelta(days=i)
                for i in range(((h.until or h.day) - h.day).days + 1)
            }
            if span & seen:
                raise ValueError("Two holidays cover the same date")
            seen |= span
        return self


class BusinessUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    status: Literal["active", "archived"] | None = None
    # Opening hours the phone agent may quote: {"mon": "05:00-23:00", ..., "sun": "06:00-12:00"}; days left
    # out are "not set", never assumed. Holidays replace the weekly hours on their date.
    hours: dict[str, str] | None = None
    holidays: list[Holiday] | None = Field(default=None, max_length=100)

    @field_validator("hours")
    @classmethod
    def _valid_hours(cls, value):
        return None if value is None else Hours._valid_hours(value)


class MembersIn(BaseModel):
    user_ids: list[int] = Field(max_length=500)


class TemplateIn(BaseModel):
    template_key: Literal["gym", "real_estate"]


class ReconciliationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    table_name: str
    rows_assigned: int
    assigned_business_id: int | None
    reason: str
    created_at: datetime


def _organization_id(user: UserModel) -> int:
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    return user.selected_organization_id


async def _owned(user: UserModel, business_id: int):
    """A business of this organization that this member may open, else a plain 404."""
    organization_id = _organization_id(user)
    allowed = await business_access.accessible_businesses(user, organization_id)
    for row in allowed:
        if row.id == business_id:
            return row
    raise HTTPException(status_code=404, detail="Business not found.")


async def _install(user: UserModel, business, template_key: str) -> dict:
    if business.template_key and business.template_key != template_key:
        raise HTTPException(
            status_code=409,
            detail="This business already uses another template. Create a new business for it.",
        )
    if templates.manifest(template_key) is None:
        raise HTTPException(status_code=404, detail="Template not found.")
    with use_business(business.id):
        result = await templates.install(
            business.organization_id, template_key, user.id
        )
    await db_client.update_business_workspace(
        business.organization_id, business.id, template_key=template_key
    )
    return result


@router.get("", response_model=list[BusinessOut])
async def list_businesses(
    include_archived: bool = False, user: UserModel = Depends(get_user)
):
    organization_id = _organization_id(user)
    all_access = await business_access._sees_all(user)
    return await db_client.list_business_workspaces(
        organization_id,
        user_id=None if all_access else user.id,
        include_archived=include_archived,
    )


@router.post("", response_model=BusinessOut, status_code=201)
async def create_business(
    body: BusinessCreate, request: Request, user: UserModel = Depends(get_user)
):
    await check_permission(user, P.SETTINGS_MANAGE)
    organization_id = _organization_id(user)
    try:
        row = await db_client.create_business_workspace(
            organization_id, body.name.strip(), user_id=user.id
        )
    except DuplicateBusinessError:
        raise HTTPException(
            status_code=409, detail="A business with this name already exists."
        )
    if body.template_key:
        await _install(user, row, body.template_key)
        row = await db_client.get_business_workspace(organization_id, row.id)
    await audit.record(
        audit.BUSINESS_CREATED,
        user=user,
        target=str(row.id),
        details={"name": row.name, "template": body.template_key},
        request=request,
    )
    return row


@router.get("/reconciliation", response_model=list[ReconciliationOut])
async def reconciliation_report(user: UserModel = Depends(get_user)):
    await check_permission(user, P.SETTINGS_MANAGE)
    return await db_client.list_workspace_reconciliation(_organization_id(user))


@router.get("/{business_id}", response_model=BusinessOut)
async def get_business(business_id: int, user: UserModel = Depends(get_user)):
    return await _owned(user, business_id)


@router.get("/{business_id}/hours", response_model=Hours)
async def get_hours(business_id: int, user: UserModel = Depends(get_user)):
    await _owned(user, business_id)
    row = await db_client.get_business_workspace(_organization_id(user), business_id)
    settings = row.settings or {}
    tz = await availability.organization_tz(_organization_id(user))
    return Hours(
        hours=settings.get("business_hours") or {},
        holidays=settings.get("holidays") or [],
        timezone=str(tz),
    )


@router.put("/{business_id}/hours", response_model=Hours)
async def put_hours(
    business_id: int, body: Hours, request: Request, user: UserModel = Depends(get_user)
):
    """Replaces the weekly hours and the holiday list together, as the screen shows them."""
    await check_permission(user, P.SETTINGS_MANAGE)
    await _owned(user, business_id)
    org = _organization_id(user)
    row = await db_client.get_business_workspace(org, business_id)
    settings = dict(row.settings or {})
    settings["business_hours"] = body.hours
    settings["holidays"] = [
        h.model_dump(mode="json") for h in sorted(body.holidays, key=lambda h: h.day)
    ]
    await db_client.update_business_workspace(org, business_id, settings=settings)
    await audit.record(
        audit.BUSINESS_CHANGED,
        user=user,
        target=str(business_id),
        details={"hours": body.hours, "holidays": len(body.holidays)},
        request=request,
    )
    return await get_hours(business_id, user)


@router.patch("/{business_id}", response_model=BusinessOut)
async def update_business(
    business_id: int,
    body: BusinessUpdate,
    request: Request,
    user: UserModel = Depends(get_user),
):
    await check_permission(user, P.SETTINGS_MANAGE)
    await _owned(user, business_id)
    values = {
        k: v
        for k, v in body.model_dump(mode="json").items()
        if v is not None and k not in ("hours", "holidays")
    }
    if values.get("name"):
        values["name"] = values["name"].strip()
    if body.hours is not None or body.holidays is not None:
        current = await db_client.get_business_workspace(
            _organization_id(user), business_id
        )
        settings = dict(current.settings or {})
        if body.hours is not None:
            settings["business_hours"] = body.hours
        if body.holidays is not None:
            settings["holidays"] = [h.model_dump(mode="json") for h in body.holidays]
        values["settings"] = settings
    try:
        row = await db_client.update_business_workspace(
            _organization_id(user), business_id, **values
        )
    except DuplicateBusinessError:
        raise HTTPException(
            status_code=409, detail="A business with this name already exists."
        )
    await audit.record(
        audit.BUSINESS_CHANGED,
        user=user,
        target=str(business_id),
        details=values,
        request=request,
    )
    return row


@router.post("/{business_id}/template")
async def install_business_template(
    business_id: int,
    body: TemplateIn,
    request: Request,
    user: UserModel = Depends(get_user),
):
    await check_permission(user, P.SETTINGS_MANAGE)
    business = await _owned(user, business_id)
    result = await _install(user, business, body.template_key)
    await audit.record(
        audit.CRM_TEMPLATE_INSTALLED,
        user=user,
        target=body.template_key,
        details={"business_id": business_id, **result["added"]},
        request=request,
    )
    return {"template_key": body.template_key, "added": result["added"]}


@router.get("/{business_id}/members", response_model=list[int])
async def business_members(business_id: int, user: UserModel = Depends(get_user)):
    await check_permission(user, P.TEAM_VIEW)
    await _owned(user, business_id)
    return await db_client.list_business_member_ids(_organization_id(user), business_id)


@router.put("/{business_id}/members", response_model=list[int])
async def set_business_members(
    business_id: int,
    body: MembersIn,
    request: Request,
    user: UserModel = Depends(get_user),
):
    await check_permission(user, P.TEAM_MANAGE)
    await _owned(user, business_id)
    saved = await db_client.set_business_members(
        _organization_id(user), business_id, body.user_ids
    )
    await audit.record(
        audit.BUSINESS_MEMBERS_CHANGED,
        user=user,
        target=str(business_id),
        details={"members": saved},
        request=request,
    )
    return saved


# ----------------------------------------------------------------------- resources, connections

RESOURCE_PERMISSION = {
    "agent": P.AGENTS_EDIT,
    "phone_number": P.TELEPHONY_MANAGE,
    "knowledge_collection": P.KNOWLEDGE_MANAGE,
    "knowledge_document": P.KNOWLEDGE_MANAGE,
}


class AssignIn(BaseModel):
    resource_type: Literal[
        "agent", "phone_number", "knowledge_collection", "knowledge_document"
    ]
    resource_id: int
    # False moves the resource back to "no business yet".
    assign: bool = True


@router.post("/{business_id}/resources")
async def assign_resource(
    business_id: int,
    body: AssignIn,
    request: Request,
    user: UserModel = Depends(get_user),
):
    """Put an agent, phone number or knowledge item in this business (or take it out).
    A move that would make one agent, number or collection reach into two businesses is refused."""
    from api.db.business_resources_client import RESOURCE_MODELS

    await check_permission(user, RESOURCE_PERMISSION[body.resource_type])
    await _owned(user, business_id)
    organization_id = _organization_id(user)
    model = RESOURCE_MODELS[body.resource_type]
    if body.assign:
        problems = await db_client.business_assignment_conflicts(
            organization_id, body.resource_type, body.resource_id, business_id
        )
        if problems:
            raise HTTPException(status_code=409, detail=" ".join(problems))
    changed = await db_client.assign_resource_to_business(
        model, organization_id, body.resource_id, business_id if body.assign else None
    )
    if not changed:
        raise HTTPException(status_code=404, detail="Resource not found.")
    await audit.record(
        audit.BUSINESS_RESOURCE_ASSIGNED,
        user=user,
        target=f"{body.resource_type}:{body.resource_id}",
        details={"business_id": business_id if body.assign else None},
        request=request,
    )
    return {
        "resource_type": body.resource_type,
        "resource_id": body.resource_id,
        "business_id": business_id if body.assign else None,
    }


@router.get("/{business_id}/unassigned")
async def unassigned_resources(business_id: int, user: UserModel = Depends(get_user)):
    """What could still be moved into this business: agents, numbers and collections with none."""
    await _owned(user, business_id)
    rows = await db_client.list_unassigned_resources(_organization_id(user))
    return {k: [{"id": i, "name": n} for i, n in v] for k, v in rows.items()}


def _crm_status(agent: dict, business, installed_ops: set[str], external) -> dict:
    """How this agent's CRM access stands, from what is really configured. Nothing is
    "connected" unless the business has the CRM it needs and the agent has a tool for it."""
    ops = set(agent["crm_operations"])
    native = {"status": "not_connected", "detail": "This agent has no CRM tool."}
    if agent["has_crm_tool"]:
        if not ops:
            native = {
                "status": "disabled",
                "detail": "The CRM tool has no function turned on.",
            }
        elif not business.template_key:
            native = {
                "status": "configuration_required",
                "detail": "Install a business template to give the CRM tool something to work on.",
            }
        elif ops - installed_ops:
            native = {
                "status": "configuration_required",
                "detail": "Not offered by this business's template: "
                + ", ".join(sorted(ops - installed_ops))
                + ".",
            }
        else:
            native = {
                "status": "connected",
                "detail": f"{len(ops)} function(s) on: {', '.join(sorted(ops))}.",
            }
    ext = None
    if external is not None:
        ext = {
            "provider": external.provider,
            "status": "connected"
            if external.status == "connected"
            else ("error" if external.status == "error" else "disabled"),
            "mode": external.mode,
            "detail": external.last_error,
            "organization_wide": True,
        }
    return {
        "native": native,
        "external": ext,
        "disabled_tools": sorted(installed_ops - ops) if agent["has_crm_tool"] else [],
    }


@router.get("/{business_id}/connections")
async def business_connections(business_id: int, user: UserModel = Depends(get_user)):
    """One view of how a business is wired: its CRM, agents, numbers and knowledge, with the
    real state of each link."""
    business = await _owned(user, business_id)
    organization_id = _organization_id(user)
    data = await db_client.business_connections(organization_id, business_id)
    installed_ops: set[str] = set()
    manifest = (
        templates.manifest(business.template_key) if business.template_key else None
    )
    if manifest:
        installed_ops = set(manifest.agent_operations)
    collections = {c.collection_uuid: (c, n) for c, n in data["collections"]}
    agents = []
    for a in data["agents"]:
        agent = a["agent"]
        active_numbers = [n for n in a["numbers"] if n.is_active]
        inbound = bool(active_numbers)
        direction = (
            "both"
            if inbound and a["outbound"]
            else "inbound"
            if inbound
            else "outbound"
            if a["outbound"]
            else "none"
        )
        agents.append(
            {
                "id": agent.id,
                "name": agent.name,
                "status": agent.status,
                "direction": direction,
                "numbers": [
                    {
                        "id": n.id,
                        "address": n.address,
                        "label": n.label,
                        "active": n.is_active,
                        "role": "inbound",
                    }
                    for n in a["numbers"]
                ],
                "crm": _crm_status(a, business, installed_ops, data["external_crm"]),
                "knowledge": [
                    {
                        "id": collections[u][0].id,
                        "collection_uuid": u,
                        "name": collections[u][0].name,
                        "documents": collections[u][1],
                    }
                    for u in sorted(a["collection_uuids"])
                    if u in collections
                ],
                "other_knowledge_items": len(a["document_uuids"])
                + len([u for u in a["collection_uuids"] if u not in collections]),
                "runs": a["runs"],
                "last_activity": a["last_run"],
            }
        )
    agent_by_id = {a["id"]: a for a in agents}
    numbers = [
        {
            "id": n.id,
            "address": n.address,
            "label": n.label,
            "provider": data["providers"].get(n.telephony_configuration_id),
            "active": n.is_active,
            "inbound_agent": agent_by_id.get(n.inbound_workflow_id, {}).get("name")
            if n.inbound_workflow_id
            else None,
            "inbound_agent_id": n.inbound_workflow_id,
            "caller_id": bool(n.is_default_caller_id),
            "status": (
                "disabled"
                if not n.is_active
                else "connected"
                if n.inbound_workflow_id and n.inbound_workflow_id in agent_by_id
                else "configuration_required"
            ),
        }
        for n in data["numbers"]
    ]
    used_by: dict[str, list[str]] = {}
    for a in data["agents"]:
        for u in a["collection_uuids"]:
            used_by.setdefault(u, []).append(a["agent"].name)
    return {
        "business": BusinessOut.model_validate(business),
        "crm": {
            "native": {
                "status": "connected" if business.template_key else "not_connected",
                "template": business.template_key,
                "detail": None
                if business.template_key
                else "No business template installed; the shared CRM is available.",
            },
            "external": (
                {
                    "provider": data["external_crm"].provider,
                    "status": "connected"
                    if data["external_crm"].status == "connected"
                    else "error"
                    if data["external_crm"].status == "error"
                    else "disabled",
                    "mode": data["external_crm"].mode,
                    "detail": data["external_crm"].last_error,
                    "organization_wide": True,
                }
                if data["external_crm"]
                else {"status": "not_connected", "provider": None}
            ),
        },
        "agents": agents,
        "numbers": numbers,
        "knowledge": [
            {
                "id": c.id,
                "name": c.name,
                "documents": n,
                "agents": used_by.get(c.collection_uuid, []),
            }
            for c, n in data["collections"]
        ],
        "unassigned": data["unassigned"],
    }


# ----------------------------------------------------------------------- connect an agent's resources


class ConnectIn(BaseModel):
    """One change to an agent of this business, from its card on the business page."""

    action: Literal["number", "crm", "knowledge"]
    connect: bool = True
    phone_number_id: int | None = None
    collection_id: int | None = None


_TALKING = ("startCall", "agentNode")


def _set_on_talking_nodes(definition: dict, key: str, value: str, connect: bool) -> int:
    """Adds (or removes) ``value`` in ``key`` on every step that talks; returns how many steps."""
    touched = 0
    for node in definition.get("nodes", []):
        if node.get("type") not in _TALKING:
            continue
        data = node.setdefault("data", {})
        items = [v for v in data.get(key) or [] if v != value]
        if connect:
            items.append(value)
        if items:
            data[key] = items
        else:
            data.pop(key, None)
        touched += 1
    return touched


async def _crm_tool_for(user: UserModel, business) -> str:
    """The organization's CRM tool, made from this business's template when none exists yet."""
    from api.routes import tool as tool_routes
    from api.schemas.tool import CreateToolRequest
    from api.services.onboarding.smb_setup import DEFAULT_CRM_OPERATIONS

    organization_id = _organization_id(user)
    tools = await db_client.get_tools_for_organization(
        organization_id, status="active", category="crm"
    )
    if tools:
        return tools[0].tool_uuid
    manifest = (
        templates.manifest(business.template_key) if business.template_key else None
    )
    operations = (
        list(manifest.agent_operations) if manifest else list(DEFAULT_CRM_OPERATIONS)
    )
    kind = (
        manifest.appointment_kinds[0]
        if manifest and manifest.appointment_kinds
        else "appointment"
    )
    body = CreateToolRequest(
        name="Business CRM",
        description="This business's own customer records, bookings and follow-ups.",
        category="crm",
        definition={
            "schema_version": 1,
            "type": "crm",
            "config": {"operations": operations, "appointment_kind": kind},
        },
    )
    return (await tool_routes.create_tool(body, user)).tool_uuid


async def _edit_and_publish(user: UserModel, agent_id: int, edit) -> None:
    """Change the agent's draft (or live version) with ``edit`` and publish it, as the editor would."""
    from api.routes import workflow as workflow_routes
    from api.routes.onboarding import _editable

    definition, configurations = await _editable(agent_id, _organization_id(user))
    if not edit(definition):
        raise HTTPException(
            status_code=409,
            detail="This agent has no step that talks to callers, so nothing could be attached.",
        )
    await workflow_routes.update_workflow(
        agent_id,
        workflow_routes.UpdateWorkflowRequest(
            workflow_definition=definition,
            workflow_configurations=configurations or None,
        ),
        user,
    )
    await workflow_routes.publish_workflow(agent_id, user)


@router.post("/{business_id}/agents/{agent_id}/connect")
async def connect_agent_resource(
    business_id: int,
    agent_id: int,
    body: ConnectIn,
    request: Request,
    user: UserModel = Depends(get_user),
):
    """Route a phone number to the agent, give it the business CRM, or attach a knowledge collection
    (or undo it). Everything stays inside this business: a number or collection of another business is
    refused, and one that belongs to no business is moved into this one first."""
    from api.db.crm_models import KnowledgeCollectionModel
    from api.db.models import TelephonyPhoneNumberModel
    from api.routes import organization as organization_routes
    from api.schemas.telephony_phone_number import PhoneNumberUpdateRequest

    business = await _owned(user, business_id)
    organization_id = _organization_id(user)
    await check_permission(user, P.AGENTS_EDIT)
    if await db_client.workflow_business(organization_id, agent_id) != business_id:
        raise HTTPException(status_code=404, detail="Agent not found in this business.")

    async def bring_in(model, resource_id, current_business):
        if current_business not in (None, business_id):
            raise HTTPException(
                status_code=409, detail="It belongs to another business."
            )
        if current_business is None:
            await db_client.assign_resource_to_business(
                model, organization_id, resource_id, business_id
            )

    if body.action == "number":
        await check_permission(user, P.TELEPHONY_MANAGE)
        number = await db_client.get_phone_number(body.phone_number_id or 0)
        if number is None or number.organization_id != organization_id:
            raise HTTPException(status_code=404, detail="Phone number not found.")
        if body.connect:
            await bring_in(TelephonyPhoneNumberModel, number.id, number.business_id)
            update = PhoneNumberUpdateRequest(inbound_workflow_id=agent_id)
        else:
            if number.inbound_workflow_id != agent_id:
                raise HTTPException(
                    status_code=409, detail="This number does not answer this agent."
                )
            update = PhoneNumberUpdateRequest(clear_inbound_workflow=True)
        result = await organization_routes.update_phone_number(
            number.telephony_configuration_id, number.id, update, user
        )
        sync = getattr(result, "provider_sync", None)
        detail = {
            "provider_sync": {"ok": sync.ok, "message": sync.message} if sync else None
        }
    elif body.action == "crm":
        tool_uuid = await _crm_tool_for(user, business)
        await _edit_and_publish(
            user,
            agent_id,
            lambda d: _set_on_talking_nodes(d, "tool_uuids", tool_uuid, body.connect),
        )
        detail = {"tool_uuid": tool_uuid}
    else:
        await check_permission(user, P.KNOWLEDGE_MANAGE)
        collection = await db_client.crm_get(
            KnowledgeCollectionModel, organization_id, body.collection_id or 0
        )
        if collection is None:
            raise HTTPException(
                status_code=404, detail="Knowledge collection not found."
            )
        if body.connect:
            await bring_in(
                KnowledgeCollectionModel, collection.id, collection.business_id
            )
        await _edit_and_publish(
            user,
            agent_id,
            lambda d: _set_on_talking_nodes(
                d, "collection_uuids", collection.collection_uuid, body.connect
            ),
        )
        detail = {"collection_uuid": collection.collection_uuid}
    await audit.record(
        audit.BUSINESS_RESOURCE_ASSIGNED,
        user=user,
        target=f"agent:{agent_id}:{body.action}",
        details={"business_id": business_id, "connect": body.connect, **detail},
        request=request,
    )
    return {"action": body.action, "connect": body.connect, **detail}
