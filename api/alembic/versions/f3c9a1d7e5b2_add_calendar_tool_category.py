"""add calendar in ToolCategory

Revision ID: f3c9a1d7e5b2
Revises: e8b4f6c2d0a1
Create Date: 2026-10-07 15:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
from alembic_postgresql_enum import TableReference

# revision identifiers, used by Alembic.
revision: str = "f3c9a1d7e5b2"
down_revision: Union[str, None] = "e8b4f6c2d0a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_VALUES = [
    "http_api",
    "end_call",
    "transfer_call",
    "transfer_agent",
    "calculator",
    "native",
    "integration",
    "mcp",
]


def _sync(values: list[str]) -> None:
    op.sync_enum_values(
        enum_schema="public",
        enum_name="tool_category",
        new_values=values,
        affected_columns=[
            TableReference(
                table_schema="public", table_name="tools", column_name="category"
            )
        ],
        enum_values_to_rename=[],
    )


def upgrade() -> None:
    _sync([*_VALUES, "calendar"])


def downgrade() -> None:
    op.execute("DELETE FROM tools WHERE category = 'calendar'")
    _sync(_VALUES)
