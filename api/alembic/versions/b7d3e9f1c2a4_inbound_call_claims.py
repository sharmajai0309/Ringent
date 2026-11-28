"""inbound call claims

Revision ID: b7d3e9f1c2a4
Revises: a6e1f4b8d3c9
Create Date: 2026-10-24 23:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d3e9f1c2a4"
down_revision: Union[str, None] = "a6e1f4b8d3c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A new, empty table: no backfill, and nothing reads it until the new code
    # runs, so it can be applied before or with the deploy.
    op.create_table(
        "inbound_call_claims",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("external_call_id", sa.String(length=255), nullable=False),
        sa.Column("workflow_id", sa.Integer(), nullable=False),
        sa.Column(
            "workflow_run_id",
            sa.Integer(),
            sa.ForeignKey("workflow_runs.id", ondelete="SET NULL"),
            nullable=True,
            unique=True,
        ),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=48), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "external_call_id",
            name="_inbound_call_claim_identity_uc",
        ),
    )
    op.create_index(
        "ix_inbound_call_claims_created_at", "inbound_call_claims", ["created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_inbound_call_claims_created_at", table_name="inbound_call_claims")
    op.drop_table("inbound_call_claims")
