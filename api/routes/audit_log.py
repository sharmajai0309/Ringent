"""The organization's audit log (owner and admins)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user_with_selected_organization

router = APIRouter(prefix="/organizations/audit-log", tags=["audit-log"])


class AuditEventResponse(BaseModel):
    id: int
    action: str
    actor_email: str | None = None
    target: str | None = None
    details: dict | None = None
    ip_address: str | None = None
    created_at: datetime | None = None


class AuditLogResponse(BaseModel):
    items: list[AuditEventResponse]
    total: int


@router.get("", response_model=AuditLogResponse)
async def list_audit_log(
    action: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: UserModel = Depends(get_user_with_selected_organization),
):
    items, total = await db_client.list_audit_events(
        user.selected_organization_id,
        action_prefix=action or None,
        limit=limit,
        offset=offset,
    )
    return AuditLogResponse(
        items=[
            AuditEventResponse(
                id=e.id,
                action=e.action,
                actor_email=e.actor_email,
                target=e.target,
                details=e.details,
                ip_address=e.ip_address,
                created_at=e.created_at,
            )
            for e in items
        ],
        total=total,
    )
