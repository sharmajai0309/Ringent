"""Seeds a platform superuser at startup, so a fresh deployment always has
someone who can approve organizations and reach /api/v1/superuser.

Credentials come from ADMIN_EMAIL/ADMIN_PASSWORD (api/constants.py), which
default to ringsaathi@gmail.com / ring@123 - override both in production.
Idempotent and safe to run on every worker's startup: it only acts when no
superuser exists yet, promoting an existing account with that email or
creating a fresh one.
"""

from loguru import logger

from api import constants
from api.db import db_client
from api.services.auth.account import create_personal_organization
from api.utils.auth import hash_password


async def ensure_default_admin_exists() -> None:
    if not constants.ADMIN_EMAIL or not constants.ADMIN_PASSWORD:
        return
    if await db_client.any_superuser_exists():
        return

    user = await db_client.get_or_create_superuser_with_email(
        constants.ADMIN_EMAIL, hash_password(constants.ADMIN_PASSWORD)
    )
    if user.selected_organization_id is None:
        organization_id = await create_personal_organization(user)
        # The platform admin does not go through the customer first-run steps.
        await db_client.update_organization_profile(
            organization_id, name="Ringent admin", complete=True
        )
    logger.info("Seeded default superuser for {}", user.email)
