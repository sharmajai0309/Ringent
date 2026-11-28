"""Which business a request is for, and whether this member may open it.

The web app sends ``X-Business-Id`` with every business-level request. This module checks
the id belongs to the member's organization, is active and is one the member was assigned
to (owners, admins and platform superusers may open every business), then sets it as the
current business so the data layer's scope hooks (``api.db.business_scope``) apply.
A member with exactly one business and no header gets that business, so single-business
accounts and older clients keep working; with several businesses the header is required.
"""

from __future__ import annotations

from fastapi import HTTPException

from api.db import db_client
from api.db.business_context import set_business
from api.db.models import UserModel
from api.services.auth.permissions import ROLE_ADMIN, ROLE_OWNER, get_role

BUSINESS_HEADER = "x-business-id"


async def _sees_all(user: UserModel) -> bool:
    if getattr(user, "is_superuser", False):
        return True
    return await get_role(user) in (ROLE_OWNER, ROLE_ADMIN)


async def accessible_businesses(user: UserModel, organization_id: int):
    all_access = await _sees_all(user)
    return await db_client.list_business_workspaces(
        organization_id, user_id=None if all_access else user.id
    )


async def resolve_business(
    user: UserModel, organization_id: int, header_value: str | None
) -> int:
    """Return the business id this request runs for, or raise a clear 4xx."""
    businesses = await accessible_businesses(user, organization_id)
    if header_value:
        try:
            wanted = int(header_value)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="X-Business-Id must be a number."
            )
        if any(b.id == wanted for b in businesses):
            return wanted
        # Same answer for "does not exist", "not yours" and "not assigned to you".
        raise HTTPException(status_code=404, detail="Business not found.")
    if len(businesses) == 1:
        return businesses[0].id
    if not businesses:
        raise HTTPException(
            status_code=409,
            detail={"code": "no_business", "message": "Create a business first."},
        )
    raise HTTPException(
        status_code=400,
        detail={
            "code": "business_required",
            "message": "Choose a business (X-Business-Id).",
        },
    )


async def activate(
    user: UserModel, organization_id: int, header_value: str | None
) -> int:
    business_id = await resolve_business(user, organization_id, header_value)
    set_business(business_id)
    return business_id
