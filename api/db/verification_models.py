"""Caller identity checks for the phone agent: a one-time code sent to the member's registered number.

One row per (call, contact) challenge. Only a hash of the code is kept. A row is verified when the right code
is given in time; that proof is bound to the call (workflow run) and the contact, and expires on its own."""

from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String

from api.db.models import Base


def _now() -> datetime:
    return datetime.now(UTC)


class MemberVerificationModel(Base):
    __tablename__ = "crm_member_verifications"
    __table_args__ = (
        Index("ix_member_verification_call", "workflow_run_id", "contact_id"),
    )

    id = Column(Integer, primary_key=True)
    organization_id = Column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    business_id = Column(Integer, nullable=False)
    contact_id = Column(Integer, nullable=False)
    workflow_run_id = Column(
        Integer, ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False
    )
    code_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    sends = Column(Integer, nullable=False, default=1)
    last_sent_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    verified_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
