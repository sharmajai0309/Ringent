"""Storage for caller verification codes (api/services/crm/verification.py decides the rules)."""

from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import select

from api.db.base_client import BaseDBClient
from api.db.verification_models import MemberVerificationModel


class VerificationClient(BaseDBClient):
    @staticmethod
    async def _latest(session, organization_id, run_id, contact_id):
        return (
            await session.execute(
                select(MemberVerificationModel)
                .where(
                    MemberVerificationModel.organization_id == organization_id,
                    MemberVerificationModel.workflow_run_id == run_id,
                    MemberVerificationModel.contact_id == contact_id,
                )
                .order_by(MemberVerificationModel.id.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def issue_member_code(
        self,
        *,
        organization_id: int,
        business_id: int,
        run_id: int,
        contact_id: int,
        code_hash: str,
        now: datetime,
        ttl_seconds: int,
        max_sends: int,
        resend_seconds: int,
    ) -> str:
        """Stores a new code for this call and contact: ``issued``, or ``wait`` / ``limit`` (nothing stored)."""
        async with self.async_session() as session:
            row = await self._latest(session, organization_id, run_id, contact_id)
            if row is not None and row.verified_at is None:
                if row.sends >= max_sends:
                    return "limit"
                if (now - row.last_sent_at).total_seconds() < resend_seconds:
                    return "wait"
                row.sends += 1
                row.attempts = 0
            else:
                row = MemberVerificationModel(
                    organization_id=organization_id,
                    business_id=business_id,
                    contact_id=contact_id,
                    workflow_run_id=run_id,
                    sends=1,
                )
                session.add(row)
            row.code_hash = code_hash
            row.expires_at = now + timedelta(seconds=ttl_seconds)
            row.last_sent_at = now
            await session.commit()
            return "issued"

    async def check_member_code(
        self,
        *,
        organization_id: int,
        run_id: int,
        contact_id: int,
        matches: Callable[[str], bool],
        now: datetime,
        max_attempts: int,
        verified_seconds: int,
    ) -> str:
        """``verified``, ``wrong``, ``expired``, ``locked`` or ``no_code``; one try is counted per call."""
        async with self.async_session() as session:
            row = await self._latest(session, organization_id, run_id, contact_id)
            if row is None or row.verified_at is not None:
                return "no_code"  # a used code cannot be used again
            if row.attempts >= max_attempts:
                return "locked"
            if now > row.expires_at:
                return "expired"
            row.attempts += 1
            ok = matches(row.code_hash)
            if ok:
                row.verified_at = now
                row.verified_until = now + timedelta(seconds=verified_seconds)
                row.code_hash = "used"
            result = (
                "verified"
                if ok
                else ("locked" if row.attempts >= max_attempts else "wrong")
            )
            await session.commit()
            return result

    async def member_verified_until(
        self, organization_id: int, run_id: int, contact_id: int
    ) -> datetime | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(MemberVerificationModel.verified_until)
                    .where(
                        MemberVerificationModel.organization_id == organization_id,
                        MemberVerificationModel.workflow_run_id == run_id,
                        MemberVerificationModel.contact_id == contact_id,
                        MemberVerificationModel.verified_at.is_not(None),
                    )
                    .order_by(MemberVerificationModel.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
