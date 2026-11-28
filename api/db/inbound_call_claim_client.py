"""Durable arbiter for redelivered inbound-call webhooks (see InboundCallClaimModel)."""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert

from api.db.base_client import BaseDBClient
from api.db.models import InboundCallClaimModel

CLAIM_IDENTITY_CONSTRAINT = "_inbound_call_claim_identity_uc"


class InboundClaimLostError(Exception):
    """The claim was taken over or settled by someone else; this attempt must stop."""


@dataclass(frozen=True)
class InboundClaim:
    id: int
    state: str
    reason: str | None
    workflow_id: int
    workflow_run_id: int | None
    attempts: int

    @property
    def token(self) -> tuple[int, int]:
        """What an attempt presents to prove it still owns the claim."""
        return (self.id, self.attempts)


def _snapshot(row: InboundCallClaimModel) -> InboundClaim:
    return InboundClaim(
        id=row.id,
        state=row.state,
        reason=row.reason,
        workflow_id=row.workflow_id,
        workflow_run_id=row.workflow_run_id,
        attempts=row.attempts,
    )


class InboundCallClaimClient(BaseDBClient):
    async def claim_inbound_call(
        self,
        *,
        organization_id: int,
        provider: str,
        external_call_id: str,
        workflow_id: int,
        lease_seconds: float,
    ) -> tuple[InboundClaim, bool]:
        """Claim a logical inbound call. Returns ``(claim, is_owner)``.

        The first delivery inserts the row and owns it. A concurrent delivery
        blocks on the unique key until that insert commits, then sees the row and
        is a duplicate. A row still ``claimed`` after its lease (the owner died
        before creating the run) is taken over by exactly one caller, because the
        takeover is a single conditional UPDATE.
        """
        identity = {
            "organization_id": organization_id,
            "provider": provider,
            "external_call_id": external_call_id,
        }
        async with self.async_session() as session:
            # One statement decides it. A new row is inserted. A row that exists is
            # updated (a takeover) only if it is still `claimed` and its lease has
            # run out; the conflicting row is locked meanwhile, so of several
            # racing deliveries exactly one gets a row back. No row back means the
            # call belongs to someone else.
            owned = (
                (
                    await session.execute(
                        insert(InboundCallClaimModel)
                        .values(
                            **identity,
                            workflow_id=workflow_id,
                            state="claimed",
                            attempts=1,
                            created_at=func.now(),
                            updated_at=func.now(),
                        )
                        .on_conflict_do_update(
                            constraint=CLAIM_IDENTITY_CONSTRAINT,
                            set_={
                                "attempts": InboundCallClaimModel.attempts + 1,
                                "workflow_id": workflow_id,
                                "updated_at": func.now(),
                            },
                            where=and_(
                                InboundCallClaimModel.state == "claimed",
                                InboundCallClaimModel.updated_at
                                < func.now() - timedelta(seconds=lease_seconds),
                            ),
                        )
                        .returning(InboundCallClaimModel)
                    )
                )
                .scalars()
                .first()
            )
            owner = owned is not None
            row = (
                owned
                or (
                    await session.execute(
                        select(InboundCallClaimModel).where(
                            *[
                                getattr(InboundCallClaimModel, k) == v
                                for k, v in identity.items()
                            ]
                        )
                    )
                ).scalar_one()
            )
            claim = _snapshot(row)
            await session.commit()
        return claim, owner

    async def get_inbound_call_claim(self, claim_id: int) -> InboundClaim | None:
        async with self.async_session() as session:
            row = await session.get(
                InboundCallClaimModel, claim_id, populate_existing=True
            )
            return _snapshot(row) if row else None

    async def settle_inbound_call_claim(
        self, token: tuple[int, int], state: str, reason: str | None = None
    ) -> bool:
        """Move a claim to ``rejected``/``failed`` if this attempt still owns it."""
        claim_id, attempt = token
        async with self.async_session() as session:
            result = await session.execute(
                update(InboundCallClaimModel)
                .where(
                    InboundCallClaimModel.id == claim_id,
                    InboundCallClaimModel.attempts == attempt,
                    InboundCallClaimModel.state.in_(("claimed", "run_created")),
                )
                .values(state=state, reason=reason, updated_at=func.now())
                .returning(InboundCallClaimModel.id)
            )
            settled = result.scalar_one_or_none() is not None
            await session.commit()
        return settled
