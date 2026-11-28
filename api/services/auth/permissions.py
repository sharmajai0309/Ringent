"""Team roles and what each one may do.

Modelled on calling platforms (Exotel, Aircall) and voice-AI builders
(Retell, Vapi):

- **Owner** — the account holder: everything, including billing and handing
  over ownership. One per team.
- **Admin** — runs the workspace: team, numbers, settings, billing, API keys.
- **Developer** — builds agents: agents, tools, knowledge base, models, API
  keys, test calls. No team, billing or telephony changes.
- **Supervisor** — runs operations: campaigns, do-not-call list, calling
  hours, call history and recordings, test calls. Can't change agents.
- **Viewer** — read-only: agents, calls, campaigns and reports.

Business roles, for teams that run their customers in Ringent's CRM:

- **Manager** — runs the business side: every CRM record, staff and shifts,
  assignments, knowledge. No team, billing or telephony changes.
- **Sales** — works the leads given to them (record scope ``assigned``).
- **Front desk** — books and updates appointments and enquiries for everyone,
  without payment details.
- **Staff** (a trainer with a login) — sees the customers and sessions given to
  them and records what happened.

Record scope (``organization_users.record_scope``) narrows CRM reads and writes
to records assigned to the member; ``RECORD_SCOPE_DEFAULTS`` gives it per role.

Routes declare the permission they need (``require_permission``) or, for
whole routers, a read/write pair (``router_guard``). The stored role decides on
every auth provider.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import AsyncIterator, Callable, Iterable

from fastapi import Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError

from api.db import db_client
from api.db.models import UserModel


class Permission(str, Enum):
    AGENTS_VIEW = "agents.view"
    AGENTS_EDIT = "agents.edit"
    AGENTS_TEST = "agents.test"
    CALLS_VIEW = "calls.view"
    CAMPAIGNS_VIEW = "campaigns.view"
    CAMPAIGNS_MANAGE = "campaigns.manage"
    TOOLS_MANAGE = "tools.manage"
    MODELS_MANAGE = "models.manage"
    TELEPHONY_VIEW = "telephony.view"
    TELEPHONY_MANAGE = "telephony.manage"
    COMPLIANCE_MANAGE = "compliance.manage"
    SETTINGS_MANAGE = "settings.manage"
    API_KEYS_MANAGE = "api_keys.manage"
    BILLING_VIEW = "billing.view"
    BILLING_MANAGE = "billing.manage"
    TEAM_VIEW = "team.view"
    TEAM_MANAGE = "team.manage"
    AUDIT_VIEW = "audit.view"
    CRM_CONTACTS_VIEW = "crm.contacts.view"
    CRM_CONTACTS_MANAGE = "crm.contacts.manage"
    # Removing a customer from the CRM (a soft delete: payments and history stay). Not part of day-to-day work.
    CRM_CONTACTS_DELETE = "crm.contacts.delete"
    CRM_LEADS_VIEW = "crm.leads.view"
    CRM_LEADS_MANAGE = "crm.leads.manage"
    CRM_APPOINTMENTS_VIEW = "crm.appointments.view"
    CRM_APPOINTMENTS_MANAGE = "crm.appointments.manage"
    CRM_ACTIVITIES_MANAGE = "crm.activities.manage"
    CRM_ASSIGNMENTS_MANAGE = "crm.assignments.manage"
    # Staff profiles, shifts and time off.
    CRM_STAFF_MANAGE = "crm.staff.manage"
    # Pipeline stages, custom fields, business templates.
    CRM_SETTINGS_MANAGE = "crm.settings.manage"
    # Membership prices and payment status.
    CRM_PAYMENTS_VIEW = "crm.payments.view"
    KNOWLEDGE_READ = "knowledge.read"
    KNOWLEDGE_MANAGE = "knowledge.manage"
    INTEGRATIONS_VIEW = "integrations.view"
    INTEGRATIONS_MANAGE = "integrations.manage"


P = Permission

ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_DEVELOPER = "developer"
ROLE_SUPERVISOR = "supervisor"
ROLE_VIEWER = "viewer"
ROLE_MANAGER = "manager"
ROLE_SALES = "sales"
ROLE_FRONT_DESK = "front_desk"
ROLE_STAFF = "staff"
# A gym trainer: only the members assigned to them or booked with them, never money or settings.
ROLE_TRAINER = "trainer"
ROLES = (
    ROLE_OWNER,
    ROLE_ADMIN,
    ROLE_MANAGER,
    ROLE_DEVELOPER,
    ROLE_SUPERVISOR,
    ROLE_SALES,
    ROLE_FRONT_DESK,
    ROLE_STAFF,
    ROLE_TRAINER,
    ROLE_VIEWER,
)
# Roles an admin may invite, assign and remove; only the owner manages admins.
ADMIN_ASSIGNABLE_ROLES = tuple(r for r in ROLES if r not in (ROLE_OWNER, ROLE_ADMIN))

SCOPE_ALL = "all"
SCOPE_ASSIGNED = "assigned"
RECORD_SCOPES = (SCOPE_ALL, SCOPE_ASSIGNED)
RECORD_SCOPE_DEFAULTS = {
    ROLE_SALES: SCOPE_ASSIGNED,
    ROLE_STAFF: SCOPE_ASSIGNED,
    ROLE_TRAINER: SCOPE_ASSIGNED,
}

_VIEWER = {P.AGENTS_VIEW, P.CALLS_VIEW, P.CAMPAIGNS_VIEW, P.TEAM_VIEW}
_CRM_WORK = {
    P.CRM_CONTACTS_VIEW,
    P.CRM_CONTACTS_MANAGE,
    P.CRM_LEADS_VIEW,
    P.CRM_LEADS_MANAGE,
    P.CRM_APPOINTMENTS_VIEW,
    P.CRM_APPOINTMENTS_MANAGE,
    P.CRM_ACTIVITIES_MANAGE,
    P.KNOWLEDGE_READ,
}

ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    ROLE_OWNER: frozenset(Permission),
    ROLE_ADMIN: frozenset(Permission),
    ROLE_DEVELOPER: frozenset(
        _VIEWER
        | {
            P.AGENTS_EDIT,
            P.AGENTS_TEST,
            P.TOOLS_MANAGE,
            P.MODELS_MANAGE,
            P.TELEPHONY_VIEW,
            P.API_KEYS_MANAGE,
            P.KNOWLEDGE_READ,
            P.KNOWLEDGE_MANAGE,
            P.INTEGRATIONS_VIEW,
        }
    ),
    ROLE_SUPERVISOR: frozenset(
        _VIEWER
        | {
            P.AGENTS_TEST,
            P.CAMPAIGNS_MANAGE,
            P.COMPLIANCE_MANAGE,
            P.TELEPHONY_VIEW,
            P.BILLING_VIEW,
        }
    ),
    ROLE_VIEWER: frozenset(_VIEWER),
    ROLE_MANAGER: frozenset(
        _VIEWER
        | _CRM_WORK
        | {
            P.AGENTS_TEST,
            P.CRM_ASSIGNMENTS_MANAGE,
            P.CRM_CONTACTS_DELETE,
            P.CRM_STAFF_MANAGE,
            P.CRM_SETTINGS_MANAGE,
            P.CRM_PAYMENTS_VIEW,
            P.KNOWLEDGE_MANAGE,
            P.INTEGRATIONS_VIEW,
        }
    ),
    ROLE_SALES: frozenset({P.AGENTS_VIEW, P.CALLS_VIEW, P.TEAM_VIEW} | _CRM_WORK),
    ROLE_FRONT_DESK: frozenset({P.AGENTS_VIEW, P.CALLS_VIEW, P.TEAM_VIEW} | _CRM_WORK),
    ROLE_STAFF: frozenset(
        {
            P.TEAM_VIEW,
            P.CRM_CONTACTS_VIEW,
            P.CRM_APPOINTMENTS_VIEW,
            P.CRM_ACTIVITIES_MANAGE,
            P.KNOWLEDGE_READ,
        }
    ),
    # Sees and runs their own sessions; the record scope keeps them to their own members.
    ROLE_TRAINER: frozenset(
        {
            P.TEAM_VIEW,
            P.CRM_CONTACTS_VIEW,
            P.CRM_APPOINTMENTS_VIEW,
            P.CRM_APPOINTMENTS_MANAGE,
            P.CRM_ACTIVITIES_MANAGE,
            P.KNOWLEDGE_READ,
        }
    ),
}


def permissions_for(role: str | None) -> frozenset[Permission]:
    return ROLE_PERMISSIONS.get(role or "", frozenset())


def role_rank(role: str | None) -> int:
    """Higher is more privileged; non-members are -1."""
    return {
        ROLE_OWNER: 4,
        ROLE_ADMIN: 3,
        ROLE_MANAGER: 2,
        ROLE_DEVELOPER: 2,
        ROLE_SUPERVISOR: 2,
        ROLE_SALES: 1,
        ROLE_FRONT_DESK: 1,
        ROLE_STAFF: 1,
        ROLE_TRAINER: 1,
        ROLE_VIEWER: 1,
    }.get(role or "", -1)


async def get_role(user: UserModel) -> str | None:
    """The user's role in their selected organization (cached on the user)."""
    cached = getattr(user, "_team_role", None)
    if cached is not None:
        return cached or None
    if getattr(user, "is_superuser", False):
        role: str | None = ROLE_OWNER
    elif not user.selected_organization_id:
        role = None
    else:
        role = await db_client.get_organization_member_role(
            user.id, user.selected_organization_id
        )
    try:
        user._team_role = role or ""
    except (AttributeError, TypeError):
        pass
    return role


