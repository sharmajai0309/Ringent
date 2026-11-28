"""workflow archived_at

Revision ID: c8e4f2a6b1d7
Revises: b7d3e9f1c2a4
Create Date: 2026-10-26 10:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8e4f2a6b1d7"
down_revision: Union[str, None] = "b7d3e9f1c2a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # When an agent was deleted (archived). A deleted agent is removed for good this many
    # days later; until then it can be restored. Nullable: active agents have none.
    op.add_column(
        "workflows",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Agents archived before this change have no date. Starting their clock now gives them
    # the full retention period instead of deleting them on the first run of the cleanup.
    op.execute(
        "UPDATE workflows SET archived_at = now() WHERE status = 'archived'::workflow_status"
    )


def downgrade() -> None:
    op.drop_column("workflows", "archived_at")
