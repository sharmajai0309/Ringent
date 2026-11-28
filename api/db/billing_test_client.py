"""Ledger writes used only by billing test mode (api/services/billing/test_mode.py).

Every row written here is marked ``origin="test"`` or carries ``meta.test``; none of them can
be created unless test mode is enabled, which the route layer checks.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from api.db.base_client import BaseDBClient
from api.db.models import BillingLedgerEntryModel, OrganizationModel


class BillingTestClient(BaseDBClient):
    async def test_grant(
        self, organization_id: int, amount_minor: int, note: str | None, user_id: int
    ) -> BillingLedgerEntryModel:
        async with self.async_session() as session:
            wallet = await self._locked_wallet(session, organization_id)
            entry = self._append_entry(
                session,
                wallet,
                entry_type="grant",
                origin="test",
                amount_minor=int(amount_minor),
                description=(note or "Test credit")[:200],
                meta={"test": True, "granted_by_user_id": user_id},
            )
            await session.commit()
            await session.refresh(entry)
            return entry

    async def test_granted_today(self, organization_id: int) -> int:
        since = datetime.now(UTC) - timedelta(hours=24)
        async with self.async_session() as session:
            return int(
                (
                    await session.execute(
                        select(
                            func.coalesce(
                                func.sum(BillingLedgerEntryModel.amount_minor), 0
                            )
                        ).where(
                            BillingLedgerEntryModel.organization_id == organization_id,
                            BillingLedgerEntryModel.origin == "test",
                            BillingLedgerEntryModel.entry_type == "grant",
                            BillingLedgerEntryModel.created_at >= since,
                        )
                    )
                ).scalar_one()
            )

    async def test_call_debit(
        self, organization_id: int, *, plan_period_start, decide
    ) -> BillingLedgerEntryModel | None:
        """A debit exactly like a real call's (it uses the plan's included minutes first), marked test."""
        async with self.async_session() as session:
            wallet = await self._locked_wallet(session, organization_id)
            used_ms = 0
            if plan_period_start is not None:
                used_ms = int(
                    (
                        await session.execute(
                            select(
                                func.coalesce(
                                    func.sum(
                                        BillingLedgerEntryModel.meta[
                                            "covered_by_plan_ms"
                                        ].as_float()
                                    ),
                                    0,
                                )
                            ).where(
                                BillingLedgerEntryModel.organization_id
                                == organization_id,
                                BillingLedgerEntryModel.origin == "call",
                                BillingLedgerEntryModel.created_at >= plan_period_start,
                            )
                        )
                    ).scalar_one()
                )
            decision = decide(used_ms)
            if decision is None:
                await session.commit()
                return None
            amount_minor, billable_seconds, description, meta = decision
            entry = self._append_entry(
                session,
                wallet,
                entry_type="debit",
                origin="call",
                amount_minor=-int(amount_minor),
                billable_seconds=billable_seconds,
                description=f"[test] {description}",
                meta={**meta, "test": True},
            )
            await session.commit()
            await session.refresh(entry)
            return entry

    async def list_test_organizations(self, limit: int = 100) -> list[tuple[int, str]]:
        async with self.async_session() as session:
            rows = await session.execute(
                select(
                    OrganizationModel.id,
                    OrganizationModel.name,
                    OrganizationModel.provider_id,
                )
                .order_by(OrganizationModel.id.desc())
                .limit(limit)
            )
            return [(i, str(n or p)) for i, n, p in rows.all()]

    async def get_purchase_by_payment(
        self, payment_id: str
    ) -> BillingLedgerEntryModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(BillingLedgerEntryModel).where(
                        BillingLedgerEntryModel.razorpay_payment_id == payment_id,
                        BillingLedgerEntryModel.entry_type == "purchase",
                    )
                )
            ).scalar_one_or_none()

    async def running_calls(
        self, organization_id: int, exclude_run_id: int | None
    ) -> int:
        """Calls of this organization connected right now (other than ``exclude_run_id``). A run left "running"
        for over three hours is not counted (a crashed worker must not lock a wallet for ever)."""
        from api.db.models import WorkflowModel, WorkflowRunModel

        since = datetime.now(UTC) - timedelta(hours=3)
        async with self.async_session() as session:
            q = (
                select(func.count())
                .select_from(WorkflowRunModel)
                .join(WorkflowModel, WorkflowModel.id == WorkflowRunModel.workflow_id)
                .where(
                    WorkflowModel.organization_id == organization_id,
                    WorkflowRunModel.state == "running",
                    WorkflowRunModel.is_completed.is_(False),
                    WorkflowRunModel.created_at >= since,
                )
            )
            if exclude_run_id is not None:
                q = q.where(WorkflowRunModel.id != exclude_run_id)
            return int((await session.execute(q)).scalar_one())