async def has_permission(user: UserModel, *permissions: Permission) -> bool:
    """True if the user holds any of ``permissions``."""
    granted = permissions_for(await get_role(user))
    return any(p in granted for p in permissions)


def _deny(permissions: Iterable[Permission]) -> HTTPException:
    names = ", ".join(p.value for p in permissions)
    return HTTPException(
        status_code=403,
        detail=f"Your role doesn't allow this ({names}). Ask your team owner or an admin.",
    )


async def check_permission(user: UserModel, *permissions: Permission) -> None:
    if not await has_permission(user, *permissions):
        raise _deny(permissions)


def require_permission(*permissions: Permission):
    """Route dependency: the authenticated user needs any of ``permissions``."""
    from api.services.auth.depends import get_user

    async def dependency(user: UserModel = Depends(get_user)) -> UserModel:
        await check_permission(user, *permissions)
        return user

    return dependency


def router_guard(
    *,
    read: Permission | tuple[Permission, ...] | None,
    write: Permission | tuple[Permission, ...],
    rules: dict[tuple[str, str], Permission | tuple[Permission, ...] | None]
    | None = None,
    require_member: bool = True,
    audit_writes: "Callable[[str], str] | None" = None,
    audit_failures_as: str | None = None,
):
    """Router dependency: GET/HEAD need ``read``, other methods ``write``.

    ``rules`` overrides individual routes by (METHOD, path template relative to
    /api/v1), e.g. ``("POST", "/workflow/{workflow_id}/validate")``. A value of
    None means the route only needs an authenticated member (or, with
    ``require_member=False``, just an authenticated user).

    ``audit_writes`` names the audit action of every write, with its outcome.
    ``audit_failures_as`` is for routers whose handlers record their own successes: only
    refused and failed writes are recorded, under this name.
    """
    from api.services.auth.depends import get_user

    compiled = {
        (method.upper(), re.sub(r"/+$", "", path)): value
        for (method, path), value in (rules or {}).items()
    }

    def _as_tuple(value) -> tuple[Permission, ...]:
        if value is None:
            return ()
        return value if isinstance(value, tuple) else (value,)

    async def dependency(request: Request, user: UserModel = Depends(get_user)) -> None:
        from api.services.security import rate_limit

        # Every authenticated API call counts against the user's request rate.
        user_id = getattr(user, "id", None)
        if user_id is not None:
            await rate_limit.enforce(rate_limit.API_PER_USER, str(user_id))
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        path = re.sub(r"^/api/v1", "", path).rstrip("/")
        method = request.method.upper()
        key = (method, path)
        if key in compiled:
            needed = _as_tuple(compiled[key])
        else:
            needed = _as_tuple(read if method in ("GET", "HEAD") else write)
        if needed:
            await check_permission(user, *needed)
        elif require_member and await get_role(user) is None:
            raise HTTPException(
                status_code=403, detail="You're not a member of this team."
            )

    if audit_writes is None and audit_failures_as is None:
        return dependency

    async def audited_dependency(
        request: Request, user: UserModel = Depends(get_user)
    ) -> AsyncIterator[None]:
        """Records what happened, once it has. Refused by the guard counts too: writing
        the audit entry before the handler ran made a failed change look like one that
        succeeded."""
        from api.services.security import audit

        method = request.method.upper()
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        path = re.sub(r"^/api/v1", "", path).rstrip("/")
        writing = method not in ("GET", "HEAD", "OPTIONS")

        async def record(outcome: str, status: int | None) -> None:
            if not writing:
                return
            action = audit_writes(path) if audit_writes else audit_failures_as
            if outcome == audit.SUCCEEDED and audit_writes is None:
                return  # the handler records its own success, with the resource
            await audit.record(
                action,
                user=user,
                details={"method": method, "path": path, "status": status},
                outcome=outcome,
                request=request,
            )

        try:
            await dependency(request, user)
            yield
        except HTTPException as e:
            await record(
                audit.FAILED if e.status_code >= 500 else audit.REJECTED, e.status_code
            )
            raise
        except RequestValidationError:
            await record(audit.REJECTED, 422)
            raise
        except Exception:
            await record(audit.FAILED, 500)
            raise
        else:
            await record(audit.SUCCEEDED, None)

    return audited_dependency
