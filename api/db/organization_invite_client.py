from datetime import datetime, timezone

from sqlalchemy import func, update
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from api.db.base_client import BaseDBClient
from api.db.models import OrganizationInviteModel


class OrganizationInviteClient(BaseDBClient):
    async def create_organization_invite(
        self,
        *,
        organization_id: int,
        email: str,
        token_hash: str,
        role: str = "viewer",
        invited_by: int,
        expires_at: datetime,
    ) -> OrganizationInviteModel:
        """Create an invite, replacing any pending one for the same email."""
        email = email.lower()
        now = datetime.now(timezone.utc)
        async with self.async_session() as session:
            await session.execute(
                update(OrganizationInviteModel)
                .where(
                    OrganizationInviteModel.organization_id == organization_id,
                    func.lower(OrganizationInviteModel.email) == email,
                    OrganizationInviteModel.accepted_at.is_(None),
                    OrganizationInviteModel.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            invite = OrganizationInviteModel(
                organization_id=organization_id,
                email=email,
                role=role,
                token_hash=token_hash,
                invited_by=invited_by,
                expires_at=expires_at,
            )
            session.add(invite)
            await session.commit()
            await session.refresh(invite)
            return invite

    async def get_organization_invite_by_token_hash(
        self, token_hash: str
    ) -> OrganizationInviteModel | None:
        async with self.async_session() as session:
            result = await session.execute(
                select(OrganizationInviteModel)
                .options(selectinload(OrganizationInviteModel.invited_by_user))
                .where(OrganizationInviteModel.token_hash == token_hash)
            )
            return result.scalars().first()

    async def list_pending_organization_invites(
        self, organization_id: int
    ) -> list[OrganizationInviteModel]:
        async with self.async_session() as session:
            result = await session.execute(
                select(OrganizationInviteModel)
                .where(
                    OrganizationInviteModel.organization_id == organization_id,
                    OrganizationInviteModel.accepted_at.is_(None),
                    OrganizationInviteModel.revoked_at.is_(None),
                    OrganizationInviteModel.expires_at > datetime.now(timezone.utc),
                )
                .order_by(OrganizationInviteModel.created_at.desc())
            )
            return list(result.scalars().all())

    async def revoke_organization_invite(
        self, invite_id: int, organization_id: int
    ) -> bool:
        """Revoke a pending invite of this organization; False if none matched."""
        async with self.async_session() as session:
            result = await session.execute(
                update(OrganizationInviteModel)
                .where(
                    OrganizationInviteModel.id == invite_id,
                    OrganizationInviteModel.organization_id == organization_id,
                    OrganizationInviteModel.accepted_at.is_(None),
                    OrganizationInviteModel.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(timezone.utc))
            )
            await session.commit()
            return result.rowcount > 0

    async def mark_organization_invite_accepted(self, invite_id: int) -> bool:
        """Claim a pending invite; False if it was already used or revoked."""
        async with self.async_session() as session:
            result = await session.execute(
                update(OrganizationInviteModel)
                .where(
                    OrganizationInviteModel.id == invite_id,
                    OrganizationInviteModel.accepted_at.is_(None),
                    OrganizationInviteModel.revoked_at.is_(None),
                )
                .values(accepted_at=datetime.now(timezone.utc))
            )
            await session.commit()
            return result.rowcount > 0
