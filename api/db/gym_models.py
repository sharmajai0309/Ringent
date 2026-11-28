"""Gym business tables beyond plans, memberships and attendance (api/db/crm_models.py):
member profiles, freezes, membership history, the gym's own payments and sessions.

Every table belongs to one business workspace (composite keys, see crm_models). Money here
is what a gym member pays the gym; it never touches the billing_* tables, which are what the
organization pays Ringent.
"""

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)

from api.db.crm_models import (
    SCOPED_TABLES,
    CrmContactModel,
    CrmStaffModel,
    GymAttendanceModel,
    GymMembershipModel,
    _business,
    _now,
    _org,
    _timestamps,
    _user_fk,
    wire_business_scope,
)
from api.db.models import Base


class GymMemberProfileModel(Base):
    """What the gym knows about a member beyond a CRM contact. One per contact."""

    __tablename__ = "gym_member_profiles"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(Integer, nullable=False)
    # Printed on the card and said at the desk, e.g. "M0042"; unique inside the business.
    member_code = Column(String(20), nullable=False)
    address = Column(String(400), nullable=True)
    emergency_contact_name = Column(String(120), nullable=True)
    emergency_contact_phone = Column(String(40), nullable=True)
    joined_on = Column(Date, nullable=True)
    assigned_trainer_id = Column(Integer, nullable=True)
    notes = Column(Text, nullable=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint("business_id", "contact_id", name="uq_gym_profile_contact"),
        UniqueConstraint("business_id", "member_code", name="uq_gym_profile_code"),
        Index("ix_gym_profiles_trainer", "assigned_trainer_id"),
    )


class GymMembershipFreezeModel(Base):
    """A pause of a membership. It is not an absence: a freeze stops the membership clock
    (and, by policy, extends the expiry); an absence is a missed session."""

    __tablename__ = "gym_membership_freezes"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    membership_id = Column(Integer, nullable=False)
    starts_on = Column(Date, nullable=False)
    ends_on = Column(Date, nullable=False)  # inclusive
    days = Column(Integer, nullable=False)
    reason = Column(String(300), nullable=True)
    # requested | approved | rejected | ended | cancelled
    status = Column(String(12), nullable=False, default="requested")
    # Days added to the membership expiry by this freeze (0 when the policy does not extend).
    extended_days = Column(Integer, nullable=False, default=0, server_default="0")
    requested_by_user_id = _user_fk()
    decided_by_user_id = _user_fk()
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        CheckConstraint("starts_on <= ends_on", name="ck_gym_freeze_order"),
        CheckConstraint("days > 0", name="ck_gym_freeze_days"),
        CheckConstraint(
            "status IN ('requested','approved','rejected','ended','cancelled')",
            name="ck_gym_freeze_status",
        ),
        Index("ix_gym_freezes_membership", "membership_id", "starts_on"),
        # The exclusion constraint (no two live freezes of one membership overlap) is in
        # the migration; SQLAlchemy has no portable spelling for it.
    )


class GymMembershipEventModel(Base):
    """Append-only history of a membership: bought, renewed, extended, frozen, cancelled,
    paid. Who did it and what changed is kept for good."""

    __tablename__ = "gym_membership_events"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    membership_id = Column(Integer, nullable=False)
    kind = Column(String(24), nullable=False)
    summary = Column(String(300), nullable=False)
    details = Column(JSON, nullable=True)
    actor_user_id = _user_fk()
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (Index("ix_gym_membership_events", "membership_id", "created_at"),)


class GymPaymentModel(Base):
    """Money between a member and the gym: payments, refunds and adjustments, never edited."""

    __tablename__ = "gym_payments"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(Integer, nullable=False)
    membership_id = Column(Integer, nullable=True)
    # payment | refund | adjustment (an adjustment may be negative)
    kind = Column(String(12), nullable=False, default="payment")
    amount = Column(Numeric(12, 2), nullable=False)
    # cash | upi | card | bank | other
    method = Column(String(8), nullable=False, default="cash")
    paid_on = Column(Date, nullable=False)
    reference = Column(String(80), nullable=True)
    notes = Column(String(300), nullable=True)
    recorded_by_user_id = _user_fk()
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('payment','refund','adjustment')", name="ck_gym_payment_kind"
        ),
        CheckConstraint(
            "kind = 'adjustment' OR amount > 0", name="ck_gym_payment_amount"
        ),
        Index("ix_gym_payments_membership", "membership_id"),
        Index("ix_gym_payments_business_date", "business_id", "paid_on"),
    )


