"""saas platform: plans, subscriptions, usage events, support tickets, pilots

Revision ID: f3a9d1b7c2e4
Revises: e5c2b8f4a1d9
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f3a9d1b7c2e4"
down_revision: Union[str, None] = "e5c2b8f4a1d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _org(unique: bool = False) -> sa.Column:
    return sa.Column(
        "organization_id",
        sa.Integer(),
        sa.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        unique=unique,
    )


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.add_column("users", sa.Column("platform_role", sa.String(16), nullable=True))

    op.create_table(
        "billing_plans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.String(300), nullable=True),
        sa.Column("price_minor", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("interval", sa.String(8), nullable=False, server_default="month"),
        sa.Column("trial_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("limits", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "features", sa.JSON(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        _ts("created_at"),
        _ts("updated_at"),
    )

    op.create_table(
        "organization_subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        _org(unique=True),
        sa.Column(
            "plan_id", sa.Integer(), sa.ForeignKey("billing_plans.id"), nullable=False
        ),
        sa.Column("status", sa.String(16), nullable=False),
        _ts("trial_ends_at", True),
        _ts("current_period_start", True),
        _ts("current_period_end", True),
        sa.Column(
            "cancel_at_period_end", sa.Boolean(), nullable=False, server_default="false"
        ),
        _ts("cancelled_at", True),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("provider_ref", sa.String(80), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
    )

    op.create_table(
        "subscription_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        _org(),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column(
            "from_plan_id",
            sa.Integer(),
            sa.ForeignKey("billing_plans.id"),
            nullable=True,
        ),
        sa.Column(
            "to_plan_id", sa.Integer(), sa.ForeignKey("billing_plans.id"), nullable=True
        ),
        sa.Column(
            "actor_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        _ts("created_at"),
    )
    op.create_index(
        "ix_subscription_events_org", "subscription_events", ["organization_id", "id"]
    )

    op.create_table(
        "usage_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        _org(),
        sa.Column("event_key", sa.String(96), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("direction", sa.String(10), nullable=True),
        sa.Column("succeeded", sa.Boolean(), nullable=True),
        sa.Column(
            "workflow_id",
            sa.Integer(),
            sa.ForeignKey("workflows.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "workflow_run_id",
            sa.Integer(),
            sa.ForeignKey("workflow_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider", sa.String(80), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False),
        sa.Column("cost_minor", sa.Numeric(18, 2), nullable=True),
        sa.Column("cost_source", sa.String(10), nullable=True),
        _ts("occurred_at"),
        sa.Column("meta", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.UniqueConstraint("organization_id", "event_key", name="uq_usage_events_key"),
    )
    op.create_index(
        "ix_usage_events_org_time", "usage_events", ["organization_id", "occurred_at"]
    )
    op.create_index(
        "ix_usage_events_org_kind_time",
        "usage_events",
        ["organization_id", "kind", "occurred_at"],
    )
    op.create_index(
        "ix_usage_events_organization_id", "usage_events", ["organization_id"]
    )

    op.create_table(
        "support_tickets",
        sa.Column("id", sa.Integer(), primary_key=True),
        _org(),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("priority", sa.String(10), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column(
            "workflow_run_id",
            sa.Integer(),
            sa.ForeignKey("workflow_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("context", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "assigned_to",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _ts("created_at"),
        _ts("updated_at"),
        _ts("resolved_at", True),
    )
    op.create_index("ix_support_tickets_status", "support_tickets", ["status", "id"])
    op.create_index(
        "ix_support_tickets_organization_id", "support_tickets", ["organization_id"]
    )

    op.create_table(
        "support_ticket_notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("support_tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "author_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("author_kind", sa.String(10), nullable=False),
        sa.Column("internal", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("body", sa.Text(), nullable=False),
        _ts("created_at"),
    )
    op.create_index(
        "ix_support_ticket_notes_ticket_id", "support_ticket_notes", ["ticket_id"]
    )

    op.create_table(
        "pilot_organizations",
        sa.Column("id", sa.Integer(), primary_key=True),
        _org(unique=True),
        sa.Column("template", sa.String(40), nullable=True),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        _ts("started_at"),
        _ts("ended_at", True),
    )

    op.create_table(
        "pilot_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        _org(),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        _ts("created_at"),
        _ts("resolved_at", True),
    )
    op.create_index(
        "ix_pilot_items_organization_id", "pilot_items", ["organization_id"]
    )


def downgrade() -> None:
    for table in (
        "pilot_items",
        "pilot_organizations",
        "support_ticket_notes",
        "support_tickets",
        "usage_events",
        "subscription_events",
        "organization_subscriptions",
        "billing_plans",
    ):
        op.drop_table(table)
    op.drop_column("users", "platform_role")
