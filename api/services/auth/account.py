"""Email/password account flows for local auth: email verification, password
reset, and team invites and membership."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode

import redis.asyncio as aioredis
from loguru import logger

from api import constants
from api.db import db_client
from api.db.models import OrganizationInviteModel, UserModel
from api.services import account_type as account_types
from api.services import organization_status
from api.services.auth.permissions import (
    ADMIN_ASSIGNABLE_ROLES,
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_VIEWER,
    ROLES,
)
from api.services.email import (
    EmailError,
    invite_email,
    password_reset_email,
    send_email,
    verification_email,
)
from api.services.organization_bootstrap import ensure_organization_bootstrapped
from api.services.platform import plans
from api.utils.auth import (
    PURPOSE_RESET_PASSWORD,
    PURPOSE_VERIFY_EMAIL,
    RESET_PASSWORD_TTL,
    VERIFY_EMAIL_TTL,
    create_purpose_token,
    decode_purpose_token,
    hash_password,
    password_fingerprint,
)

INVITE_TTL = timedelta(days=7)

# Team roles and their permissions live in api.services.auth.permissions.
# The owner manages admins and ownership; admins manage everyone else.
MANAGER_ROLES = (ROLE_OWNER, ROLE_ADMIN)
DEFAULT_INVITE_ROLE = ROLE_VIEWER
# One email of each kind per address per window, so the endpoints can't be
# used to flood someone's inbox.
EMAIL_COOLDOWN_SECONDS = 60


class AccountError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


_redis: Optional[aioredis.Redis] = None


async def _get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = await aioredis.from_url(constants.REDIS_URL, decode_responses=True)
    return _redis


async def _claim_email_slot(kind: str, email: str) -> bool:
    """False while an email of this kind went to this address recently."""
    try:
        redis = await _get_redis()
        key = f"email_cooldown:{kind}:{email.lower()}"
        return bool(await redis.set(key, "1", nx=True, ex=EMAIL_COOLDOWN_SECONDS))
    except Exception:
        logger.exception("Email cooldown check failed; sending anyway")
        return True


def _ui_link(path: str, token: str) -> str:
    return f"{constants.UI_APP_URL.rstrip('/')}{path}?{urlencode({'token': token})}"


def _hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verification_required() -> bool:
    return constants.AUTH_PROVIDER == "local" and constants.REQUIRE_EMAIL_VERIFICATION


# ---------------------------------------------------------------------------
# Organizations
# ---------------------------------------------------------------------------


async def create_personal_organization(
    user: UserModel, account_type: str = account_types.DEFAULT
) -> int:
    """Create the user's own organization and select it. Returns its id."""
    organization, _ = await db_client.get_or_create_organization_by_provider_id(
        org_provider_id=f"org_{user.provider_id}",
        user_id=user.id,
        status=organization_status.initial_status(),
        account_type=account_type,
    )
    await db_client.add_user_to_organization(user.id, organization.id, role=ROLE_OWNER)
    await db_client.update_user_selected_organization(user.id, organization.id)
    await ensure_organization_bootstrapped(organization.id, created_by=user.provider_id)
    return organization.id


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------


async def send_verification_email(
    user: UserModel, *, rate_limited: bool = True
) -> None:
    if not user.email or user.email_verified_at is not None:
        return
    if rate_limited and not await _claim_email_slot("verify", user.email):
        raise AccountError(
            429, "A verification email was just sent. Try again in a minute."
        )
    token = create_purpose_token(
        PURPOSE_VERIFY_EMAIL, VERIFY_EMAIL_TTL, sub=str(user.id), email=user.email
    )
    try:
        await send_email(
            verification_email(user.email, _ui_link("/auth/verify-email", token))
        )
    except EmailError:
        logger.exception("Could not send verification email to user {}", user.id)
        raise AccountError(502, "Couldn't send the email. Please try again later.")


async def verify_email(token: str) -> UserModel:
    claims = decode_purpose_token(PURPOSE_VERIFY_EMAIL, token)
    if not claims:
        raise AccountError(400, "This verification link is invalid or has expired.")
    user = await db_client.get_user_by_id(int(claims["sub"]))
    # The link proves ownership of the address it was sent to, not of a later one.
    if (
        user is None
        or (user.email or "").lower() != str(claims.get("email", "")).lower()
    ):
        raise AccountError(400, "This verification link is invalid or has expired.")
    await db_client.mark_user_email_verified(user.id)
    return user


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------


