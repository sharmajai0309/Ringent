"""organization account type

Revision ID: e3b7c9d1a5f2
Revises: d8a2c4e6f1b3
Create Date: 2026-10-22 20:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e3b7c9d1a5f2"
down_revision: Union[str, None] = "d8a2c4e6f1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing organizations keep today's behaviour: they count as developers.
    op.add_column(
        "organizations",
        sa.Column(
            "account_type", sa.String(), nullable=False, server_default="developer"
        ),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "account_type_locked",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("organizations", "account_type_locked")
    op.drop_column("organizations", "account_type")
