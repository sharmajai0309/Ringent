"""member verification codes for the phone agent (hash only, bound to a call and a contact)

Revision ID: f1a7c3e9d2b4
Revises: e9a3c6d2b8f4
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1a7c3e9d2b4"
down_revision: str | None = "e9a3c6d2b8f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "crm_member_verifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=False),
        sa.Column(
            "workflow_run_id",
            sa.Integer(),
            sa.ForeignKey("workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sends", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "business_id"],
            ["business_workspaces.organization_id", "business_workspaces.id"],
            ondelete="CASCADE",
            name="fk_member_verification_business",
        ),
    )
    op.create_index(
        "ix_member_verification_call",
        "crm_member_verifications",
        ["workflow_run_id", "contact_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_member_verification_call", table_name="crm_member_verifications")
    op.drop_table("crm_member_verifications")
