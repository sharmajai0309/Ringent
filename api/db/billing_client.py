from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Optional

from sqlalchemy import Float, and_, cast, exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from api.db.base_client import BaseDBClient
from api.db.models import (
    BillingLedgerEntryModel,
    BillingOrderModel,
    BillingWalletModel,
    WorkflowRunModel,
)
from api.enums import WorkflowRunMode


@dataclass
class LedgerPage:
    entries: list[BillingLedgerEntryModel]
    total_count: int
    total_debits_minor: int


class BillingClient(BaseDBClient):
    """Prepaid wallet, ledger and Razorpay order persistence.

    Every balance change locks the wallet row and appends a ledger entry in the
    same transaction, so the balance always equals the sum of the ledger.
    """

    async def _locked_wallet(self, session, organization_id: int) -> BillingWalletModel:
        await session.execute(
            insert(BillingWalletModel)
            .values(organization_id=organization_id, balance_minor=0)
            .on_conflict_do_nothing(index_elements=["organization_id"])
        )
        result = await session.execute(
            select(BillingWalletModel)
            .where(BillingWalletModel.organization_id == organization_id)
            .with_for_update()
        )
        return result.scalar_one()

    async def ensure_wallet(
        self, organization_id: int, *, signup_credit_minor: int = 0
    ) -> BillingWalletModel:
        """Return the wallet, creating it (with an optional one-time signup
        credit) the first time an organization is seen."""
        async with self.async_session() as session:
            created = (
                await session.execute(
                    insert(BillingWalletModel)
                    .values(
                        organization_id=organization_id,
                        balance_minor=max(signup_credit_minor, 0),
                    )
                    .on_conflict_do_nothing(index_elements=["organization_id"])
                    .returning(BillingWalletModel.id)
                )
            ).scalar_one_or_none()
            if created is not None and signup_credit_minor > 0:
                session.add(
                    BillingLedgerEntryModel(
                        organization_id=organization_id,
                        entry_type="grant",
                        origin="signup",
                        amount_minor=signup_credit_minor,
                        balance_after_minor=signup_credit_minor,
                        description="Welcome credit",
                        meta={},
                    )
                )
            await session.commit()
            result = await session.execute(
                select(BillingWalletModel).where(
                    BillingWalletModel.organization_id == organization_id
                )
            )
            return result.scalar_one()

    async def get_wallet(self, organization_id: int) -> Optional[BillingWalletModel]:
        async with self.async_session() as session:
            result = await session.execute(
                select(BillingWalletModel).where(
                    BillingWalletModel.organization_id == organization_id
                )
            )
            return result.scalar_one_or_none()

    async def apply_ledger_entry(
        self,
        *,
        organization_id: int,
        entry_type: str,
        amount_minor: int,
        origin: Optional[str] = None,
        workflow_run_id: Optional[int] = None,
        billable_seconds: Optional[int] = None,
        razorpay_order_id: Optional[str] = None,
        razorpay_payment_id: Optional[str] = None,
        description: Optional[str] = None,
        meta: Optional[dict] = None,
    ) -> Optional[BillingLedgerEntryModel]:
        """Change the balance by ``amount_minor`` and record it.

        Returns None when the entry already exists (same Razorpay payment, or
        the same entry type for the same run), which makes retries safe. The
        duplicate check runs under the wallet row lock, so concurrent retries
        for one organization are serialized.
        """
        async with self.async_session() as session:
            wallet = await self._locked_wallet(session, organization_id)
            if await self._ledger_entry_exists(
                session,
                entry_type=entry_type,
                workflow_run_id=workflow_run_id,
                razorpay_payment_id=razorpay_payment_id,
            ):
                await session.commit()
                return None

            wallet.balance_minor = int(wallet.balance_minor) + int(amount_minor)
            entry = BillingLedgerEntryModel(
                organization_id=organization_id,
                entry_type=entry_type,
                origin=origin,
                amount_minor=int(amount_minor),
                balance_after_minor=wallet.balance_minor,
                currency=wallet.currency,
                workflow_run_id=workflow_run_id,
                billable_seconds=billable_seconds,
                razorpay_order_id=razorpay_order_id,
                razorpay_payment_id=razorpay_payment_id,
                description=description,
                meta=meta or {},
            )
            session.add(entry)
            await session.commit()
            await session.refresh(entry)
            return entry

    async def grant_credit_once(
        self,
        *,
        organization_id: int,
        origin: str,
        amount_minor: int,
        description: str,
    ) -> Optional[BillingLedgerEntryModel]:
        """Credit the wallet once per organization and ``origin``.

        Returns None if that grant was already made (or the amount is not
        positive). The check runs under the wallet row lock, so two requests at
        once cannot both grant.
        """
        if amount_minor <= 0:
            return None
        async with self.async_session() as session:
            wallet = await self._locked_wallet(session, organization_id)
            already = await session.execute(
                select(BillingLedgerEntryModel.id)
                .where(
                    BillingLedgerEntryModel.organization_id == organization_id,
                    BillingLedgerEntryModel.entry_type == "grant",
                    BillingLedgerEntryModel.origin == origin,
                )
                .limit(1)
            )
            if already.scalar_one_or_none() is not None:
                await session.commit()
                return None
            wallet.balance_minor = int(wallet.balance_minor) + int(amount_minor)
            entry = BillingLedgerEntryModel(
                organization_id=organization_id,
                entry_type="grant",
                origin=origin,
                amount_minor=int(amount_minor),
                balance_after_minor=wallet.balance_minor,
                currency=wallet.currency,
                description=description,
                meta={},
            )
            session.add(entry)
            await session.commit()
            await session.refresh(entry)
            return entry

    async def grant_topup_bonus_once(
        self,
        *,
        organization_id: int,
        razorpay_order_id: str,
        amount_minor: int,
        description: str,
        meta: Optional[dict] = None,
    ) -> Optional[BillingLedgerEntryModel]:
        """Credit a top-up's bonus once per order. Returns None when it was already given (a repeated
        webhook or checkout confirmation) or the amount is not positive. Checked under the wallet lock."""
        if amount_minor <= 0:
            return None
        async with self.async_session() as session:
            wallet = await self._locked_wallet(session, organization_id)
            already = await session.execute(
                select(BillingLedgerEntryModel.id)
                .where(
                    BillingLedgerEntryModel.organization_id == organization_id,
                    BillingLedgerEntryModel.entry_type == "grant",
                    BillingLedgerEntryModel.origin == "bonus",
                    BillingLedgerEntryModel.razorpay_order_id == razorpay_order_id,
                )
                .limit(1)
            )
            if already.scalar_one_or_none() is not None:
                await session.commit()
                return None
            wallet.balance_minor = int(wallet.balance_minor) + int(amount_minor)
            entry = BillingLedgerEntryModel(
                organization_id=organization_id,
                entry_type="grant",
                origin="bonus",
                amount_minor=int(amount_minor),
                balance_after_minor=wallet.balance_minor,
                currency=wallet.currency,
                razorpay_order_id=razorpay_order_id,
                description=description,
                meta=meta or {},
            )
            session.add(entry)
            await session.commit()
            await session.refresh(entry)
            return entry

    @staticmethod
    def _append_entry(
        session,
        wallet: BillingWalletModel,
        *,
        entry_type: str,
        amount_minor: int,
        **fields,
    ) -> BillingLedgerEntryModel:
        """Add a ledger row and move the (already locked) wallet by the same amount."""
        wallet.balance_minor = int(wallet.balance_minor) + int(amount_minor)
        entry = BillingLedgerEntryModel(
            organization_id=wallet.organization_id,
            entry_type=entry_type,
            amount_minor=int(amount_minor),
            balance_after_minor=wallet.balance_minor,
            currency=wallet.currency,
            meta=fields.pop("meta", None) or {},
            **fields,
        )
        session.add(entry)
        return entry

    async def credit_topup(
        self,
        *,
        organization_id: int,
        razorpay_order_id: str,
        razorpay_payment_id: str,
        amount_minor: int,
        bonus_minor: int,
        source: str,
    ) -> tuple[BillingLedgerEntryModel | None, BillingLedgerEntryModel | None]:
        """Credit a paid top-up and its bonus in ONE transaction, under the wallet lock.

        Returns ``(purchase, bonus)``; each is None when it already exists, so a repeated webhook, a
        checkout confirmation racing a webhook, or a retry after a crash is a no-op (a crash can no longer
        leave a purchase without its bonus). An order is paid for once: a second payment id on the same
        order adds nothing, and an order that was refunded is never credited again.
        """
        async with self.async_session() as session:
            wallet = await self._locked_wallet(session, organization_id)
            order = (
                await session.execute(
                    select(BillingOrderModel)
                    .where(BillingOrderModel.razorpay_order_id == razorpay_order_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if order is not None and order.status == "refunded":
                await session.commit()
                return None, None
            # A payment id belongs to one order. Seen on another order it credits nothing here, bonus included.
            elsewhere = (
                await session.execute(
                    select(BillingLedgerEntryModel.id)
                    .where(
                        BillingLedgerEntryModel.razorpay_payment_id
                        == razorpay_payment_id,
                        BillingLedgerEntryModel.razorpay_order_id != razorpay_order_id,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if elsewhere is not None:
                await session.commit()
                return None, None
            purchase_exists = (
                await session.execute(
                    select(BillingLedgerEntryModel.id)
                    .where(
                        or_(
                            BillingLedgerEntryModel.razorpay_payment_id
                            == razorpay_payment_id,
                            and_(
                                BillingLedgerEntryModel.razorpay_order_id
                                == razorpay_order_id,
                                BillingLedgerEntryModel.entry_type == "purchase",
                            ),
                        )
                    )
                    .limit(1)
                )
            ).scalar_one_or_none() is not None
            purchase = None
            if not purchase_exists:
                purchase = self._append_entry(
                    session,
                    wallet,
                    entry_type="purchase",
                    origin="razorpay",
                    amount_minor=amount_minor,
                    razorpay_order_id=razorpay_order_id,
                    razorpay_payment_id=razorpay_payment_id,
                    description="Wallet top-up",
                    meta={"source": source},
                )
            bonus = None
            if bonus_minor > 0:
                bonus_exists = (
                    await session.execute(
                        select(BillingLedgerEntryModel.id)
                        .where(
                            BillingLedgerEntryModel.razorpay_order_id
                            == razorpay_order_id,
                            BillingLedgerEntryModel.entry_type == "grant",
                            BillingLedgerEntryModel.origin == "bonus",
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none() is not None
                if not bonus_exists:
                    bonus = self._append_entry(
                        session,
                        wallet,
                        entry_type="grant",
                        origin="bonus",
                        amount_minor=bonus_minor,
                        razorpay_order_id=razorpay_order_id,
                        description="Top-up bonus",
                        meta={"source": source, "paid_minor": int(amount_minor)},
                    )
            if order is not None and order.status != "paid":
                order.status = "paid"
                order.paid_at = datetime.now(UTC)
            await session.commit()
            for entry in (purchase, bonus):
                if entry is not None:
                    await session.refresh(entry)
            return purchase, bonus

    async def reverse_topup(
        self, *, razorpay_payment_id: str, refund_id: str, refunded_minor: int
    ) -> str:
        """Take back a fully refunded top-up: the purchase and its bonus, in one transaction.

        Returns "reversed", "duplicate" (this order was already reversed), "partial" (less than the whole
        payment was refunded: nothing is changed, a person decides), or "unknown" (no such payment).
        The balance can go below zero when the credits were already spent; new calls are refused until it
        is topped up again.
        """
        async with self.async_session() as session:
            purchase = (
                await session.execute(
                    select(BillingLedgerEntryModel).where(
                        BillingLedgerEntryModel.razorpay_payment_id
                        == razorpay_payment_id,
                        BillingLedgerEntryModel.entry_type == "purchase",
                    )
                )
            ).scalar_one_or_none()
            if purchase is None:
                return "unknown"
            wallet = await self._locked_wallet(session, purchase.organization_id)
            order_id = purchase.razorpay_order_id
            already = (
                await session.execute(
                    select(BillingLedgerEntryModel.id)
                    .where(
                        BillingLedgerEntryModel.razorpay_order_id == order_id,
                        BillingLedgerEntryModel.entry_type == "refund",
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if already is not None:
                await session.commit()
                return "duplicate"
            if refunded_minor < int(purchase.amount_minor):
                await session.commit()
                return "partial"
            meta = {"refund_id": refund_id, "payment_id": razorpay_payment_id}
            self._append_entry(
                session,
                wallet,
                entry_type="refund",
                origin="razorpay",
                amount_minor=-int(purchase.amount_minor),
                razorpay_order_id=order_id,
                description="Top-up refunded",
                meta=meta,
            )
            bonus_minor = (
                await session.execute(
                    select(
                        func.coalesce(func.sum(BillingLedgerEntryModel.amount_minor), 0)
                    ).where(
                        BillingLedgerEntryModel.razorpay_order_id == order_id,
                        BillingLedgerEntryModel.entry_type == "grant",
                        BillingLedgerEntryModel.origin == "bonus",
                    )
                )
            ).scalar_one()
            if int(bonus_minor) > 0:
                self._append_entry(
                    session,
                    wallet,
                    entry_type="refund",
                    origin="bonus_reversal",
                    amount_minor=-int(bonus_minor),
                    razorpay_order_id=order_id,
                    description="Top-up bonus taken back",
                    meta=meta,
                )
            order = (
                await session.execute(
                    select(BillingOrderModel)
                    .where(BillingOrderModel.razorpay_order_id == order_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if order is not None:
                order.status = "refunded"
            await session.commit()
            return "reversed"

    async def mark_order_failed(self, razorpay_order_id: str) -> None:
        """A failed attempt; Razorpay lets the customer try again on the same order, so only an
        order that is still ``created`` changes, and a later success still credits it."""
        async with self.async_session() as session:
            order = (
                await session.execute(
                    select(BillingOrderModel)
                    .where(BillingOrderModel.razorpay_order_id == razorpay_order_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if order is not None and order.status == "created":
                order.status = "failed"
                await session.commit()

    async def apply_call_debit(
        self,
        *,
        organization_id: int,
        workflow_run_id: int,
        plan_period_start: datetime | None,
        decide,
    ) -> BillingLedgerEntryModel | None:
        """Debit one call, settling the plan's included minutes in the same transaction as the debit.

        Under the wallet lock the plan seconds already taken this period are summed from the ledger
        (``meta.covered_by_plan_ms`` on call entries since ``plan_period_start``) and handed to
        ``decide(used_ms)``, which returns ``(amount_minor, billable_seconds, description, meta)`` or None to
        skip. Because the allowance is counted from what was *settled*, not from what is still running,
        two calls ending together can never both consume the same included minutes. Returns None when
        this run already has its debit.
        """
        async with self.async_session() as session:
            wallet = await self._locked_wallet(session, organization_id)
            if await self._ledger_entry_exists(
                session,
                entry_type="debit",
                workflow_run_id=workflow_run_id,
                razorpay_payment_id=None,
            ):
                await session.commit()
                return None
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
                workflow_run_id=workflow_run_id,
                billable_seconds=billable_seconds,
                description=description,
                meta=meta,
            )
            await session.commit()
            await session.refresh(entry)
            return entry

    async def plan_seconds_used(self, organization_id: int, since: datetime) -> float:
        """Included-plan seconds already settled for the organization since ``since``."""
        async with self.async_session() as session:
            ms = (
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
                        BillingLedgerEntryModel.organization_id == organization_id,
                        BillingLedgerEntryModel.origin == "call",
                        BillingLedgerEntryModel.created_at >= since,
                    )
                )
            ).scalar_one()
            return float(ms) / 1000

    async def reconciliation_rows(
        self, organization_id: int | None = None
    ) -> tuple[list[dict], list[dict]]:
        """Raw facts for ``service.reconcile``: one row per top-up order (what the ledger holds for it)
        and one per wallet (its balance next to the sum of its ledger)."""
        scope_orders = "WHERE o.organization_id = :org" if organization_id else ""
        scope_wallets = "WHERE w.organization_id = :org" if organization_id else ""
        params = {"org": organization_id} if organization_id else {}
        async with self.async_session() as session:
            orders = await session.execute(
                text(
                    f"""
                    SELECT o.razorpay_order_id, o.organization_id, o.amount_minor, o.status,
                      COALESCE(SUM(l.amount_minor) FILTER (WHERE l.entry_type = 'purchase'), 0) AS purchase_minor,
                      COUNT(*) FILTER (WHERE l.entry_type = 'purchase') AS purchase_n,
                      COALESCE(SUM(l.amount_minor) FILTER (WHERE l.entry_type = 'grant' AND l.origin = 'bonus'), 0) AS bonus_minor,
                      COUNT(*) FILTER (WHERE l.entry_type = 'grant' AND l.origin = 'bonus') AS bonus_n,
                      COUNT(*) FILTER (WHERE l.entry_type = 'refund') AS refund_n
                    FROM billing_orders o
                    LEFT JOIN billing_ledger_entries l
                      ON l.razorpay_order_id = o.razorpay_order_id AND l.organization_id = o.organization_id
                    {scope_orders}
                    GROUP BY o.razorpay_order_id, o.organization_id, o.amount_minor, o.status
                    """
                ),
                params,
            )
            wallets = await session.execute(
                text(
                    f"""
                    SELECT w.organization_id, w.balance_minor,
                      COALESCE((SELECT SUM(l.amount_minor) FROM billing_ledger_entries l
                                WHERE l.organization_id = w.organization_id), 0) AS ledger_minor
                    FROM billing_wallets w
                    {scope_wallets}
                    """
                ),
                params,
            )
            return (
                [dict(r._mapping) for r in orders],
                [dict(r._mapping) for r in wallets],
            )

    async def _ledger_entry_exists(
        self,
        session,
        *,
        entry_type: str,
        workflow_run_id: Optional[int],
        razorpay_payment_id: Optional[str],
    ) -> bool:
        conditions = []
        if razorpay_payment_id:
            conditions.append(
                BillingLedgerEntryModel.razorpay_payment_id == razorpay_payment_id
            )
        if workflow_run_id is not None:
            conditions.append(
                and_(
                    BillingLedgerEntryModel.workflow_run_id == workflow_run_id,
                    BillingLedgerEntryModel.entry_type == entry_type,
                )
            )
        if not conditions:
            return False
        result = await session.execute(
            select(BillingLedgerEntryModel.id).where(or_(*conditions)).limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def get_unbilled_completed_run_ids(
        self, *, created_after: datetime, created_before: datetime, limit: int = 200
    ) -> list[int]:
        """Completed calls with a duration, started with billing on, never debited."""
        async with self.async_session() as session:
            result = await session.execute(
                select(WorkflowRunModel.id)
                .where(
                    WorkflowRunModel.is_completed == True,
                    WorkflowRunModel.mode != WorkflowRunMode.TEXTCHAT.value,
                    WorkflowRunModel.created_at >= created_after,
                    WorkflowRunModel.created_at < created_before,
                    WorkflowRunModel.extra.op("->>")("billing_enabled") == "true",
                    cast(
                        WorkflowRunModel.usage_info.op("->>")("call_duration_seconds"),
                        Float,
                    )
                    > 0,
                    ~exists().where(
                        BillingLedgerEntryModel.workflow_run_id == WorkflowRunModel.id,
                        BillingLedgerEntryModel.entry_type == "debit",
                    ),
                )
                .order_by(WorkflowRunModel.id)
                .limit(limit)
            )
            return list(result.scalars().all())

    async def list_ledger_entries(
        self,
        *,
        organization_id: int,
        page: int,
        limit: int,
        entry_types: Optional[list[str]] = None,
        start_at: Optional[datetime] = None,
        end_at: Optional[datetime] = None,
    ) -> LedgerPage:
        conditions = [BillingLedgerEntryModel.organization_id == organization_id]
        if entry_types:
            conditions.append(BillingLedgerEntryModel.entry_type.in_(entry_types))
        if start_at is not None:
            conditions.append(BillingLedgerEntryModel.created_at >= start_at)
        if end_at is not None:
            conditions.append(BillingLedgerEntryModel.created_at < end_at)
        where = and_(*conditions)

        async with self.async_session() as session:
            total_count = (
                await session.execute(
                    select(func.count())
                    .select_from(BillingLedgerEntryModel)
                    .where(where)
                )
            ).scalar_one()
            total_debits = (
                await session.execute(
                    select(
                        func.coalesce(
                            func.sum(-BillingLedgerEntryModel.amount_minor), 0
                        )
                    ).where(and_(where, BillingLedgerEntryModel.amount_minor < 0))
                )
            ).scalar_one()
            result = await session.execute(
                select(BillingLedgerEntryModel)
                .where(where)
                .order_by(
                    BillingLedgerEntryModel.created_at.desc(),
                    BillingLedgerEntryModel.id.desc(),
                )
                .offset((page - 1) * limit)
                .limit(limit)
            )
            return LedgerPage(
                entries=list(result.scalars().all()),
                total_count=int(total_count),
                total_debits_minor=int(total_debits),
            )

    async def spend_by_type(
        self, *, organization_id: int, start_at: datetime
    ) -> list[dict]:
        """Charges since ``start_at``, grouped by what was charged for."""
        tier = BillingLedgerEntryModel.meta["billing_tier"].as_string()
        async with self.async_session() as session:
            rows = await session.execute(
                select(
                    BillingLedgerEntryModel.origin,
                    tier,
                    func.sum(-BillingLedgerEntryModel.amount_minor),
                    func.coalesce(
                        func.sum(BillingLedgerEntryModel.billable_seconds), 0
                    ),
                    func.count(),
                )
                .where(
                    BillingLedgerEntryModel.organization_id == organization_id,
                    BillingLedgerEntryModel.entry_type == "debit",
                    BillingLedgerEntryModel.created_at >= start_at,
                )
                .group_by(BillingLedgerEntryModel.origin, tier)
            )
            return [
                {
                    "origin": origin,
                    "billing_tier": t,
                    "amount_minor": int(amount or 0),
                    "seconds": int(seconds),
                    "count": int(count),
                }
                for origin, t, amount, seconds, count in rows.all()
            ]

    async def charged_minor_by_run(self, run_ids: list[int]) -> dict[int, int]:
        """What each run was charged; runs never charged are absent."""
        if not run_ids:
            return {}
        async with self.async_session() as session:
            rows = await session.execute(
                select(
                    BillingLedgerEntryModel.workflow_run_id,
                    func.sum(-BillingLedgerEntryModel.amount_minor),
                )
                .where(
                    BillingLedgerEntryModel.workflow_run_id.in_(run_ids),
                    BillingLedgerEntryModel.entry_type == "debit",
                )
                .group_by(BillingLedgerEntryModel.workflow_run_id)
            )
            return {run_id: int(amount) for run_id, amount in rows.all()}

    async def create_billing_order(
        self,
        *,
        organization_id: int,
        razorpay_order_id: str,
        amount_minor: int,
        currency: str,
        created_by_user_id: Optional[int],
    ) -> BillingOrderModel:
        async with self.async_session() as session:
            order = BillingOrderModel(
                organization_id=organization_id,
                razorpay_order_id=razorpay_order_id,
                amount_minor=amount_minor,
                currency=currency,
                status="created",
                created_by_user_id=created_by_user_id,
            )
            session.add(order)
            await session.commit()
            await session.refresh(order)
            return order

    async def get_billing_order(
        self, razorpay_order_id: str
    ) -> Optional[BillingOrderModel]:
        async with self.async_session() as session:
            result = await session.execute(
                select(BillingOrderModel).where(
                    BillingOrderModel.razorpay_order_id == razorpay_order_id
                )
            )
            return result.scalar_one_or_none()

    async def mark_billing_order(self, razorpay_order_id: str, status: str) -> None:
        async with self.async_session() as session:
            result = await session.execute(
                select(BillingOrderModel)
                .where(BillingOrderModel.razorpay_order_id == razorpay_order_id)
                .with_for_update()
            )
            order = result.scalar_one_or_none()
            if order is None or order.status == "paid":
                return
            order.status = status
            if status == "paid":
                order.paid_at = datetime.now(UTC)
            await session.commit()

    async def cost_report(self, *, start_at: datetime, end_at: datetime) -> list[dict]:
        """Runs in [start_at, end_at) per organization and agent owner: our cost by type and what was charged.

        Money is in minor units. ``our_*`` come from ``cost_info.our_cost_minor``
        (see ``api.services.billing.costs``); runs made before costing existed
        are counted in ``uncosted_runs`` until the backfill script has run.
        """
        cost = "(r.cost_info->'our_cost_minor'->>'{0}')::float"
        sql = text(f"""
            select w.organization_id, o.name as organization_name, w.user_id, u.email,
                   coalesce(wl.balance_minor, 0) as balance_minor,
                   count(*) as runs,
                   count(*) filter (where r.mode = :textchat) as text_chats,
                   coalesce(sum((r.usage_info->>'call_duration_seconds')::float)
                            filter (where r.mode <> :textchat), 0) as call_seconds,
                   coalesce(sum({cost.format("llm")}), 0) as our_llm,
                   coalesce(sum({cost.format("stt")}), 0) as our_stt,
                   coalesce(sum({cost.format("tts")}), 0) as our_tts,
                   coalesce(sum({cost.format("total")}), 0) as our_total,
                   coalesce(sum((r.cost_info->>'telephony_minor')::float), 0) as telephony,
                   count(*) filter (where r.cost_info->>'billing_tier' = 'managed') as managed_runs,
                   count(*) filter (where json_array_length(
                       coalesce(r.cost_info->'our_cost_minor'->'unpriced', '[]'::json)) > 0) as unpriced_runs,
                   count(*) filter (where r.is_completed and r.cost_info->>'billing_tier' is null) as uncosted_runs,
                   coalesce(sum(l.charged), 0) as charged
            from workflow_runs r
            join workflows w on w.id = r.workflow_id
            join organizations o on o.id = w.organization_id
            left join users u on u.id = w.user_id
            left join billing_wallets wl on wl.organization_id = w.organization_id
            left join (
                select workflow_run_id, -sum(amount_minor) as charged
                from billing_ledger_entries where entry_type = 'debit' and workflow_run_id is not null
                group by workflow_run_id
            ) l on l.workflow_run_id = r.id
            where r.created_at >= :start_at and r.created_at < :end_at
            group by w.organization_id, o.name, w.user_id, u.email, wl.balance_minor
            order by our_total desc
        """)
        async with self.async_session() as session:
            result = await session.execute(
                sql,
                {
                    "start_at": start_at,
                    "end_at": end_at,
                    "textchat": WorkflowRunMode.TEXTCHAT.value,
                },
            )
            return [dict(row) for row in result.mappings().all()]
