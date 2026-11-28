"""SaaS platform tables: what an organization pays Ringent for (plans, subscriptions),
what it used (usage events), and how Ringent supports it (tickets, pilots).

``billing_*`` (the prepaid wallet) stays as it is. Nothing here touches ``gym_*`` or ``crm_*``:
what a member pays a gym is the customer's data, not Ringent's revenue.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)

from api.db.models import Base


def _now():
    return datetime.now(UTC)


def _org(unique: bool = False):
    return Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=not unique,
        unique=unique,
    )


class BillingPlanModel(Base):
    """A plan the platform sells. Limits live here, not in code: ``limits`` keys are
    ``agents``, ``team_members``, ``call_minutes`` (a hard cap per period), ``included_minutes`` (minutes the
    plan pays for; more are taken from the wallet), ``storage_mb`` and
    ``integrations`` (a list of provider names); a missing key means no limit."""

    __tablename__ = "billing_plans"

    id = Column(Integer, primary_key=True)
    code = Column(String(40), nullable=False, unique=True)
    name = Column(String(80), nullable=False)
    description = Column(String(300), nullable=True)
    # None until the platform sets a price; nothing is invented.
    price_minor = Column(BigInteger, nullable=True)
    currency = Column(String(3), nullable=False, default="INR", server_default="INR")
    interval = Column(
        String(8), nullable=False, default="month", server_default="month"
    )
    trial_days = Column(Integer, nullable=False, default=0, server_default="0")
    limits = Column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    features = Column(JSON, nullable=False, default=list, server_default=text("'[]'"))
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )


class OrganizationSubscriptionModel(Base):
    """One subscription per organization. An organization without a row is on no plan and
    has no plan limits (only its wallet and approval status apply)."""

    __tablename__ = "organization_subscriptions"

    id = Column(Integer, primary_key=True)
    organization_id = _org(unique=True)
    plan_id = Column(Integer, ForeignKey("billing_plans.id"), nullable=False)
    # trialing | active | past_due | cancelled | expired
    status = Column(String(16), nullable=False)
    trial_ends_at = Column(DateTime(timezone=True), nullable=True)
    current_period_start = Column(DateTime(timezone=True), nullable=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    # test | manual | razorpay
    provider = Column(String(16), nullable=False, default="manual")
    provider_ref = Column(String(80), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )


class SubscriptionEventModel(Base):
    """Append-only plan history: the subscription's billing history."""

    __tablename__ = "subscription_events"
    __table_args__ = (Index("ix_subscription_events_org", "organization_id", "id"),)

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    # trial_started | plan_changed | renewed | payment_failed | cancel_scheduled |
    # cancelled | resumed | expired | suspended_by_admin
    kind = Column(String(32), nullable=False)
    from_plan_id = Column(Integer, ForeignKey("billing_plans.id"), nullable=True)
    to_plan_id = Column(Integer, ForeignKey("billing_plans.id"), nullable=True)
    actor_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    amount_minor = Column(BigInteger, nullable=True)
    details = Column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class UsageEventModel(Base):
    """One measured amount of usage. ``event_key`` is derived from the source (run id and
    kind), so recording the same run twice writes nothing the second time."""

    __tablename__ = "usage_events"
    __table_args__ = (
        UniqueConstraint("organization_id", "event_key", name="uq_usage_events_key"),
        Index("ix_usage_events_org_time", "organization_id", "occurred_at"),
        Index(
            "ix_usage_events_org_kind_time", "organization_id", "kind", "occurred_at"
        ),
    )

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    event_key = Column(String(96), nullable=False)
    # call_seconds | llm_tokens | stt_seconds | tts_chars | telephony | storage_bytes
    kind = Column(String(24), nullable=False)
    direction = Column(String(10), nullable=True)
    succeeded = Column(Boolean, nullable=True)
    workflow_id = Column(
        Integer, ForeignKey("workflows.id", ondelete="SET NULL"), nullable=True
    )
    workflow_run_id = Column(
        Integer, ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True
    )
    provider = Column(String(80), nullable=True)
    quantity = Column(Numeric(18, 4), nullable=False)
    # Paise. None when no rate is known: unknown is never recorded as free.
    cost_minor = Column(Numeric(18, 2), nullable=True)
    # provider (reported by the provider) | estimated (from Ringent's configured rates)
    cost_source = Column(String(10), nullable=True)
    occurred_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    meta = Column(JSON, nullable=False, default=dict, server_default=text("'{}'"))


class SupportTicketModel(Base):
    __tablename__ = "support_tickets"
    __table_args__ = (Index("ix_support_tickets_status", "status", "id"),)

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    subject = Column(String(200), nullable=False)
    body = Column(Text, nullable=False)
    # open | in_progress | waiting_customer | resolved | closed
    status = Column(String(20), nullable=False, default="open")
    # low | normal | high | urgent
    priority = Column(String(10), nullable=False, default="normal")
    # general | call_quality | billing | integration | agent | other
    category = Column(String(20), nullable=False, default="general")
    workflow_run_id = Column(
        Integer, ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True
    )
    # Non-sensitive facts about the failed call or integration, captured at creation.
    context = Column(JSON, nullable=False, default=dict, server_default=text("'{}'"))
    assigned_to = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class SupportTicketNoteModel(Base):
    """A reply on a ticket. ``internal`` notes are for platform staff and never reach the customer."""

    __tablename__ = "support_ticket_notes"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(
        Integer,
        ForeignKey("support_tickets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # customer | staff
    author_kind = Column(String(10), nullable=False)
    internal = Column(Boolean, nullable=False, default=False, server_default="false")
    body = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class PilotOrganizationModel(Base):
    """Marks an organization as part of a controlled pilot."""

    __tablename__ = "pilot_organizations"

    id = Column(Integer, primary_key=True)
    organization_id = _org(unique=True)
    template = Column(String(40), nullable=True)
    # invited | onboarding | live | paused | ended
    stage = Column(String(16), nullable=False, default="onboarding")
    notes = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)


class PilotItemModel(Base):
    """Customer feedback or a reported issue from a pilot organization."""

    __tablename__ = "pilot_items"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    # feedback | issue
    kind = Column(String(10), nullable=False)
    title = Column(String(200), nullable=False)
    body = Column(Text, nullable=True)
    # low | medium | high (issues)
    severity = Column(String(8), nullable=False, default="medium")
    # open | in_progress | resolved | wont_fix
    status = Column(String(12), nullable=False, default="open")
    resolution = Column(Text, nullable=True)
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
