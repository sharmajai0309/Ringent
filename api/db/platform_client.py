"""Queries for the SaaS platform tables (api/db/platform_models.py).

Organization-facing methods take ``organization_id`` first and filter by it. The ``platform_*``
methods read across organizations and are only reachable from the platform admin routes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from api.db.base_client import BaseDBClient
from api.db.business_context import unscoped
from api.db.crm_models import (
    CrmActivityModel,
    CrmAppointmentModel,
    CrmConnectionModel,
    CrmContactModel,
    CrmPipelineStageModel,
    CrmSyncJobModel,
    CrmTaskModel,
    GymMembershipModel,
)
from api.db.models import (
    KnowledgeBaseDocumentModel,
    OrganizationModel,
    WebhookDeliveryModel,
    WorkflowModel,
    WorkflowRunModel,
    organization_users_association,
)
from api.db.platform_models import (
    BillingPlanModel,
    OrganizationSubscriptionModel,
    PilotItemModel,
    PilotOrganizationModel,
    SubscriptionEventModel,
    SupportTicketModel,
    SupportTicketNoteModel,
    UsageEventModel,
)

# How a call that broke ends (``gathered_context.call_status``); runs have no failed state.
FAILED_CALL_STATUSES = ("pipeline_error", "unexpected_error", "system_cancelled")


def _like(text: str) -> str:
    return (
        "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    )


class PlatformClient(BaseDBClient):
    # ---- plans -------------------------------------------------------------
    async def list_plans(self, *, active_only: bool = False) -> list[BillingPlanModel]:
        async with self.async_session() as session:
            query = select(BillingPlanModel).order_by(
                BillingPlanModel.sort_order, BillingPlanModel.id
            )
            if active_only:
                query = query.where(BillingPlanModel.is_active.is_(True))
            return list((await session.execute(query)).scalars().all())

    async def get_plan(self, plan_id: int) -> BillingPlanModel | None:
        async with self.async_session() as session:
            return await session.get(BillingPlanModel, plan_id)

    async def get_plan_by_code(self, code: str) -> BillingPlanModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(BillingPlanModel).where(BillingPlanModel.code == code)
                )
            ).scalar_one_or_none()

    async def save_plan(self, code: str, **values: Any) -> BillingPlanModel:
        async with self.async_session() as session:
            plan = (
                await session.execute(
                    select(BillingPlanModel).where(BillingPlanModel.code == code)
                )
            ).scalar_one_or_none()
            if plan is None:
                plan = BillingPlanModel(code=code, **values)
                session.add(plan)
            else:
                for key, value in values.items():
                    setattr(plan, key, value)
            await session.commit()
            await session.refresh(plan)
            return plan

    # ---- subscriptions ------------------------------------------------------
    async def get_subscription(
        self, organization_id: int
    ) -> tuple[OrganizationSubscriptionModel, BillingPlanModel] | None:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(OrganizationSubscriptionModel, BillingPlanModel)
                    .join(
                        BillingPlanModel,
                        BillingPlanModel.id == OrganizationSubscriptionModel.plan_id,
                    )
                    .where(
                        OrganizationSubscriptionModel.organization_id == organization_id
                    )
                )
            ).first()
            return (row[0], row[1]) if row else None

    async def save_subscription(
        self, organization_id: int, **values: Any
    ) -> OrganizationSubscriptionModel:
        async with self.async_session() as session:
            sub = (
                await session.execute(
                    select(OrganizationSubscriptionModel).where(
                        OrganizationSubscriptionModel.organization_id == organization_id
                    )
                )
            ).scalar_one_or_none()
            if sub is None:
                sub = OrganizationSubscriptionModel(
                    organization_id=organization_id, **values
                )
                session.add(sub)
            else:
                for key, value in values.items():
                    setattr(sub, key, value)
            await session.commit()
            await session.refresh(sub)
            return sub

    async def add_subscription_event(
        self, organization_id: int, kind: str, **values: Any
    ) -> SubscriptionEventModel:
        async with self.async_session() as session:
            event = SubscriptionEventModel(
                organization_id=organization_id, kind=kind, **values
            )
            session.add(event)
            await session.commit()
            await session.refresh(event)
            return event

    async def list_subscription_events(
        self, organization_id: int, limit: int = 50
    ) -> list[SubscriptionEventModel]:
        async with self.async_session() as session:
            return list(
                (
                    await session.execute(
                        select(SubscriptionEventModel)
                        .where(
                            SubscriptionEventModel.organization_id == organization_id
                        )
                        .order_by(SubscriptionEventModel.id.desc())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )

    async def list_subscriptions_due(
        self, now: datetime
    ) -> list[OrganizationSubscriptionModel]:
        """Trials that ended and periods that ran out, for the renewal sweep."""
        async with self.async_session() as session:
            return list(
                (
                    await session.execute(
                        select(OrganizationSubscriptionModel).where(
                            or_(
                                and_(
                                    OrganizationSubscriptionModel.status == "trialing",
                                    OrganizationSubscriptionModel.trial_ends_at <= now,
                                ),
                                and_(
                                    OrganizationSubscriptionModel.status.in_(
                                        ("active", "past_due")
                                    ),
                                    OrganizationSubscriptionModel.current_period_end
                                    <= now,
                                ),
                            )
                        )
                    )
                )
                .scalars()
                .all()
            )

    # ---- measured usage -----------------------------------------------------
    async def add_usage_events(self, events: list[dict[str, Any]]) -> int:
        """Insert events; one already recorded under the same key is skipped. Returns how many were new."""
        if not events:
            return 0
        # One INSERT takes its columns from the first row, so every row names every column.
        columns = (
            "direction",
            "succeeded",
            "workflow_id",
            "workflow_run_id",
            "provider",
            "cost_minor",
            "cost_source",
        )
        events = [{**{c: None for c in columns}, **e} for e in events]
        async with self.async_session() as session:
            result = await session.execute(
                insert(UsageEventModel)
                .values(events)
                .on_conflict_do_nothing(constraint="uq_usage_events_key")
                .returning(UsageEventModel.id)
            )
            await session.commit()
            return len(result.all())

    async def usage_totals(
        self,
        organization_id: int | None,
        start: datetime,
        end: datetime,
        group_by: str = "kind",
    ) -> list[dict[str, Any]]:
        """Sums by ``kind``, ``provider``, ``workflow`` or ``day``. Costs are split by source
        so estimated and provider-reported amounts are never added together; ``unpriced``
        counts events with no rate."""
        columns = {
            "kind": UsageEventModel.kind,
            "provider": func.coalesce(UsageEventModel.provider, ""),
            "workflow": func.coalesce(UsageEventModel.workflow_id, 0),
            "day": func.to_char(
                func.timezone("UTC", UsageEventModel.occurred_at), "YYYY-MM-DD"
            ),
        }
        group = columns[group_by]
        cost = lambda source: func.coalesce(  # noqa: E731
            func.sum(
                case(
                    (UsageEventModel.cost_source == source, UsageEventModel.cost_minor),
                    else_=0,
                )
            ),
            0,
        )
        where = [
            UsageEventModel.occurred_at >= start,
            UsageEventModel.occurred_at < end,
        ]
        if organization_id is not None:
            where.append(UsageEventModel.organization_id == organization_id)
        async with self.async_session() as session:
            rows = await session.execute(
                select(
                    group.label("key"),
                    UsageEventModel.kind.label("kind"),
                    func.sum(UsageEventModel.quantity).label("quantity"),
                    func.count().label("events"),
                    cost("provider").label("provider_cost_minor"),
                    cost("estimated").label("estimated_cost_minor"),
                    func.count()
                    .filter(
                        UsageEventModel.cost_minor.is_(None),
                        UsageEventModel.kind.in_(
                            ("llm_tokens", "stt_seconds", "tts_chars", "telephony")
                        ),
                    )
                    .label("unpriced"),
                )
                .where(*where)
                .group_by(group, UsageEventModel.kind)
                .order_by(group, UsageEventModel.kind)
            )
            return [
                {
                    "key": r.key,
                    "kind": r.kind,
                    "quantity": float(r.quantity or 0),
                    "events": int(r.events),
                    "provider_cost_minor": float(r.provider_cost_minor),
                    "estimated_cost_minor": float(r.estimated_cost_minor),
                    "unpriced_events": int(r.unpriced),
                }
                for r in rows.all()
            ]

    async def call_seconds_between(
        self, organization_id: int, start: datetime, end: datetime
    ) -> float:
        async with self.async_session() as session:
            return float(
                (
                    await session.execute(
                        select(
                            func.coalesce(func.sum(UsageEventModel.quantity), 0)
                        ).where(
                            UsageEventModel.organization_id == organization_id,
                            UsageEventModel.kind == "call_seconds",
                            UsageEventModel.occurred_at >= start,
                            UsageEventModel.occurred_at < end,
                        )
                    )
                ).scalar_one()
            )

    async def count_active_agents(self, organization_id: int) -> int:
        async with self.async_session() as session:
            return int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowModel)
                        .where(
                            WorkflowModel.organization_id == organization_id,
                            WorkflowModel.status == "active",
                        )
                    )
                ).scalar_one()
            )

    async def count_team_members(self, organization_id: int) -> int:
        async with self.async_session() as session:
            return int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(organization_users_association)
                        .where(
                            organization_users_association.c.organization_id
                            == organization_id
                        )
                    )
                ).scalar_one()
            )

    async def knowledge_storage_bytes(self, organization_id: int) -> int:
        """Bytes of uploaded knowledge documents. Call recordings are not counted: their size is not stored."""
        async with self.async_session() as session:
            return int(
                (
                    await session.execute(
                        select(
                            func.coalesce(
                                func.sum(KnowledgeBaseDocumentModel.file_size_bytes), 0
                            )
                        ).where(
                            KnowledgeBaseDocumentModel.organization_id
                            == organization_id
                        )
                    )
                ).scalar_one()
            )

    # ---- support ------------------------------------------------------------
    async def create_ticket(
        self, organization_id: int, **values: Any
    ) -> SupportTicketModel:
        async with self.async_session() as session:
            ticket = SupportTicketModel(organization_id=organization_id, **values)
            session.add(ticket)
            await session.commit()
            await session.refresh(ticket)
            return ticket

    async def get_ticket(
        self, ticket_id: int, organization_id: int | None = None
    ) -> SupportTicketModel | None:
        """``organization_id=None`` is the platform's view; an organization only ever gets its own."""
        async with self.async_session() as session:
            query = select(SupportTicketModel).where(SupportTicketModel.id == ticket_id)
            if organization_id is not None:
                query = query.where(
                    SupportTicketModel.organization_id == organization_id
                )
            return (await session.execute(query)).scalar_one_or_none()

    async def list_tickets(
        self,
        *,
        organization_id: int | None,
        created_by: int | None = None,
        status: str | None = None,
        priority: str | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[tuple[SupportTicketModel, str | None]], int]:
        where = []
        if created_by is not None:
            where.append(SupportTicketModel.created_by == created_by)
        if organization_id is not None:
            where.append(SupportTicketModel.organization_id == organization_id)
        if status:
            where.append(SupportTicketModel.status == status)
        if priority:
            where.append(SupportTicketModel.priority == priority)
        if search:
            where.append(SupportTicketModel.subject.ilike(_like(search), escape="\\"))
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(SupportTicketModel).where(*where)
                )
            ).scalar_one()
            rows = await session.execute(
                select(SupportTicketModel, OrganizationModel.name)
                .join(
                    OrganizationModel,
                    OrganizationModel.id == SupportTicketModel.organization_id,
                )
                .where(*where)
                .order_by(SupportTicketModel.id.desc())
                .offset(offset)
                .limit(limit)
            )
            return [(r[0], r[1]) for r in rows.all()], int(total)

    async def update_ticket(
        self, ticket_id: int, **values: Any
    ) -> SupportTicketModel | None:
        async with self.async_session() as session:
            ticket = await session.get(SupportTicketModel, ticket_id)
            if ticket is None:
                return None
            for key, value in values.items():
                setattr(ticket, key, value)
            await session.commit()
            await session.refresh(ticket)
            return ticket

    async def add_ticket_note(
        self, ticket_id: int, **values: Any
    ) -> SupportTicketNoteModel:
        async with self.async_session() as session:
            note = SupportTicketNoteModel(ticket_id=ticket_id, **values)
            session.add(note)
            await session.execute(
                update(SupportTicketModel)
                .where(SupportTicketModel.id == ticket_id)
                .values(updated_at=datetime.now(UTC))
            )
            await session.commit()
            await session.refresh(note)
            return note

    async def list_ticket_notes(
        self, ticket_id: int, *, include_internal: bool
    ) -> list[SupportTicketNoteModel]:
        async with self.async_session() as session:
            query = select(SupportTicketNoteModel).where(
                SupportTicketNoteModel.ticket_id == ticket_id
            )
            if not include_internal:
                query = query.where(SupportTicketNoteModel.internal.is_(False))
            return list(
                (await session.execute(query.order_by(SupportTicketNoteModel.id)))
                .scalars()
                .all()
            )

    # ---- pilots -------------------------------------------------------------
    async def get_pilot(self, organization_id: int) -> PilotOrganizationModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(PilotOrganizationModel).where(
                        PilotOrganizationModel.organization_id == organization_id
                    )
                )
            ).scalar_one_or_none()

    async def save_pilot(
        self, organization_id: int, **values: Any
    ) -> PilotOrganizationModel:
        async with self.async_session() as session:
            pilot = (
                await session.execute(
                    select(PilotOrganizationModel).where(
                        PilotOrganizationModel.organization_id == organization_id
                    )
                )
            ).scalar_one_or_none()
            if pilot is None:
                pilot = PilotOrganizationModel(
                    organization_id=organization_id, **values
                )
                session.add(pilot)
            else:
                for key, value in values.items():
                    setattr(pilot, key, value)
            await session.commit()
            await session.refresh(pilot)
            return pilot

    async def list_pilots(self) -> list[tuple[PilotOrganizationModel, str | None]]:
        async with self.async_session() as session:
            rows = await session.execute(
                select(PilotOrganizationModel, OrganizationModel.name)
                .join(
                    OrganizationModel,
                    OrganizationModel.id == PilotOrganizationModel.organization_id,
                )
                .order_by(PilotOrganizationModel.id)
            )
            return [(r[0], r[1]) for r in rows.all()]

    async def create_pilot_item(
        self, organization_id: int, **values: Any
    ) -> PilotItemModel:
        async with self.async_session() as session:
            item = PilotItemModel(organization_id=organization_id, **values)
            session.add(item)
            await session.commit()
            await session.refresh(item)
            return item

    async def list_pilot_items(
        self, organization_id: int | None, *, kind: str | None = None
    ) -> list[PilotItemModel]:
        async with self.async_session() as session:
            query = select(PilotItemModel)
            if organization_id is not None:
                query = query.where(PilotItemModel.organization_id == organization_id)
            if kind:
                query = query.where(PilotItemModel.kind == kind)
            return list(
                (await session.execute(query.order_by(PilotItemModel.id.desc())))
                .scalars()
                .all()
            )

    async def update_pilot_item(
        self, item_id: int, **values: Any
    ) -> PilotItemModel | None:
        async with self.async_session() as session:
            item = await session.get(PilotItemModel, item_id)
            if item is None:
                return None
            for key, value in values.items():
                setattr(item, key, value)
            await session.commit()
            await session.refresh(item)
            return item

    # ---- platform-wide reads (platform admin only) ----------------------------
    async def platform_run_counts(self, since: datetime) -> dict[str, int]:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(
                        func.count(),
                        func.count().filter(WorkflowRunModel.is_completed.is_(True)),
                        func.count().filter(
                            WorkflowRunModel.gathered_context["call_status"]
                            .as_string()
                            .in_(FAILED_CALL_STATUSES)
                        ),
                    ).where(WorkflowRunModel.created_at >= since)
                )
            ).one()
            return {
                "runs": int(row[0]),
                "completed": int(row[1]),
                "failed": int(row[2]),
            }

    async def platform_active_agents(self) -> int:
        async with self.async_session() as session:
            return int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowModel)
                        .where(WorkflowModel.status == "active")
                    )
                ).scalar_one()
            )

    async def platform_subscription_counts(self) -> dict[str, int]:
        async with self.async_session() as session:
            rows = await session.execute(
                select(OrganizationSubscriptionModel.status, func.count()).group_by(
                    OrganizationSubscriptionModel.status
                )
            )
            return {s: int(c) for s, c in rows.all()}

    async def platform_failed_work(
        self, limit: int = 25
    ) -> dict[str, list[dict[str, Any]]]:
        """Webhook deliveries given up on, CRM sync jobs that failed, and connections in error.
        Error text is the provider's message; payloads and credentials are never selected."""
        async with self.async_session() as session:
            hooks = (
                await session.execute(
                    select(
                        WebhookDeliveryModel.id,
                        WebhookDeliveryModel.organization_id,
                        WebhookDeliveryModel.webhook_name,
                        WebhookDeliveryModel.workflow_run_id,
                    )
                    .where(WebhookDeliveryModel.status == "dead_letter")
                    .order_by(WebhookDeliveryModel.id.desc())
                    .limit(limit)
                )
            ).all()
            jobs = (
                await session.execute(
                    select(
                        CrmSyncJobModel.id,
                        CrmSyncJobModel.organization_id,
                        CrmSyncJobModel.record_type,
                        CrmSyncJobModel.status,
                        CrmSyncJobModel.attempts,
                        CrmSyncJobModel.last_error,
                    )
                    .where(CrmSyncJobModel.status.in_(("failed", "conflict")))
                    .order_by(CrmSyncJobModel.id.desc())
                    .limit(limit)
                )
            ).all()
            conns = (
                await session.execute(
                    select(
                        CrmConnectionModel.id,
                        CrmConnectionModel.organization_id,
                        CrmConnectionModel.provider,
                        CrmConnectionModel.last_error,
                    )
                    .where(CrmConnectionModel.status == "error")
                    .limit(limit)
                )
            ).all()
        return {
            "webhooks": [dict(r._mapping) for r in hooks],
            "crm_sync": [dict(r._mapping) for r in jobs],
            "integrations": [dict(r._mapping) for r in conns],
        }

    async def platform_list_organizations(
        self, *, search: str | None, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        where = []
        if search:
            where.append(
                or_(
                    OrganizationModel.name.ilike(_like(search), escape="\\"),
                    OrganizationModel.provider_id.ilike(_like(search), escape="\\"),
                )
            )
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(OrganizationModel).where(*where)
                )
            ).scalar_one()
            rows = await session.execute(
                select(
                    OrganizationModel.id,
                    OrganizationModel.name,
                    OrganizationModel.provider_id,
                    OrganizationModel.status,
                    OrganizationModel.created_at,
                    BillingPlanModel.code.label("plan_code"),
                    OrganizationSubscriptionModel.status.label("subscription_status"),
                    PilotOrganizationModel.stage.label("pilot_stage"),
                )
                .outerjoin(
                    OrganizationSubscriptionModel,
                    OrganizationSubscriptionModel.organization_id
                    == OrganizationModel.id,
                )
                .outerjoin(
                    BillingPlanModel,
                    BillingPlanModel.id == OrganizationSubscriptionModel.plan_id,
                )
                .outerjoin(
                    PilotOrganizationModel,
                    PilotOrganizationModel.organization_id == OrganizationModel.id,
                )
                .where(*where)
                .order_by(OrganizationModel.id.desc())
                .offset(offset)
                .limit(limit)
            )
            return [dict(r._mapping) for r in rows.all()], int(total)

    # ---- organization dashboard ------------------------------------------------
    async def org_call_stats(
        self, organization_id: int, start: datetime, end: datetime
    ) -> dict[str, Any]:
        """Calls (text chats excluded) by the run's own stored duration. "Answered" means the agent
        and the caller were connected for some time; a finished call with none counts as missed."""
        seconds = WorkflowRunModel.usage_info["call_duration_seconds"].as_float()
        where = (
            WorkflowModel.organization_id == organization_id,
            WorkflowRunModel.created_at >= start,
            WorkflowRunModel.created_at < end,
            WorkflowRunModel.mode != "textchat",
        )
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(
                        func.count(),
                        func.count().filter(seconds > 0),
                        func.count().filter(
                            WorkflowRunModel.is_completed.is_(True),
                            func.coalesce(seconds, 0) <= 0,
                        ),
                        func.coalesce(func.sum(seconds), 0),
                    )
                    .select_from(WorkflowRunModel)
                    .join(
                        WorkflowModel, WorkflowModel.id == WorkflowRunModel.workflow_id
                    )
                    .where(*where)
                )
            ).one()
            by_agent = (
                await session.execute(
                    select(
                        WorkflowModel.id,
                        WorkflowModel.name,
                        func.count(),
                        func.coalesce(func.sum(seconds), 0),
                    )
                    .select_from(WorkflowRunModel)
                    .join(
                        WorkflowModel, WorkflowModel.id == WorkflowRunModel.workflow_id
                    )
                    .where(*where)
                    .group_by(WorkflowModel.id, WorkflowModel.name)
                    .order_by(func.count().desc())
                    .limit(10)
                )
            ).all()
        return {
            "total": int(total[0]),
            "answered": int(total[1]),
            "missed": int(total[2]),
            "seconds": float(total[3]),
            "agents": [
                {
                    "workflow_id": a[0],
                    "name": a[1],
                    "calls": int(a[2]),
                    "seconds": float(a[3]),
                }
                for a in by_agent
            ],
        }

    async def org_crm_counts(
        self, organization_id: int, start: datetime, end: datetime
    ) -> dict[str, Any]:
        """CRM numbers for a period, from the rows themselves (soft-deleted contacts excluded)."""
        with unscoped():  # organization-wide: counts every business
            return await self._org_crm_counts(organization_id, start, end)

    async def _org_crm_counts(
        self, organization_id: int, start: datetime, end: datetime
    ) -> dict[str, Any]:
        contact_in = (
            CrmContactModel.organization_id == organization_id,
            CrmContactModel.deleted_at.is_(None),
            CrmContactModel.created_at >= start,
            CrmContactModel.created_at < end,
        )
        appt_in = (
            CrmAppointmentModel.organization_id == organization_id,
            CrmAppointmentModel.starts_at >= start,
            CrmAppointmentModel.starts_at < end,
        )
        async with self.async_session() as session:

            async def count(*where, table):
                return int(
                    (
                        await session.execute(
                            select(func.count()).select_from(table).where(*where)
                        )
                    ).scalar_one()
                )

            leads = await count(
                *contact_in, CrmContactModel.lifecycle == "lead", table=CrmContactModel
            )
            by_agent = await count(
                *contact_in,
                CrmContactModel.created_via == "agent",
                table=CrmContactModel,
            )
            by_stage = {
                key: int(n)
                for key, n in (
                    await session.execute(
                        select(CrmPipelineStageModel.key, func.count())
                        .select_from(CrmContactModel)
                        .join(
                            CrmPipelineStageModel,
                            CrmPipelineStageModel.id == CrmContactModel.stage_id,
                        )
                        .where(*contact_in)
                        .group_by(CrmPipelineStageModel.key)
                    )
                ).all()
            }
            kinds = (
                await session.execute(
                    select(
                        CrmAppointmentModel.kind,
                        CrmAppointmentModel.status,
                        func.count(),
                    )
                    .where(*appt_in)
                    .group_by(CrmAppointmentModel.kind, CrmAppointmentModel.status)
                )
            ).all()
            follow_ups = await count(
                CrmTaskModel.organization_id == organization_id,
                CrmTaskModel.created_at >= start,
                CrmTaskModel.created_at < end,
                table=CrmTaskModel,
            )
            open_tasks = await count(
                CrmTaskModel.organization_id == organization_id,
                CrmTaskModel.status == "open",
                table=CrmTaskModel,
            )
            activities = await count(
                CrmActivityModel.organization_id == organization_id,
                CrmActivityModel.created_at >= start,
                CrmActivityModel.created_at < end,
                table=CrmActivityModel,
            )
            memberships = await count(
                GymMembershipModel.organization_id == organization_id,
                GymMembershipModel.created_at >= start,
                GymMembershipModel.created_at < end,
                table=GymMembershipModel,
            )
        return {
            "leads": leads,
            "leads_by_agent": by_agent,
            "by_stage": by_stage,
            "appointments": [
                {"kind": k, "status": st, "count": int(c)} for k, st, c in kinds
            ],
            "follow_ups": follow_ups,
            "open_tasks": open_tasks,
            "activities": activities,
            "memberships_started": memberships,
        }

    async def org_knowledge_stats(self, organization_id: int) -> dict[str, int]:
        async with self.async_session() as session:
            documents = (
                await session.execute(
                    select(func.count())
                    .select_from(KnowledgeBaseDocumentModel)
                    .where(
                        KnowledgeBaseDocumentModel.organization_id == organization_id
                    )
                )
            ).scalar_one()
        return {
            "documents": int(documents),
            "bytes": await self.knowledge_storage_bytes(organization_id),
        }
