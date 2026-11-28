"""Support tickets from the customer's side, and pilot feedback."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user_with_selected_organization
from api.services.auth.permissions import P, has_permission
from api.services.platform import support as support_service
from api.services.security import audit

router = APIRouter(prefix="/support", tags=["support"])

Category = Literal[
    "general", "call_quality", "billing", "integration", "agent", "other"
]
Priority = Literal["low", "normal", "high", "urgent"]


class TicketIn(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=3, max_length=5000)
    priority: Priority = "normal"
    category: Category = "general"
    workflow_run_id: int | None = None


class NoteOut(BaseModel):
    id: int
    author_kind: str
    body: str
    created_at: datetime


class TicketOut(BaseModel):
    id: int
    subject: str
    body: str
    status: str
    priority: str
    category: str
    workflow_run_id: int | None = None
    context: dict[str, Any] = {}
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None
    notes: list[NoteOut] = []


class TicketListOut(BaseModel):
    items: list[TicketOut]
    total: int


def _out(ticket, notes=()) -> TicketOut:
    return TicketOut(
        id=ticket.id,
        subject=ticket.subject,
        body=ticket.body,
        status=ticket.status,
        priority=ticket.priority,
        category=ticket.category,
        workflow_run_id=ticket.workflow_run_id,
        context=ticket.context or {},
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        resolved_at=ticket.resolved_at,
        notes=[
            NoteOut(
                id=n.id, author_kind=n.author_kind, body=n.body, created_at=n.created_at
            )
            for n in notes
        ],
    )


async def _sees_all(user: UserModel) -> bool:
    """Ticket visibility policy: everyone sees and may answer the tickets they raised themselves. Members who
    may view billing (owner and admin) see all of the organization's tickets, because tickets carry billing
    and plan conversations. Nobody else reads or replies on a colleague's ticket, whatever its category."""
    return await has_permission(user, P.BILLING_VIEW)


@router.post("/tickets", response_model=TicketOut)
async def create_ticket(
    body: TicketIn, user: UserModel = Depends(get_user_with_selected_organization)
):
    ticket = await support_service.open_ticket(
        user.selected_organization_id,
        user.id,
        subject=body.subject,
        body=body.body,
        priority=body.priority,
        category=body.category,
        workflow_run_id=body.workflow_run_id,
    )
    await audit.record(
        "support.ticket_created", user=user, target=f"ticket:{ticket.id}"
    )
    return _out(ticket)


@router.get("/tickets", response_model=TicketListOut)
async def list_tickets(
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: UserModel = Depends(get_user_with_selected_organization),
):
    rows, total = await db_client.list_tickets(
        organization_id=user.selected_organization_id,
        created_by=None if await _sees_all(user) else user.id,
        status=status,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return TicketListOut(items=[_out(t) for t, _ in rows], total=total)


async def _own(ticket_id: int, user: UserModel):
    ticket = await db_client.get_ticket(ticket_id, user.selected_organization_id)
    if ticket is None or (ticket.created_by != user.id and not await _sees_all(user)):
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
async def get_ticket(
    ticket_id: int, user: UserModel = Depends(get_user_with_selected_organization)
):
    ticket = await _own(ticket_id, user)
    # Internal notes are for platform staff and never leave this call.
    return _out(
        ticket, await db_client.list_ticket_notes(ticket.id, include_internal=False)
    )


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


@router.post("/tickets/{ticket_id}/replies", response_model=TicketOut)
async def reply(
    ticket_id: int,
    body: ReplyIn,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    ticket = await _own(ticket_id, user)
    if ticket.status == "closed":
        raise HTTPException(
            status_code=409, detail="This ticket is closed. Open a new one."
        )
    await db_client.add_ticket_note(
        ticket.id,
        author_user_id=user.id,
        author_kind="customer",
        internal=False,
        body=support_service.redact(body.body),
    )
    if ticket.status in ("waiting_customer", "resolved"):
        ticket = await db_client.update_ticket(
            ticket.id, status="open", resolved_at=None
        )
    return _out(
        ticket, await db_client.list_ticket_notes(ticket.id, include_internal=False)
    )


class FeedbackIn(BaseModel):
    kind: Literal["feedback", "issue"]
    title: str = Field(min_length=3, max_length=200)
    body: str | None = Field(default=None, max_length=5000)
    severity: Literal["low", "medium", "high"] = "medium"


@router.post("/feedback", status_code=201)
async def send_feedback(
    body: FeedbackIn, user: UserModel = Depends(get_user_with_selected_organization)
):
    """Feedback or an issue from the owner; the platform tracks it with the pilot."""
    item = await db_client.create_pilot_item(
        user.selected_organization_id,
        kind=body.kind,
        title=support_service.redact(body.title),
        body=support_service.redact(body.body or ""),
        severity=body.severity,
        status="open",
        created_by=user.id,
    )
    return {"id": item.id}
