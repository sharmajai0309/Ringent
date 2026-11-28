"""Business workspaces: several independent businesses inside one organization
(architecture/13-business-workspaces.md).

``business_workspaces`` carries ``UNIQUE (organization_id, id)`` so every business-owned
table can hold the pair and let the database refuse a row that names another
organization's business. A workspace is archived, never deleted.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from api.db.models import Base


def _now():
    return datetime.now(UTC)


class BusinessWorkspaceModel(Base):
    __tablename__ = "business_workspaces"

    id = Column(Integer, primary_key=True)
    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(120), nullable=False)
    slug = Column(String(60), nullable=False)
    # gym | real_estate | NULL for a business that uses only the shared CRM
    template_key = Column(String(40), nullable=True)
    # active | archived
    status = Column(
        String(12), nullable=False, default="active", server_default="active"
    )
    settings = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_business_org_id"),
        UniqueConstraint("organization_id", "slug", name="uq_business_org_slug"),
    )


class BusinessWorkspaceMemberModel(Base):
    """A team member allowed to open a business. Owners and admins need no row."""

    __tablename__ = "business_workspace_members"

    business_id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "business_id"],
            ["business_workspaces.organization_id", "business_workspaces.id"],
            ondelete="CASCADE",
            name="fk_business_member_business",
        ),
        Index("ix_business_member_user", "user_id"),
    )


class WorkspaceReconciliationModel(Base):
    """What the business-workspace migration could not assign with certainty, so the
    owner can review it. Written by the migration; nothing is deleted or hidden."""

    __tablename__ = "workspace_reconciliation"

    id = Column(Integer, primary_key=True)
    organization_id = Column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    table_name = Column(String(60), nullable=False)
    rows_assigned = Column(Integer, nullable=False)
    assigned_business_id = Column(Integer, nullable=True)
    reason = Column(String(300), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (Index("ix_workspace_reconciliation_org", "organization_id"),)


def attach_optional_business(model) -> None:
    """Give an organization-level resource (agent, phone number, knowledge document or
    collection) an optional business. NULL means "not yet assigned to a business"; it is
    never guessed. The pair (organization_id, business_id) must be a real workspace."""
    table = model.__table__
    model.business_id = Column(Integer, nullable=True, index=True)
    table.append_constraint(
        ForeignKeyConstraint(
            ["organization_id", "business_id"],
            ["business_workspaces.organization_id", "business_workspaces.id"],
            ondelete="RESTRICT",
            name=f"fk_{table.name}_business",
        )
    )
