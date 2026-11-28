"""granular team roles: developer, supervisor, viewer

Revision ID: b5e9f3a7c2d4
Revises: a4d8e2f6b1c3
Create Date: 2026-10-08 10:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b5e9f3a7c2d4"
down_revision: Union[str, None] = "a4d8e2f6b1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # "member" could build and run everything except the team itself, which
    # is what a developer can do now.
    op.execute("UPDATE organization_users SET role = 'developer' WHERE role = 'member'")
    op.execute(
        "UPDATE organization_invites SET role = 'developer' WHERE role = 'member'"
    )
    op.alter_column("organization_users", "role", server_default="viewer")
    op.alter_column("organization_invites", "role", server_default="viewer")


def downgrade() -> None:
    op.execute(
        "UPDATE organization_users SET role = 'member' "
        "WHERE role IN ('developer', 'supervisor', 'viewer')"
    )
    op.execute(
        "UPDATE organization_invites SET role = 'member' "
        "WHERE role IN ('developer', 'supervisor', 'viewer')"
    )
    op.alter_column("organization_users", "role", server_default="member")
    op.alter_column("organization_invites", "role", server_default="member")
