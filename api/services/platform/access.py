"""Who may use the platform admin area, checked on the server for every request.

``is_superuser`` is a full platform admin. ``users.platform_role`` gives narrower access to people
who are not: ``support`` (read everything, answer tickets, record pilot issues) and ``viewer``
(read only). Being an owner or admin of an organization gives none of this.
"""

from typing import Literal

from fastapi import Depends, HTTPException

from api.db.models import UserModel
from api.services.auth.depends import get_user

Level = Literal["read", "support", "admin"]
_RANK = {"read": 1, "support": 2, "admin": 3}
_ROLE_RANK = {"viewer": 1, "support": 2}


def platform_level(user: UserModel) -> int:
    if user.is_superuser:
        return 3
    return _ROLE_RANK.get(getattr(user, "platform_role", None) or "", 0)


def platform_access(level: Level):
    async def dependency(user: UserModel = Depends(get_user)) -> UserModel:
        if platform_level(user) < _RANK[level]:
            raise HTTPException(status_code=403, detail="Platform access required.")
        return user

    return Depends(dependency)