async def request_password_reset(email: str) -> None:
    """Email a reset link if the account exists. Silent either way, so the
    endpoint can't be used to find out who has an account."""
    user = await db_client.get_user_by_email(email)
    if user is None or not user.email or not user.password_hash:
        return
    if not await _claim_email_slot("reset", user.email):
        return
    token = create_purpose_token(
        PURPOSE_RESET_PASSWORD,
        RESET_PASSWORD_TTL,
        sub=str(user.id),
        pwh=password_fingerprint(user.password_hash),
    )
    try:
        await send_email(
            password_reset_email(user.email, _ui_link("/auth/reset-password", token))
        )
    except EmailError:
        logger.exception("Could not send password reset email to user {}", user.id)


async def reset_password(token: str, new_password: str) -> UserModel:
    claims = decode_purpose_token(PURPOSE_RESET_PASSWORD, token)
    user = await db_client.get_user_by_id(int(claims["sub"])) if claims else None
    # The fingerprint makes the link single-use: it stops matching once the
    # password changes.
    if user is None or claims.get("pwh") != password_fingerprint(user.password_hash):
        raise AccountError(400, "This reset link is invalid or has expired.")
    password_hash = hash_password(new_password)
    await db_client.update_user_password(user.id, password_hash)
    # Receiving the link proves the user owns the address.
    await db_client.mark_user_email_verified(user.id)
    user.password_hash = password_hash
    user.email_verified_at = user.email_verified_at or datetime.now(timezone.utc)
    return user


# ---------------------------------------------------------------------------
# Invites
# ---------------------------------------------------------------------------


@dataclass
class InviteDetails:
    email: str
    invited_by: Optional[str]
    organization_id: int


async def require_role(
    user: UserModel, organization_id: int, allowed: tuple[str, ...]
) -> str:
    """The user's role, if it is one of ``allowed``; 403 otherwise."""
    role = await db_client.get_organization_member_role(user.id, organization_id)
    if role not in allowed:
        raise AccountError(403, "Only the team owner or an admin can do this.")
    return role


async def create_invite(
    *,
    organization_id: int,
    inviter: UserModel,
    email: str,
    role: str = DEFAULT_INVITE_ROLE,
) -> OrganizationInviteModel:
    if role not in ROLES or role == ROLE_OWNER:
        raise AccountError(400, "Pick a team role other than owner for the invite.")
    inviter_role = await require_role(inviter, organization_id, MANAGER_ROLES)
    if role not in ADMIN_ASSIGNABLE_ROLES and inviter_role != ROLE_OWNER:
        raise AccountError(403, "Only the team owner can invite admins.")
    try:
        await plans.assert_can_add_member(organization_id)
    except plans.PlanError as e:
        raise AccountError(e.status_code, e.message) from e
    email = email.strip().lower()
    existing = await db_client.get_user_by_email(email)
    if existing is not None and await db_client.is_user_member_of_organization(
        existing.id, organization_id
    ):
        raise AccountError(409, "This person is already a member of your team.")
    if not await _claim_email_slot(f"invite:{organization_id}", email):
        raise AccountError(
            429, "An invite was just sent to this address. Try again in a minute."
        )

    token = secrets.token_urlsafe(32)
    invite = await db_client.create_organization_invite(
        organization_id=organization_id,
        email=email,
        token_hash=_hash_invite_token(token),
        role=role,
        invited_by=inviter.id,
        expires_at=datetime.now(timezone.utc) + INVITE_TTL,
    )
    inviter_name = inviter.email or "A teammate"
    try:
        await send_email(
            invite_email(email, inviter_name, _ui_link("/auth/invite", token))
        )
    except EmailError:
        logger.exception("Could not send invite email for invite {}", invite.id)
        await db_client.revoke_organization_invite(invite.id, organization_id)
        raise AccountError(
            502, "Couldn't send the invite email. Please try again later."
        )
    return invite


async def _get_open_invite(token: str) -> OrganizationInviteModel:
    invite = await db_client.get_organization_invite_by_token_hash(
        _hash_invite_token(token)
    )
    if (
        invite is None
        or invite.accepted_at is not None
        or invite.revoked_at is not None
        or invite.expires_at <= datetime.now(timezone.utc)
    ):
        raise AccountError(404, "This invite is invalid, expired or was already used.")
    return invite


async def get_invite_details(token: str) -> InviteDetails:
    invite = await _get_open_invite(token)
    inviter = invite.invited_by_user
    return InviteDetails(
        email=invite.email,
        invited_by=inviter.email if inviter is not None else None,
        organization_id=invite.organization_id,
    )


