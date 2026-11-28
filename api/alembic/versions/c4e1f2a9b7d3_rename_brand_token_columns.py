"""rename brand-named usage token columns

Revision ID: c4e1f2a9b7d3
Revises: b802bf464c5c
Create Date: 2026-10-05 02:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e1f2a9b7d3"
down_revision: Union[str, None] = "b802bf464c5c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RENAMES = (
    ("organizations", "quota_dograh_tokens", "quota_tokens"),
    ("organization_usage_cycles", "quota_dograh_tokens", "quota_tokens"),
    ("organization_usage_cycles", "used_dograh_tokens", "used_tokens"),
)


def upgrade() -> None:
    for table, old, new in _RENAMES:
        op.alter_column(table, old, new_column_name=new)


def downgrade() -> None:
    for table, old, new in _RENAMES:
        op.alter_column(table, new, new_column_name=old)
