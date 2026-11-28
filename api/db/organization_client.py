from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import delete, exists, func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.future import select

from api.db.base_client import BaseDBClient
from api.db.models import (
    APIKeyModel,
    OrganizationModel,
    PlatformSettingModel,
    UserModel,
    organization_users_association,
)
from api.utils.api_key import generate_api_key


class OrganizationClient(BaseDBClient):
    async def get_organization_by_id(
        self, organization_id: int
    ) -> Optional[OrganizationModel]:
        """Get an organization by its ID."""
        async with self.async_session() as session:
            result = await session.execute(
                select(OrganizationModel).where(OrganizationModel.id == organization_id)
            )
            return result.scalars().first()

    async def get_organization_users(self, organization_id: int) -> list[UserModel]:
        """Get all users linked to an organization (many-to-many)."""
        async with self.async_session() as session:
            result = await session.execute(
                select(UserModel)
                .join(
                    organization_users_association,
                    organization_users_association.c.user_id == UserModel.id,
                )
                .where(
                    organization_users_association.c.organization_id == organization_id
                )
                .order_by(UserModel.id)
            )
            return list(result.scalars().all())

    async def get_or_create_organization_by_provider_id(
        self,
        org_provider_id: str,
        user_id: int,
        status: str = "approved",
        account_type: str = "developer",
    ) -> tuple[OrganizationModel, bool]:
        """Get an existing organization by provider_id or create a new one.

        ``status`` and ``account_type`` only apply when the organization is created.

        Returns:
            A tuple of (organization, was_created) where was_created is True if the organization
            was created in this call, False if it already existed.
        """
        async with self.async_session() as session:
            # First try to get existing organization
            result = await session.execute(
                select(OrganizationModel).where(
                    OrganizationModel.provider_id == org_provider_id
                )
            )
            organization = result.scalars().first()

            if organization is None:
                # Use PostgreSQL's INSERT ... ON CONFLICT DO NOTHING
                # This is atomic and handles race conditions at the database level

                stmt = insert(OrganizationModel.__table__).values(
                    provider_id=org_provider_id,
                    created_at=datetime.now(timezone.utc),
                    status=status,
                    account_type=account_type,
                )
                # ON CONFLICT DO NOTHING - if another request already inserted, this becomes a no-op
                stmt = stmt.on_conflict_do_nothing(index_elements=["provider_id"])

                result = await session.execute(stmt)
                await session.commit()

                # Check if we actually inserted (rowcount > 0) or if there was a conflict (rowcount == 0)
                was_created = result.rowcount > 0

                # Now fetch the organization (either the one we just created or the one that existed)
                result = await session.execute(
                    select(OrganizationModel).where(
                        OrganizationModel.provider_id == org_provider_id
                    )
                )
                organization = result.scalars().first()

                if organization is None:
                    # This should never happen, but handle it just in case
                    error_msg = f"Failed to create or fetch organization with provider_id {org_provider_id}"
                    raise ValueError(error_msg)

                # Only create API key if we actually created the organization
                if was_created:
                    # Create a default API key for the new organization
                    _, key_hash, key_prefix = generate_api_key()

                    api_key = APIKeyModel(
                        organization_id=organization.id,
                        name="Default API Key",
                        key_hash=key_hash,
                        key_prefix=key_prefix,
                        is_active=True,
                        created_by=user_id,
                    )
                    session.add(api_key)
                    await session.commit()

                await session.refresh(organization)
                return organization, was_created
            return organization, False

    async def is_user_member_of_organization(
        self, user_id: int, organization_id: int
    ) -> bool:
        """Return True if the user belongs to the given organization."""
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    exists().where(
                        (organization_users_association.c.user_id == user_id)
                        & (
                            organization_users_association.c.organization_id
                            == organization_id
                        )
                    )
                )
            )
            return bool(result.scalar())

    async def get_organization_members(
        self, organization_id: int
    ) -> list[tuple[UserModel, str]]:
        """Members of an organization with their role, oldest member first."""
        async with self.async_session() as session:
            result = await session.execute(
                select(UserModel, organization_users_association.c.role)
                .join(
                    organization_users_association,
                    organization_users_association.c.user_id == UserModel.id,
                )
                .where(
                    organization_users_association.c.organization_id == organization_id
                )
                .order_by(UserModel.id)
            )
            return [(user, role) for user, role in result.all()]

    async def get_organization_member_role(
        self, user_id: int, organization_id: int
    ) -> str | None:
        """The user's role in the organization, or None if not a member."""
        async with self.async_session() as session:
            result = await session.execute(
                select(organization_users_association.c.role).where(
                    (organization_users_association.c.user_id == user_id)
                    & (
                        organization_users_association.c.organization_id
                        == organization_id
                    )
                )
            )
            return result.scalar_one_or_none()

    async def set_organization_member_role(
        self, user_id: int, organization_id: int, role: str
    ) -> bool:
        async with self.async_session() as session:
            result = await session.execute(
                update(organization_users_association)
                .where(
                    (organization_users_association.c.user_id == user_id)
                    & (
                        organization_users_association.c.organization_id
                        == organization_id
                    )
                )
                .values(role=role)
            )
            await session.commit()
            return result.rowcount > 0

    async def get_organization_member_scopes(
        self, organization_id: int
    ) -> dict[int, str | None]:
        """Stored record scope per member; None means the role's default."""
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    organization_users_association.c.user_id,
                    organization_users_association.c.record_scope,
                ).where(
                    organization_users_association.c.organization_id == organization_id
                )
            )
            return {user_id: scope for user_id, scope in result.all()}

    async def get_organization_membership(
        self, user_id: int, organization_id: int
    ) -> tuple[str, str | None] | None:
        """(role, stored record scope), or None if not a member."""
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    organization_users_association.c.role,
                    organization_users_association.c.record_scope,
                ).where(
                    (organization_users_association.c.user_id == user_id)
                    & (
                        organization_users_association.c.organization_id
                        == organization_id
                    )
                )
            )
            row = result.first()
            return (row[0], row[1]) if row else None

    async def set_organization_member_record_scope(
        self, user_id: int, organization_id: int, record_scope: str | None
    ) -> bool:
        async with self.async_session() as session:
            result = await session.execute(
                update(organization_users_association)
                .where(
                    (organization_users_association.c.user_id == user_id)
                    & (
                        organization_users_association.c.organization_id
                        == organization_id
                    )
                )
                .values(record_scope=record_scope)
            )
            await session.commit()
            return result.rowcount > 0

    async def transfer_organization_ownership(
        self, organization_id: int, from_user_id: int, to_user_id: int
    ) -> bool:
        """Make ``to_user_id`` the owner and the previous owner an admin, atomically.

        Returns False, changing nothing, when ``to_user_id`` is no longer a
        member: demoting the owner then would leave the organization ownerless.
        """
        async with self.async_session() as session:
            membership = organization_users_association.c
            promoted = await session.execute(
                update(organization_users_association)
                .where(
                    (membership.organization_id == organization_id)
                    & (membership.user_id == to_user_id)
                )
                .values(role="owner")
            )
            if promoted.rowcount != 1:
                return False
            await session.execute(
                update(organization_users_association)
                .where(
                    (membership.organization_id == organization_id)
                    & (membership.user_id == from_user_id)
                )
                .values(role="admin")
            )
            await session.commit()
            return True

    async def remove_user_from_organization(
        self, user_id: int, organization_id: int
    ) -> None:
        async with self.async_session() as session:
            await session.execute(
                delete(organization_users_association).where(
                    (organization_users_association.c.user_id == user_id)
                    & (
                        organization_users_association.c.organization_id
                        == organization_id
                    )
                )
            )
            await session.commit()

    async def get_user_organization_ids(self, user_id: int) -> list[int]:
        """Organizations the user belongs to, oldest membership first."""
        async with self.async_session() as session:
            result = await session.execute(
                select(organization_users_association.c.organization_id)
                .where(organization_users_association.c.user_id == user_id)
                .order_by(organization_users_association.c.organization_id)
            )
            return [row[0] for row in result.all()]

    async def organization_has_verified_member(self, organization_id: int) -> bool:
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    exists().where(
                        (
                            organization_users_association.c.organization_id
                            == organization_id
                        )
                        & (organization_users_association.c.user_id == UserModel.id)
                        & UserModel.email_verified_at.is_not(None)
                    )
                )
            )
            return bool(result.scalar())

    async def get_organization_status(self, organization_id: int) -> str | None:
        """The organization's approval status, or None if it doesn't exist."""
        async with self.async_session() as session:
            result = await session.execute(
                select(OrganizationModel.status).where(
                    OrganizationModel.id == organization_id
                )
            )
            return result.scalar_one_or_none()

    async def get_organization_statuses(
        self, organization_ids: list[int]
    ) -> dict[int, str]:
        if not organization_ids:
            return {}
        async with self.async_session() as session:
            result = await session.execute(
                select(OrganizationModel.id, OrganizationModel.status).where(
                    OrganizationModel.id.in_(organization_ids)
                )
            )
            return {org_id: status for org_id, status in result.all()}

    async def set_organization_status(
        self,
        organization_id: int,
        *,
        status: str,
        expected_status: str,
        reason: str | None,
        changed_by: int | None,
    ) -> bool:
        """Move the organization from ``expected_status`` to ``status``.

        Returns False if the organization isn't in ``expected_status`` any more,
        so two superusers acting at once can't both win.
        """
        async with self.async_session() as session:
            result = await session.execute(
                update(OrganizationModel)
                .where(
                    (OrganizationModel.id == organization_id)
                    & (OrganizationModel.status == expected_status)
                )
                .values(
                    status=status,
                    status_reason=reason,
                    status_changed_at=datetime.now(timezone.utc),
                    status_changed_by=changed_by,
                )
            )
            await session.commit()
            return result.rowcount > 0

    async def set_organization_account_type(
        self,
        organization_id: int,
        *,
        account_type: str | None = None,
        locked: bool | None = None,
    ) -> None:
        """Change the account type and/or its lock; ``None`` leaves a field as it is."""
        values: dict = {}
        if account_type is not None:
            values["account_type"] = account_type
        if locked is not None:
            values["account_type_locked"] = locked
        if not values:
            return
        async with self.async_session() as session:
            await session.execute(
                update(OrganizationModel)
                .where(OrganizationModel.id == organization_id)
                .values(**values)
            )
            await session.commit()

    async def update_organization_profile(
        self,
        organization_id: int,
        *,
        name: str | None = None,
        profile: dict | None = None,
        complete: bool = False,
    ) -> bool:
        """Save the company name and merge ``profile`` into the stored profile.

        With ``complete`` the profile is marked completed (the first time only).
        Returns True when this call is the one that completed it, so the caller
        can do the once-only follow-ups (the trial credit).
        """
        async with self.async_session() as session:
            organization = (
                await session.execute(
                    select(OrganizationModel)
                    .where(OrganizationModel.id == organization_id)
                    .with_for_update()
                )
            ).scalar_one()
            if name is not None:
                organization.name = name
            if profile:
                organization.profile = {**(organization.profile or {}), **profile}
            completed_now = complete and organization.profile_completed_at is None
            if completed_now:
                organization.profile_completed_at = datetime.now(timezone.utc)
            await session.commit()
            return completed_now

    async def get_platform_setting(self, key: str):
        """The stored value of a platform setting, or None if it was never set."""
        async with self.async_session() as session:
            result = await session.execute(
                select(PlatformSettingModel.value).where(
                    PlatformSettingModel.key == key
                )
            )
            return result.scalar_one_or_none()

    async def set_platform_setting(
        self, key: str, value, *, updated_by: int | None
    ) -> None:
        async with self.async_session() as session:
            stmt = insert(PlatformSettingModel.__table__).values(
                key=key,
                value=value,
                updated_at=datetime.now(timezone.utc),
                updated_by=updated_by,
            )
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["key"],
                    set_={
                        "value": stmt.excluded.value,
                        "updated_at": stmt.excluded.updated_at,
                        "updated_by": stmt.excluded.updated_by,
                    },
                )
            )
            await session.commit()

    async def count_organizations_by_status(self) -> dict[str, int]:
        async with self.async_session() as session:
            result = await session.execute(
                select(OrganizationModel.status, func.count()).group_by(
                    OrganizationModel.status
                )
            )
            return {status: int(count) for status, count in result.all()}

    async def list_organizations_for_review(
        self,
        *,
        status: str | None,
        offset: int,
        limit: int,
        organization_id: int | None = None,
    ) -> tuple[list[dict], int]:
        """Organizations newest first, with their owner and member count.

        For the superuser approval screen. Returns (rows, total).
        """
        membership = organization_users_association.c
        member_count = (
            select(func.count())
            .where(membership.organization_id == OrganizationModel.id)
            .correlate(OrganizationModel)
            .scalar_subquery()
        )
        owner_email = (
            select(UserModel.email)
            .join(organization_users_association, membership.user_id == UserModel.id)
            .where(
                (membership.organization_id == OrganizationModel.id)
                & (membership.role == "owner")
            )
            .order_by(UserModel.id)
            .limit(1)
            .correlate(OrganizationModel)
            .scalar_subquery()
        )
        owner_phone = (
            select(UserModel.phone)
            .join(organization_users_association, membership.user_id == UserModel.id)
            .where(
                (membership.organization_id == OrganizationModel.id)
                & (membership.role == "owner")
            )
            .order_by(UserModel.id)
            .limit(1)
            .correlate(OrganizationModel)
            .scalar_subquery()
        )
        filters = []
        if status is not None:
            filters.append(OrganizationModel.status == status)
        if organization_id is not None:
            filters.append(OrganizationModel.id == organization_id)
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(OrganizationModel).where(*filters)
                )
            ).scalar_one()
            result = await session.execute(
                select(
                    OrganizationModel,
                    owner_email.label("owner_email"),
                    owner_phone.label("owner_phone"),
                    member_count.label("member_count"),
                )
                .where(*filters)
                .order_by(
                    OrganizationModel.created_at.desc(), OrganizationModel.id.desc()
                )
                .offset(offset)
                .limit(limit)
            )
            rows = [
                {
                    "id": organization.id,
                    "status": organization.status,
                    "status_reason": organization.status_reason,
                    "status_changed_at": organization.status_changed_at,
                    "account_type": organization.account_type,
                    "account_type_locked": organization.account_type_locked,
                    "company_name": organization.name,
                    "business_type": (organization.profile or {}).get("business_type"),
                    "monthly_calls": (organization.profile or {}).get("monthly_calls"),
                    "source": (organization.profile or {}).get("source"),
                    "owner_phone": phone,
                    "created_at": organization.created_at,
                    "owner_email": email,
                    "member_count": int(count or 0),
                }
                for organization, email, phone, count in result.all()
            ]
            return rows, int(total)

    async def get_organization_owner_emails(self, organization_id: int) -> list[str]:
        """Emails of the organization's owners and admins (who hear about its status)."""
        async with self.async_session() as session:
            result = await session.execute(
                select(UserModel.email)
                .join(
                    organization_users_association,
                    organization_users_association.c.user_id == UserModel.id,
                )
                .where(
                    (
                        organization_users_association.c.organization_id
                        == organization_id
                    )
                    & organization_users_association.c.role.in_(("owner", "admin"))
                    & UserModel.email.is_not(None)
                )
                .order_by(UserModel.id)
            )
            return [row[0] for row in result.all()]

    async def add_user_to_organization(
        self, user_id: int, organization_id: int, role: str = "viewer"
    ) -> None:
        """Ensure that a user is linked to an organization (many-to-many).

        The association is created only if it does not already exist.
        Uses INSERT ... ON CONFLICT DO NOTHING to handle race conditions.
        """
        async with self.async_session() as session:
            # Use PostgreSQL's INSERT ... ON CONFLICT DO NOTHING
            # This handles race conditions at the database level

            stmt = insert(organization_users_association).values(
                user_id=user_id, organization_id=organization_id, role=role
            )
            # ON CONFLICT DO NOTHING - if another request already inserted, this becomes a no-op
            # The primary key constraint on (user_id, organization_id) will trigger the conflict
            stmt = stmt.on_conflict_do_nothing()

            await session.execute(stmt)
            await session.commit()
