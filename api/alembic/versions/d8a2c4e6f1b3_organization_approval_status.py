"""organization approval status

Revision ID: d8a2c4e6f1b3
Revises: c6f1a8b3d9e5
Create Date: 2026-10-07 15:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d8a2c4e6f1b3"
down_revision: Union[str, None] = "c6f1a8b3d9e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing organizations stay usable: the server default approves them.
    op.add_column(
        "organizations",
        sa.Column("status", sa.String(), nullable=False, server_default="approved"),
    )
    op.add_column(
        "organizations", sa.Column("status_reason", sa.String(), nullable=True)
    )
    op.add_column(
        "organizations",
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column("status_changed_by", sa.Integer(), nullable=True),
    )
    op.create_index("ix_organizations_status", "organizations", ["status"])


def downgrade() -> None:
    op.drop_index("ix_organizations_status", table_name="organizations")
    op.drop_column("organizations", "status_changed_by")
    op.drop_column("organizations", "status_changed_at")
    op.drop_column("organizations", "status_reason")
    op.drop_column("organizations", "status")
