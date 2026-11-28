"""external_operations: writes to outside systems, so a retry cannot repeat them

Revision ID: d1a7c3e9f5b2
Revises: c8e4f2a6b1d7
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1a7c3e9f5b2"
down_revision: Union[str, None] = "c8e4f2a6b1d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_operations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_run_id",
            sa.Integer(),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("operation_key", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(48), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organization_id", "operation_key", name="uq_external_operations_org_key"
        ),
    )
    op.create_index(
        "ix_external_operations_run", "external_operations", ["workflow_run_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_external_operations_run", table_name="external_operations")
    op.drop_table("external_operations")
