"""Platform approval of organizations.

With ``REQUIRE_ORGANIZATION_APPROVAL`` on, a new organization starts
``pending`` and a superuser approves or rejects it. A superuser can also
suspend an approved organization and restore it later.

Only ``approved`` organizations may use the API or place calls. Enforcement
happens in two places so nothing slips through:

- ``api.services.auth.depends.get_user``: every authenticated request (session,
  API key or WebSocket) whose selected organization isn't approved gets a 403,
  apart from the few routes a blocked user still needs (``get_user_any_status``:
  who am I, sign out, two-factor, switching team).
- ``api.services.quota_service.authorize_workflow_run_start``: every call or
  chat start (telephony, campaigns, embeds, public triggers), including the
  unauthenticated ones.
"""

from dataclasses import dataclass

from loguru import logger

from api import constants
from api.db import db_client

PENDING = "pending"
APPROVED = "approved"
REJECTED = "rejected"
SUSPENDED = "suspended"
STATUSES = (PENDING, APPROVED, REJECTED, SUSPENDED)

# target status -> statuses it may be reached from
_ALLOWED_FROM: dict[str, tuple[str, ...]] = {
    APPROVED: (PENDING, REJECTED, SUSPENDED),
    REJECTED: (PENDING,),
    SUSPENDED: (APPROVED,),
}

BLOCKED_MESSAGES = {
    PENDING: "Your account is awaiting approval. You'll get an email once it's approved.",
    REJECTED: "Your account request wasn't approved. Contact support if you think this is a mistake.",
    SUSPENDED: "Your account is suspended. Contact support to restore access.",
}
UNKNOWN_BLOCKED_MESSAGE = "Your account isn't active. Contact support."


def initial_status() -> str:
    """Status for an organization created right now."""
    return PENDING if constants.REQUIRE_ORGANIZATION_APPROVAL else APPROVED


def blocked_message(status: str | None) -> str:
    return BLOCKED_MESSAGES.get(status or "", UNKNOWN_BLOCKED_MESSAGE)


async def get_status(organization_id: int) -> str | None:
    return await db_client.get_organization_status(organization_id)


class StatusChangeError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass
class StatusChange:
    organization_id: int
    previous: str
    status: str


async def change_status(
    organization_id: int,
    target: str,
    *,
    actor_user_id: int | None,
    reason: str | None = None,
) -> StatusChange:
    """Approve, reject, suspend or restore (approve a suspended) organization."""
    if target not in _ALLOWED_FROM:
        raise StatusChangeError(400, f"Can't set status to {target!r}.")
    current = await db_client.get_organization_status(organization_id)
    if current is None:
        raise StatusChangeError(404, "Organization not found")
    if current == target:
        raise StatusChangeError(409, f"The organization is already {target}.")
    if current not in _ALLOWED_FROM[target]:
        raise StatusChangeError(
            409, f"A {current} organization can't be moved to {target}."
        )
    reason = (reason or "").strip() or None
    if not await db_client.set_organization_status(
        organization_id,
        status=target,
        expected_status=current,
        reason=reason,
        changed_by=actor_user_id,
    ):
        raise StatusChangeError(
            409, "The organization's status just changed. Reload and try again."
        )
    return StatusChange(
        organization_id=organization_id, previous=current, status=target
    )


async def notify_owners(change: StatusChange, reason: str | None = None) -> None:
    """Email the organization's owner and admins. Never raises."""
    from api.services.email import organization_status_email, send_email

    kind = (
        "restored"
        if change.status == APPROVED and change.previous == SUSPENDED
        else change.status
    )
    link = constants.UI_APP_URL.rstrip("/") + "/"
    try:
        recipients = await db_client.get_organization_owner_emails(
            change.organization_id
        )
    except Exception as exc:
        logger.warning(
            f"Couldn't look up owners of org {change.organization_id}: {exc}"
        )
        return
    for email in recipients:
        try:
            await send_email(organization_status_email(email, kind, link, reason))
        except Exception as exc:
            logger.warning(
                f"Couldn't email {kind} notice for org {change.organization_id}: {exc}"
            )
