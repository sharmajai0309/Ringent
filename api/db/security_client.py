from datetime import datetime, timezone

from sqlalchemy import func, update
from sqlalchemy.future import select

from api.db.base_client import BaseDBClient
from api.db.models import AuditEventModel, UserModel


class SecurityClient(BaseDBClient):
    # -- sessions ---------------------------------------------------------

    async def bump_session_version(self, user_id: int) -> int:
        """Invalidate every session of the user; returns the new version."""
        async with self.async_session() as session:
            result = await session.execute(
                update(UserModel)
                .where(UserModel.id == user_id)
                .values(session_version=UserModel.session_version + 1)
                .returning(UserModel.session_version)
            )
            version = result.scalar_one()
            await session.commit()
            return int(version)

    # -- two-factor -------------------------------------------------------

    async def set_mfa_secret(self, user_id: int, encrypted_secret: str | None) -> None:
        """Store a pending secret (not yet enabled)."""
        async with self.async_session() as session:
            await session.execute(
                update(UserModel)
                .where(UserModel.id == user_id)
                .values(mfa_secret=encrypted_secret, mfa_enabled_at=None)
            )
            await session.commit()

    async def enable_mfa(self, user_id: int, recovery_code_hashes: list[str]) -> None:
        async with self.async_session() as session:
            await session.execute(
                update(UserModel)
                .where(UserModel.id == user_id)
                .values(
                    mfa_enabled_at=datetime.now(timezone.utc),
                    mfa_recovery_codes=recovery_code_hashes,
                )
            )
            await session.commit()

    async def disable_mfa(self, user_id: int) -> None:
        async with self.async_session() as session:
            await session.execute(
                update(UserModel)
                .where(UserModel.id == user_id)
                .values(mfa_secret=None, mfa_enabled_at=None, mfa_recovery_codes=None)
            )
            await session.commit()

    async def set_mfa_recovery_codes(self, user_id: int, hashes: list[str]) -> None:
        async with self.async_session() as session:
            await session.execute(
                update(UserModel)
                .where(UserModel.id == user_id)
                .values(mfa_recovery_codes=hashes)
            )
            await session.commit()

    # -- audit log --------------------------------------------------------

    async def add_audit_event(
        self,
        *,
        organization_id: int | None,
        actor_user_id: int | None,
        actor_email: str | None,
        action: str,
        target: str | None,
        details: dict | None,
        ip_address: str | None,
    ) -> None:
        async with self.async_session() as session:
            session.add(
                AuditEventModel(
                    organization_id=organization_id,
                    actor_user_id=actor_user_id,
                    actor_email=actor_email,
                    action=action,
                    target=target,
                    details=details,
                    ip_address=ip_address,
                )
            )
            await session.commit()

    async def list_audit_events(
        self,
        organization_id: int,
        *,
        action_prefix: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditEventModel], int]:
        conditions = [AuditEventModel.organization_id == organization_id]
        if action_prefix:
            conditions.append(AuditEventModel.action.startswith(action_prefix))
        async with self.async_session() as session:
            total = await session.scalar(
                select(func.count(AuditEventModel.id)).where(*conditions)
            )
            result = await session.execute(
                select(AuditEventModel)
                .where(*conditions)
                .order_by(AuditEventModel.created_at.desc(), AuditEventModel.id.desc())
                .limit(limit)
                .offset(offset)
            )
            return list(result.scalars().all()), int(total or 0)
