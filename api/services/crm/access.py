"""Who is acting on CRM records, and which records they may touch.

The route dependency ``crm_actor(permission)`` checks the permission, then builds the
member's record scope from the stored scope or their role's default. Owners and admins
always see everything. Hiding a menu is not the boundary; this is.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from api.db import db_client
from api.db.business_context import current_business_id, set_business, unscoped
from api.db.crm_client import ALL_RECORDS, RecordScope
from api.db.models import UserModel
from api.services.crm import business as business_scope
from api.services.auth.permissions import (
    RECORD_SCOPE_DEFAULTS,
    ROLE_ADMIN,
    ROLE_OWNER,
    SCOPE_ALL,
    SCOPE_ASSIGNED,
    Permission,
    check_permission,
    get_role,
    permissions_for,
)


@dataclass
class CrmActor:
    user: UserModel
    organization_id: int
    role: str | None
    scope: RecordScope
    business_id: int | None = None

    @property
    def user_id(self) -> int:
        return self.user.id

    def can(self, permission: Permission) -> bool:
        if getattr(self.user, "is_superuser", False):
            return True
        return permission in permissions_for(self.role)


async def build_actor(user: UserModel) -> CrmActor:
    organization_id = user.selected_organization_id
    if not organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    role = await get_role(user)
    scope_name = SCOPE_ALL
    if role not in (ROLE_OWNER, ROLE_ADMIN) and not getattr(
        user, "is_superuser", False
    ):
        membership = await db_client.get_organization_membership(
            user.id, organization_id
        )
        stored = membership[1] if membership else None
        scope_name = stored or RECORD_SCOPE_DEFAULTS.get(role or "", SCOPE_ALL)
    scope = ALL_RECORDS
    if scope_name == SCOPE_ASSIGNED:
        scope = RecordScope(
            user_id=user.id,
            staff_ids=await db_client.staff_ids_for_user(organization_id, user.id),
        )
    return CrmActor(user=user, organization_id=organization_id, role=role, scope=scope)


def crm_actor(*permissions: Permission):
    """Route dependency: the user needs any of ``permissions``."""
    from api.services.auth.depends import get_user

    async def dependency(
        request: Request, user: UserModel = Depends(get_user)
    ) -> CrmActor:
        await check_permission(user, *permissions)
        organization_id = user.selected_organization_id
        if not organization_id:
            raise HTTPException(status_code=400, detail="No organization selected")
        # Every CRM route runs inside one business; the data layer enforces it. It must be
        # set before build_actor, which reads business-owned staff rows.
        previous = current_business_id()
        business_id = await business_scope.activate(
            user,
            organization_id,
            request.headers.get(business_scope.BUSINESS_HEADER),
        )
        try:
            actor = await build_actor(user)
            actor.business_id = business_id
            yield actor
        finally:
            # The business must not outlive the request in the same context (tests,
            # long-lived tasks); a new request resolves its own.
            set_business(previous)

    return dependency


def org_actor(*permissions: Permission):
    """Like ``crm_actor`` for settings that belong to the organization, not to one business
    (the external CRM connection): no business is chosen and none is set."""
    from api.services.auth.depends import get_user

    async def dependency(user: UserModel = Depends(get_user)) -> CrmActor:
        await check_permission(user, *permissions)
        if not user.selected_organization_id:
            raise HTTPException(status_code=400, detail="No organization selected")
        with unscoped():
            return await build_actor(user)

    return dependency
