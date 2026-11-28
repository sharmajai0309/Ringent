"""do-not-call numbers

Revision ID: e8b4f6c2d0a1
Revises: d7a3e5b1c9f2
Create Date: 2026-10-07 13:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8b4f6c2d0a1"
down_revision: Union[str, None] = "d7a3e5b1c9f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "do_not_call_numbers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("phone_number", sa.String(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("workflow_run_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["workflow_runs.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "phone_number", name="uq_do_not_call_org_phone"
        ),
    )
    op.create_index(
        "ix_do_not_call_numbers_id", "do_not_call_numbers", ["id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_do_not_call_numbers_id", table_name="do_not_call_numbers")
    op.drop_table("do_not_call_numbers")