async def accept_invite(user: UserModel, token: str) -> int:
    """Join the invite's organization and switch to it. Returns its id."""
    invite = await _get_open_invite(token)
    if (user.email or "").lower() != invite.email.lower():
        raise AccountError(
            403,
            f"This invite is for {invite.email}. Sign in with that email to accept it.",
        )
    try:
        await plans.assert_can_add_member(invite.organization_id)
    except plans.PlanError as e:
        raise AccountError(e.status_code, e.message) from e
    if not await db_client.mark_organization_invite_accepted(invite.id):
        raise AccountError(404, "This invite is invalid, expired or was already used.")
    await db_client.add_user_to_organization(
        user.id,
        invite.organization_id,
        role=invite.role if invite.role in ROLES else DEFAULT_INVITE_ROLE,
    )
    await db_client.update_user_selected_organization(user.id, invite.organization_id)
    # The invite went to this address, so the user owns it.
    await db_client.mark_user_email_verified(user.id)
    user.email_verified_at = user.email_verified_at or datetime.now(timezone.utc)
    user.selected_organization_id = invite.organization_id
    return invite.organization_id


async def revoke_invite(organization_id: int, actor: UserModel, invite_id: int) -> None:
    await require_role(actor, organization_id, MANAGER_ROLES)
    if not await db_client.revoke_organization_invite(invite_id, organization_id):
        raise AccountError(404, "Invite not found")


# ---------------------------------------------------------------------------
# Membership
# ---------------------------------------------------------------------------


async def _leave(user_id: int, organization_id: int) -> None:
    """Drop the membership and make sure the user still has a workspace."""
    await db_client.remove_user_from_organization(user_id, organization_id)
    # Their CRM records go back to the team; a manager sees and reassigns them.
    await db_client.reassign_crm_records(organization_id, user_id, None)
    user = await db_client.get_user_by_id(user_id)
    if user is not None and user.selected_organization_id == organization_id:
        # Move them to another organization they belong to, or give them a
        # fresh one, so their next sign-in still has a workspace.
        remaining = await db_client.get_user_organization_ids(user_id)
        if remaining:
            await db_client.update_user_selected_organization(user_id, remaining[0])
        else:
            await create_personal_organization(user)


async def remove_member(
    *, organization_id: int, actor: UserModel, user_id: int
) -> None:
    if user_id == actor.id:
        raise AccountError(400, 'Use "Leave team" to remove yourself.')
    actor_role = await require_role(actor, organization_id, MANAGER_ROLES)
    target_role = await db_client.get_organization_member_role(user_id, organization_id)
    if target_role is None:
        raise AccountError(404, "Member not found")
    if target_role == ROLE_OWNER:
        raise AccountError(403, "The team owner can't be removed.")
    if target_role == ROLE_ADMIN and actor_role != ROLE_OWNER:
        raise AccountError(403, "Only the team owner can remove an admin.")
    await _leave(user_id, organization_id)


async def change_member_role(
    *, organization_id: int, actor: UserModel, user_id: int, role: str
) -> None:
    """The owner can give any role; making someone the owner hands over
    ownership and the previous owner becomes an admin. Admins can move
    people between developer, supervisor and viewer."""
    if role not in ROLES:
        raise AccountError(400, f"Role must be one of: {', '.join(ROLES)}.")
    actor_role = await require_role(actor, organization_id, MANAGER_ROLES)
    if user_id == actor.id:
        raise AccountError(400, "Make someone else the owner to change your own role.")
    target_role = await db_client.get_organization_member_role(user_id, organization_id)
    if target_role is None:
        raise AccountError(404, "Member not found")
    if actor_role != ROLE_OWNER and (
        target_role not in ADMIN_ASSIGNABLE_ROLES or role not in ADMIN_ASSIGNABLE_ROLES
    ):
        raise AccountError(403, "Only the team owner can manage admins and ownership.")
    if role == ROLE_OWNER:
        if not await db_client.transfer_organization_ownership(
            organization_id, actor.id, user_id
        ):
            raise AccountError(404, "Member not found")
    else:
        await db_client.set_organization_member_role(user_id, organization_id, role)


async def leave_team(user: UserModel, organization_id: int) -> None:
    role = await db_client.get_organization_member_role(user.id, organization_id)
    if role is None:
        raise AccountError(404, "You're not a member of this team.")
    if role == ROLE_OWNER:
        raise AccountError(
            400, "Make someone else the owner before you leave the team."
        )
    await _leave(user.id, organization_id)


async def switch_organization(user: UserModel, organization_id: int) -> None:
    if not await db_client.is_user_member_of_organization(user.id, organization_id):
        raise AccountError(404, "Organization not found")
    await db_client.update_user_selected_organization(user.id, organization_id)
    user.selected_organization_id = organization_id
