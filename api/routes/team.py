"""Team management for local (email/password) auth: members, invites, and
switching between the organizations a user belongs to."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

from api.db import db_client
from api.db.models import UserModel
from api.services.auth import account
from api.services.auth.account import AccountError
from api.services.auth.depends import (
    get_user_any_status,
    get_user_with_selected_organization,
    require_local_auth,
)
from api.services.auth.permissions import RECORD_SCOPE_DEFAULTS, SCOPE_ALL
from api.services.security import audit, rate_limit

router = APIRouter(
    prefix="/organizations",
    tags=["team"],
    dependencies=[Depends(require_local_auth)],
)


TeamRole = Literal[
    "owner",
    "admin",
    "manager",
    "developer",
    "supervisor",
    "sales",
    "front_desk",
    "staff",
    "trainer",
    "viewer",
]
InvitableRole = Literal[
    "admin",
    "manager",
    "developer",
    "supervisor",
    "sales",
    "front_desk",
    "staff",
    "trainer",
    "viewer",
]
RecordScope = Literal["all", "assigned"]


class TeamMemberResponse(BaseModel):
    id: int
    email: str | None
    email_verified: bool
    is_you: bool
    role: TeamRole
    # CRM records this member sees: all, or only those assigned to them.
    record_scope: RecordScope = "all"
    record_scope_is_default: bool = True


class TeamInviteResponse(BaseModel):
    id: int
    email: str
    role: TeamRole
    created_at: datetime | None
    expires_at: datetime


class TeamResponse(BaseModel):
    members: list[TeamMemberResponse]
    invites: list[TeamInviteResponse]
    # The caller's role, so the UI shows only what they may do.
    your_role: TeamRole


class CreateInviteRequest(BaseModel):
    email: EmailStr
    role: InvitableRole = "viewer"


class BulkInviteRequest(BaseModel):
    emails: list[EmailStr] = Field(min_length=1, max_length=50)
    role: InvitableRole = "viewer"


class BulkInviteFailure(BaseModel):
    email: str
    error: str


class BulkInviteResponse(BaseModel):
    sent: list[TeamInviteResponse]
    failed: list[BulkInviteFailure]


class RecordScopeRequest(BaseModel):
    # None goes back to the role's default.
    record_scope: RecordScope | None


class ChangeRoleRequest(BaseModel):
    role: TeamRole


class OrganizationMembershipResponse(BaseModel):
    id: int
    # Organizations have no name of their own; they're labelled by their
    # owner.
    label: str
    member_count: int
    selected: bool
    your_role: TeamRole
    # Platform approval: pending, approved, rejected or suspended. Only
    # approved teams can be used.
    status: str = "approved"


class SwitchOrganizationRequest(BaseModel):
    organization_id: int


def _http_error(error: AccountError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=error.detail)


def _invite_response(invite) -> TeamInviteResponse:
    return TeamInviteResponse(
        id=invite.id,
        email=invite.email,
        role=invite.role or "viewer",
        created_at=invite.created_at,
        expires_at=invite.expires_at,
    )


@router.get("/team", response_model=TeamResponse)
async def get_team(user: UserModel = Depends(get_user_with_selected_organization)):
    organization_id = user.selected_organization_id
    members = await db_client.get_organization_members(organization_id)
    scopes = await db_client.get_organization_member_scopes(organization_id)
    your_role = next((role for m, role in members if m.id == user.id), "viewer")
    # Members see who is on the team, but pending invites only matter to the
    # people who can manage them.
    invites = (
        await db_client.list_pending_organization_invites(organization_id)
        if your_role in account.MANAGER_ROLES
        else []
    )
    return TeamResponse(
        members=[
            TeamMemberResponse(
                id=m.id,
                email=m.email,
                email_verified=m.email_verified_at is not None,
                is_you=m.id == user.id,
                role=role,
                record_scope=scopes.get(m.id)
                or RECORD_SCOPE_DEFAULTS.get(role, SCOPE_ALL),
                record_scope_is_default=scopes.get(m.id) is None,
            )
            for m, role in members
        ],
        invites=[_invite_response(i) for i in invites],
        your_role=your_role,
    )


@router.post("/team/invites", response_model=TeamInviteResponse)
async def invite_member(
    request: CreateInviteRequest,
    http_request: Request,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    await rate_limit.enforce(
        rate_limit.INVITES_PER_ORG,
        str(user.selected_organization_id),
        "Too many invites sent today. Try again tomorrow.",
    )
    try:
        invite = await account.create_invite(
            organization_id=user.selected_organization_id,
            inviter=user,
            email=request.email,
            role=request.role,
        )
    except AccountError as e:
        raise _http_error(e)
    await audit.record(
        audit.INVITE_SENT,
        user=user,
        target=invite.email,
        details={"role": request.role},
        request=http_request,
    )
    return _invite_response(invite)


@router.post("/team/invites/bulk", response_model=BulkInviteResponse)
async def invite_members(
    request: BulkInviteRequest,
    http_request: Request,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    """One invite per address, each checked and rate-limited like a single invite.
    One address failing does not stop the others."""
    sent: list[TeamInviteResponse] = []
    failed: list[BulkInviteFailure] = []
    for email in dict.fromkeys(e.lower() for e in request.emails):
        try:
            await rate_limit.enforce(
                rate_limit.INVITES_PER_ORG,
                str(user.selected_organization_id),
                "Too many invites sent today. Try again tomorrow.",
            )
            invite = await account.create_invite(
                organization_id=user.selected_organization_id,
                inviter=user,
                email=email,
                role=request.role,
            )
        except AccountError as e:
            if e.status_code == 403:
                raise _http_error(e)
            failed.append(BulkInviteFailure(email=email, error=e.detail))
            continue
        except HTTPException as e:
            failed.append(BulkInviteFailure(email=email, error=str(e.detail)))
            break
        await audit.record(
            audit.INVITE_SENT,
            user=user,
            target=invite.email,
            details={"role": request.role, "bulk": True},
            request=http_request,
        )
        sent.append(_invite_response(invite))
    return BulkInviteResponse(sent=sent, failed=failed)


@router.put("/team/members/{user_id}/record-scope", status_code=204)
async def change_member_record_scope(
    user_id: int,
    request: RecordScopeRequest,
    http_request: Request,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    organization_id = user.selected_organization_id
    try:
        await account.require_role(user, organization_id, account.MANAGER_ROLES)
    except AccountError as e:
        raise _http_error(e)
    if not await db_client.set_organization_member_record_scope(
        user_id, organization_id, request.record_scope
    ):
        raise HTTPException(status_code=404, detail="Member not found")
    await audit.record(
        audit.ROLE_CHANGED,
        user=user,
        target=await _member_label(user_id),
        details={"record_scope": request.record_scope or "role default"},
        request=http_request,
    )


@router.delete("/team/invites/{invite_id}", status_code=204)
async def revoke_invite(
    invite_id: int,
    http_request: Request,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    try:
        await account.revoke_invite(user.selected_organization_id, user, invite_id)
    except AccountError as e:
        raise _http_error(e)
    await audit.record(
        audit.INVITE_CANCELLED,
        user=user,
        target=f"invite {invite_id}",
        request=http_request,
    )


async def _member_label(user_id: int) -> str:
    member = await db_client.get_user_by_id(user_id)
    return (member.email if member is not None else None) or f"user {user_id}"


@router.delete("/team/members/{user_id}", status_code=204)
async def remove_member(
    user_id: int,
    http_request: Request,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    label = await _member_label(user_id)
    try:
        await account.remove_member(
            organization_id=user.selected_organization_id, actor=user, user_id=user_id
        )
    except AccountError as e:
        raise _http_error(e)
    await audit.record(
        audit.MEMBER_REMOVED, user=user, target=label, request=http_request
    )


@router.patch("/team/members/{user_id}", status_code=204)
async def change_member_role(
    user_id: int,
    request: ChangeRoleRequest,
    http_request: Request,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    previous = await db_client.get_organization_member_role(
        user_id, user.selected_organization_id
    )
    try:
        await account.change_member_role(
            organization_id=user.selected_organization_id,
            actor=user,
            user_id=user_id,
            role=request.role,
        )
    except AccountError as e:
        raise _http_error(e)
    await audit.record(
        audit.OWNERSHIP_TRANSFERRED if request.role == "owner" else audit.ROLE_CHANGED,
        user=user,
        target=await _member_label(user_id),
        details={"from": previous, "to": request.role},
        request=http_request,
    )


@router.post("/team/leave", status_code=204)
async def leave_team(
    http_request: Request,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    organization_id = user.selected_organization_id
    try:
        await account.leave_team(user, organization_id)
    except AccountError as e:
        raise _http_error(e)
    await audit.record(
        audit.MEMBER_LEFT,
        user=user,
        organization_id=organization_id,
        request=http_request,
    )


@router.get("/memberships", response_model=list[OrganizationMembershipResponse])
async def list_memberships(user: UserModel = Depends(get_user_any_status)):
    memberships = []
    organization_ids = await db_client.get_user_organization_ids(user.id)
    statuses = await db_client.get_organization_statuses(organization_ids)
    for organization_id in organization_ids:
        members = await db_client.get_organization_members(organization_id)
        owner = next((m.email for m, role in members if role == "owner"), None)
        your_role = next((role for m, role in members if m.id == user.id), "viewer")
        memberships.append(
            OrganizationMembershipResponse(
                id=organization_id,
                label=f"{owner}'s team" if owner else f"Team {organization_id}",
                member_count=len(members),
                selected=organization_id == user.selected_organization_id,
                your_role=your_role,
                status=statuses.get(organization_id, "approved"),
            )
        )
    return memberships


@router.post("/memberships/switch", status_code=204)
async def switch_organization(
    request: SwitchOrganizationRequest, user: UserModel = Depends(get_user_any_status)
):
    try:
        await account.switch_organization(user, request.organization_id)
    except AccountError as e:
        raise _http_error(e)
