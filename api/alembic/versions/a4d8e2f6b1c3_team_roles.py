"""team roles: owner, admin, member

Revision ID: a4d8e2f6b1c3
Revises: f3c9a1d7e5b2
Create Date: 2026-10-07 18:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4d8e2f6b1c3"
down_revision: Union[str, None] = "f3c9a1d7e5b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "organization_users",
        sa.Column("role", sa.String(), nullable=False, server_default="member"),
    )
    op.add_column(
        "organization_invites",
        sa.Column("role", sa.String(), nullable=False, server_default="member"),
    )
    # The user who signed up and got the organization owns it.
    op.execute(
        """
        UPDATE organization_users AS ou SET role = 'owner'
        FROM organizations AS o, users AS u
        WHERE ou.organization_id = o.id AND ou.user_id = u.id
          AND o.provider_id = 'org_' || u.provider_id
        """
    )
    # Any organization still without an owner: its earliest member owns it.
    op.execute(
        """
        UPDATE organization_users AS ou SET role = 'owner'
        FROM (
            SELECT organization_id, MIN(user_id) AS user_id
            FROM organization_users
            GROUP BY organization_id
            HAVING COUNT(*) FILTER (WHERE role = 'owner') = 0
        ) AS first
        WHERE ou.organization_id = first.organization_id
          AND ou.user_id = first.user_id
        """
    )


def downgrade() -> None:
    op.drop_column("organization_invites", "role")
    op.drop_column("organization_users", "role")
