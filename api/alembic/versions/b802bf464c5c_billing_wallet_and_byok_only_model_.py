"""billing wallet and byok only model config

Adds the local prepaid billing tables (wallets, ledger, Razorpay orders) and
removes model configurations that pointed at the retired Dograh-managed model
service: organization configs in "dograh" mode, workflow-level v2 overrides in
"dograh" mode, and per-service model overrides whose provider is "dograh".
Affected organizations fall back to the "empty" state and configure BYOK keys.

Revision ID: b802bf464c5c
Revises: 3a7b91c5d402
Create Date: 2026-10-04 20:00:26.675084

"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b802bf464c5c"
down_revision: Union[str, None] = "3a7b91c5d402"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_V2_OVERRIDE_KEY = "model_configuration_v2_override"


def _strip_dograh_from_workflow_configurations(config):
    """Return a cleaned copy, or None when nothing referenced Dograh."""
    if not isinstance(config, dict):
        return None
    changed = False
    cleaned = dict(config)

    override = cleaned.get(_V2_OVERRIDE_KEY)
    if isinstance(override, dict) and override.get("mode") == "dograh":
        cleaned.pop(_V2_OVERRIDE_KEY)
        changed = True

    model_overrides = cleaned.get("model_overrides")
    if isinstance(model_overrides, dict):
        kept = {
            service: value
            for service, value in model_overrides.items()
            if not (isinstance(value, dict) and value.get("provider") == "dograh")
        }
        if kept != model_overrides:
            cleaned["model_overrides"] = kept
            changed = True

    return cleaned if changed else None


def _clean_table(connection, table: str) -> None:
    rows = connection.execute(
        sa.text(
            f"SELECT id, workflow_configurations FROM {table} "
            "WHERE workflow_configurations::text LIKE '%dograh%'"
        )
    ).fetchall()
    for row_id, config in rows:
        if isinstance(config, str):
            config = json.loads(config)
        cleaned = _strip_dograh_from_workflow_configurations(config)
        if cleaned is None:
            continue
        connection.execute(
            sa.text(
                f"UPDATE {table} SET workflow_configurations = CAST(:config AS json) "
                "WHERE id = :id"
            ),
            {"config": json.dumps(cleaned), "id": row_id},
        )


def upgrade() -> None:
    op.create_table(
        "billing_wallets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column(
            "balance_minor",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "currency", sa.String(length=3), server_default="INR", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id"),
    )
    op.create_table(
        "billing_orders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("razorpay_order_id", sa.String(length=64), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "currency", sa.String(length=3), server_default="INR", nullable=False
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("razorpay_order_id"),
    )
    op.create_index(
        op.f("ix_billing_orders_organization_id"),
        "billing_orders",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "billing_ledger_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("entry_type", sa.String(length=32), nullable=False),
        sa.Column("origin", sa.String(length=32), nullable=True),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("balance_after_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "currency", sa.String(length=3), server_default="INR", nullable=False
        ),
        sa.Column("workflow_run_id", sa.Integer(), nullable=True),
        sa.Column("billable_seconds", sa.Integer(), nullable=True),
        sa.Column("razorpay_order_id", sa.String(length=64), nullable=True),
        sa.Column("razorpay_payment_id", sa.String(length=64), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("meta", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("razorpay_payment_id"),
        sa.UniqueConstraint(
            "workflow_run_id", "entry_type", name="uq_billing_ledger_run_entry_type"
        ),
    )
    op.create_index(
        op.f("ix_billing_ledger_entries_created_at"),
        "billing_ledger_entries",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_billing_ledger_org_created",
        "billing_ledger_entries",
        ["organization_id", "created_at"],
        unique=False,
    )

    connection = op.get_bind()
    connection.execute(
        sa.text(
            "DELETE FROM organization_configurations "
            "WHERE key = 'MODEL_CONFIGURATION_V2' AND value::jsonb ->> 'mode' = 'dograh'"
        )
    )
    _clean_table(connection, "workflows")
    _clean_table(connection, "workflow_definitions")


def downgrade() -> None:
    # Removed Dograh-managed configurations are not restored.
    op.drop_index("ix_billing_ledger_org_created", table_name="billing_ledger_entries")
    op.drop_index(
        op.f("ix_billing_ledger_entries_created_at"),
        table_name="billing_ledger_entries",
    )
    op.drop_table("billing_ledger_entries")
    op.drop_index(
        op.f("ix_billing_orders_organization_id"), table_name="billing_orders"
    )
    op.drop_table("billing_orders")
    op.drop_table("billing_wallets")
