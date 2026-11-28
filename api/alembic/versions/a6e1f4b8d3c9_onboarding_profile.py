"""onboarding profile

Revision ID: a6e1f4b8d3c9
Revises: f4c8d2e6b1a7
Create Date: 2026-10-23 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a6e1f4b8d3c9"
down_revision: Union[str, None] = "f4c8d2e6b1a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("name", sa.String(), nullable=True))
    op.add_column("users", sa.Column("phone", sa.String(), nullable=True))
    op.add_column("users", sa.Column("job_title", sa.String(), nullable=True))
    op.add_column("organizations", sa.Column("name", sa.String(), nullable=True))
    op.add_column("organizations", sa.Column("profile", sa.JSON(), nullable=True))
    op.add_column(
        "organizations",
        sa.Column("profile_completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Organizations that exist now are already using the app: do not send them
    # through the first-run steps.
    op.execute("UPDATE organizations SET profile_completed_at = now()")


def downgrade() -> None:
    op.drop_column("organizations", "profile_completed_at")
    op.drop_column("organizations", "profile")
    op.drop_column("organizations", "name")
    op.drop_column("users", "job_title")
    op.drop_column("users", "phone")
    op.drop_column("users", "name")