class GymSessionModel(Base):
    """A class or training slot with a trainer and (for groups) a capacity. A trainer
    cannot run two scheduled sessions at once: the database refuses it."""

    __tablename__ = "gym_sessions"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    # personal_training | group_class | trial
    kind = Column(String(20), nullable=False, default="group_class")
    title = Column(String(160), nullable=False)
    staff_id = Column(Integer, nullable=True)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)
    capacity = Column(Integer, nullable=False, default=1)
    # scheduled | completed | cancelled
    status = Column(String(12), nullable=False, default="scheduled")
    location = Column(String(160), nullable=True)
    notes = Column(Text, nullable=True)
    created_by_user_id = _user_fk()
    created_at, updated_at = _timestamps()

    __table_args__ = (
        CheckConstraint("starts_at < ends_at", name="ck_gym_session_order"),
        CheckConstraint("capacity > 0", name="ck_gym_session_capacity"),
        CheckConstraint(
            "status IN ('scheduled','completed','cancelled')",
            name="ck_gym_session_status",
        ),
        Index("ix_gym_sessions_business_start", "business_id", "starts_at"),
        # ex_gym_session_staff_overlap (EXCLUDE) is in the migration.
    )


class GymSessionBookingModel(Base):
    """A member's place in a session. ``absent`` is an absence (missed session)."""

    __tablename__ = "gym_session_bookings"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    session_id = Column(Integer, nullable=False)
    contact_id = Column(Integer, nullable=False)
    # booked | attended | absent | cancelled
    status = Column(String(10), nullable=False, default="booked")
    booked_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    marked_at = Column(DateTime(timezone=True), nullable=True)
    booked_by_user_id = _user_fk()

    __table_args__ = (
        UniqueConstraint("session_id", "contact_id", name="uq_gym_booking_member"),
        CheckConstraint(
            "status IN ('booked','attended','absent','cancelled')",
            name="ck_gym_booking_status",
        ),
        Index("ix_gym_bookings_contact", "contact_id"),
    )


NEW_MODELS = [
    GymMemberProfileModel,
    GymMembershipFreezeModel,
    GymMembershipEventModel,
    GymPaymentModel,
    GymSessionModel,
    GymSessionBookingModel,
]
_PARENTS = [GymMembershipModel, GymSessionModel]
_LINKS = [
    (GymMemberProfileModel, "contact_id", CrmContactModel, "CASCADE"),
    (
        GymMemberProfileModel,
        "assigned_trainer_id",
        CrmStaffModel,
        "SET NULL (assigned_trainer_id)",
    ),
    (GymMembershipFreezeModel, "membership_id", GymMembershipModel, "CASCADE"),
    (GymMembershipEventModel, "membership_id", GymMembershipModel, "CASCADE"),
    (GymPaymentModel, "contact_id", CrmContactModel, "CASCADE"),
    (GymPaymentModel, "membership_id", GymMembershipModel, "SET NULL (membership_id)"),
    (GymSessionModel, "staff_id", CrmStaffModel, "SET NULL (staff_id)"),
    (GymSessionBookingModel, "session_id", GymSessionModel, "CASCADE"),
    (GymSessionBookingModel, "contact_id", CrmContactModel, "CASCADE"),
    # columns added to existing gym tables
    (
        GymMembershipModel,
        "renewed_from_id",
        GymMembershipModel,
        "SET NULL (renewed_from_id)",
    ),
    (
        GymMembershipModel,
        "assigned_staff_id",
        CrmStaffModel,
        "SET NULL (assigned_staff_id)",
    ),
    (GymAttendanceModel, "session_id", GymSessionModel, "SET NULL (session_id)"),
]

wire_business_scope(NEW_MODELS, _PARENTS, _LINKS)
SCOPED_TABLES.extend(NEW_MODELS)
