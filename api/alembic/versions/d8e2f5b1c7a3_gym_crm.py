"""gym CRM: member profiles, freezes, membership history, payments, sessions

Extends gym_plans (type, facilities, session allowance, freeze allowance), gym_memberships
(original expiry, discount, renewal chain, staff, cancellation), gym_attendance (check-out,
source, session) and crm_staff (specialization). Adds member profiles, membership freezes
(no two live freezes of a membership may overlap), the membership event history, the gym's
own payments, sessions (a trainer cannot run two at once) and session bookings.

Existing memberships get a profile for their contact (member code per business), a
"created" event and original_ends_on = ends_on. Nothing is deleted.

Revision ID: d8e2f5b1c7a3
Revises: c7d4e1a9b3f6
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d8e2f5b1c7a3"
down_revision: str | None = "c7d4e1a9b3f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_TABLES = [
    "gym_member_profiles",
    "gym_membership_freezes",
    "gym_membership_events",
    "gym_payments",
    "gym_sessions",
    "gym_session_bookings",
]
PARENTS = ["gym_memberships", "gym_sessions"]
# (child, column, parent, on delete)
LINKS = [
    ("gym_member_profiles", "contact_id", "crm_contacts", "CASCADE"),
    (
        "gym_member_profiles",
        "assigned_trainer_id",
        "crm_staff",
        "SET NULL (assigned_trainer_id)",
    ),
    ("gym_membership_freezes", "membership_id", "gym_memberships", "CASCADE"),
    ("gym_membership_events", "membership_id", "gym_memberships", "CASCADE"),
    ("gym_payments", "contact_id", "crm_contacts", "CASCADE"),
    ("gym_payments", "membership_id", "gym_memberships", "SET NULL (membership_id)"),
    ("gym_sessions", "staff_id", "crm_staff", "SET NULL (staff_id)"),
    ("gym_session_bookings", "session_id", "gym_sessions", "CASCADE"),
    ("gym_session_bookings", "contact_id", "crm_contacts", "CASCADE"),
    (
        "gym_memberships",
        "renewed_from_id",
        "gym_memberships",
        "SET NULL (renewed_from_id)",
    ),
    (
        "gym_memberships",
        "assigned_staff_id",
        "crm_staff",
        "SET NULL (assigned_staff_id)",
    ),
    ("gym_attendance", "session_id", "gym_sessions", "SET NULL (session_id)"),
]

_BASE = """
	id SERIAL PRIMARY KEY,
	organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
	business_id INTEGER NOT NULL,"""


def upgrade() -> None:
    op.execute("ALTER TABLE crm_staff ADD COLUMN specialization VARCHAR(200)")
    op.execute(
        "ALTER TABLE gym_plans ADD COLUMN plan_type VARCHAR(20) NOT NULL DEFAULT 'custom'"
    )
    op.execute(
        "ALTER TABLE gym_plans ADD COLUMN facilities JSONB NOT NULL DEFAULT '[]'"
    )
    op.execute("ALTER TABLE gym_plans ADD COLUMN session_allowance INTEGER")
    op.execute("ALTER TABLE gym_plans ADD COLUMN freeze_days_allowed INTEGER")
    op.execute("ALTER TABLE gym_memberships ADD COLUMN original_ends_on DATE")
    op.execute(
        "ALTER TABLE gym_memberships ADD COLUMN discount NUMERIC(12,2) NOT NULL DEFAULT 0"
    )
    op.execute("ALTER TABLE gym_memberships ADD COLUMN renewed_from_id INTEGER")
    op.execute("ALTER TABLE gym_memberships ADD COLUMN assigned_staff_id INTEGER")
    op.execute("ALTER TABLE gym_memberships ADD COLUMN cancelled_at TIMESTAMPTZ")
    op.execute("ALTER TABLE gym_memberships ADD COLUMN cancel_reason VARCHAR(300)")
    op.execute("UPDATE gym_memberships SET original_ends_on = ends_on")
    op.execute("ALTER TABLE gym_attendance ADD COLUMN checked_out_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE gym_attendance ADD COLUMN source VARCHAR(12) NOT NULL DEFAULT 'desk'"
    )
    op.execute("ALTER TABLE gym_attendance ADD COLUMN session_id INTEGER")

    op.execute(
        f"""
CREATE TABLE gym_member_profiles ({_BASE}
	contact_id INTEGER NOT NULL,
	member_code VARCHAR(20) NOT NULL,
	address VARCHAR(400),
	emergency_contact_name VARCHAR(120),
	emergency_contact_phone VARCHAR(40),
	joined_on DATE,
	assigned_trainer_id INTEGER,
	notes TEXT,
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT uq_gym_profile_contact UNIQUE (business_id, contact_id),
	CONSTRAINT uq_gym_profile_code UNIQUE (business_id, member_code)
)"""
    )
    op.execute(
        f"""
CREATE TABLE gym_membership_freezes ({_BASE}
	membership_id INTEGER NOT NULL,
	starts_on DATE NOT NULL,
	ends_on DATE NOT NULL,
	days INTEGER NOT NULL,
	reason VARCHAR(300),
	status VARCHAR(12) NOT NULL DEFAULT 'requested',
	extended_days INTEGER NOT NULL DEFAULT 0,
	requested_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	decided_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	decided_at TIMESTAMPTZ,
	created_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT ck_gym_freeze_order CHECK (starts_on <= ends_on),
	CONSTRAINT ck_gym_freeze_days CHECK (days > 0),
	CONSTRAINT ck_gym_freeze_status CHECK (status IN ('requested','approved','rejected','ended','cancelled')),
	CONSTRAINT ex_gym_freeze_overlap EXCLUDE USING gist (
		membership_id WITH =, daterange(starts_on, ends_on, '[]') WITH &&
	) WHERE (status IN ('requested','approved'))
)"""
    )
    op.execute(
        f"""
CREATE TABLE gym_membership_events ({_BASE}
	membership_id INTEGER NOT NULL,
	kind VARCHAR(24) NOT NULL,
	summary VARCHAR(300) NOT NULL,
	details JSON,
	actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	created_at TIMESTAMPTZ NOT NULL
)"""
    )
    op.execute(
        f"""
CREATE TABLE gym_payments ({_BASE}
	contact_id INTEGER NOT NULL,
	membership_id INTEGER,
	kind VARCHAR(12) NOT NULL DEFAULT 'payment',
	amount NUMERIC(12,2) NOT NULL,
	method VARCHAR(8) NOT NULL DEFAULT 'cash',
	paid_on DATE NOT NULL,
	reference VARCHAR(80),
	notes VARCHAR(300),
	recorded_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	created_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT ck_gym_payment_kind CHECK (kind IN ('payment','refund','adjustment')),
	CONSTRAINT ck_gym_payment_amount CHECK (kind = 'adjustment' OR amount > 0)
)"""
    )
    op.execute(
        f"""
CREATE TABLE gym_sessions ({_BASE}
	kind VARCHAR(20) NOT NULL DEFAULT 'group_class',
	title VARCHAR(160) NOT NULL,
	staff_id INTEGER,
	starts_at TIMESTAMPTZ NOT NULL,
	ends_at TIMESTAMPTZ NOT NULL,
	capacity INTEGER NOT NULL DEFAULT 1,
	status VARCHAR(12) NOT NULL DEFAULT 'scheduled',
	location VARCHAR(160),
	notes TEXT,
	created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT ck_gym_session_order CHECK (starts_at < ends_at),
	CONSTRAINT ck_gym_session_capacity CHECK (capacity > 0),
	CONSTRAINT ck_gym_session_status CHECK (status IN ('scheduled','completed','cancelled')),
	CONSTRAINT ex_gym_session_staff_overlap EXCLUDE USING gist (
		staff_id WITH =, tstzrange(starts_at, ends_at) WITH &&
	) WHERE (status = 'scheduled' AND staff_id IS NOT NULL)
)"""
    )
    op.execute(
        f"""
CREATE TABLE gym_session_bookings ({_BASE}
	session_id INTEGER NOT NULL,
	contact_id INTEGER NOT NULL,
	status VARCHAR(10) NOT NULL DEFAULT 'booked',
	booked_at TIMESTAMPTZ NOT NULL,
	marked_at TIMESTAMPTZ,
	booked_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	CONSTRAINT uq_gym_booking_member UNIQUE (session_id, contact_id),
	CONSTRAINT ck_gym_booking_status CHECK (status IN ('booked','attended','absent','cancelled'))
)"""
    )

    for table in NEW_TABLES:
        op.execute(
            f"CREATE INDEX ix_{table}_organization_id ON {table} (organization_id)"
        )
        op.execute(f"CREATE INDEX ix_{table}_business_id ON {table} (business_id)")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT fk_{table}_business FOREIGN KEY (organization_id, business_id) "
            "REFERENCES business_workspaces (organization_id, id) ON DELETE RESTRICT"
        )
    op.execute(
        "CREATE INDEX ix_gym_profiles_trainer ON gym_member_profiles (assigned_trainer_id)"
    )
    op.execute(
        "CREATE INDEX ix_gym_freezes_membership ON gym_membership_freezes (membership_id, starts_on)"
    )
    op.execute(
        "CREATE INDEX ix_gym_membership_events ON gym_membership_events (membership_id, created_at)"
    )
    op.execute(
        "CREATE INDEX ix_gym_payments_membership ON gym_payments (membership_id)"
    )
    op.execute(
        "CREATE INDEX ix_gym_payments_business_date ON gym_payments (business_id, paid_on)"
    )
    op.execute(
        "CREATE INDEX ix_gym_sessions_business_start ON gym_sessions (business_id, starts_at)"
    )
    op.execute(
        "CREATE INDEX ix_gym_bookings_contact ON gym_session_bookings (contact_id)"
    )

    for parent in PARENTS:
        op.execute(
            f"ALTER TABLE {parent} ADD CONSTRAINT uq_{parent}_business_id UNIQUE (organization_id, business_id, id)"
        )
    for child, column, parent, ondelete in LINKS:
        op.execute(
            f"ALTER TABLE {child} ADD CONSTRAINT fk_{child}_{column}_business "
            f"FOREIGN KEY (organization_id, business_id, {column}) "
            f"REFERENCES {parent} (organization_id, business_id, id) ON DELETE {ondelete}"
        )

    # Existing members: a profile with a code per business, a "created" event each.
    op.execute(
        """
INSERT INTO gym_member_profiles (organization_id, business_id, contact_id, member_code, joined_on, created_at, updated_at)
SELECT m.organization_id, m.business_id, m.contact_id,
	'M' || lpad(row_number() OVER (PARTITION BY m.business_id ORDER BY min(m.starts_on), m.contact_id)::text, 4, '0'),
	min(m.starts_on), now(), now()
FROM gym_memberships m GROUP BY m.organization_id, m.business_id, m.contact_id"""
    )
    op.execute(
        """
INSERT INTO gym_membership_events (organization_id, business_id, membership_id, kind, summary, created_at)
SELECT organization_id, business_id, id, 'created', 'Membership recorded before history was kept', created_at
FROM gym_memberships"""
    )


def downgrade() -> None:
    for child, column, _parent, _ondelete in reversed(LINKS):
        op.execute(f"ALTER TABLE {child} DROP CONSTRAINT fk_{child}_{column}_business")
    for parent in PARENTS:
        op.execute(f"ALTER TABLE {parent} DROP CONSTRAINT uq_{parent}_business_id")
    for table in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE {table}")
    for column in ("session_id", "source", "checked_out_at"):
        op.execute(f"ALTER TABLE gym_attendance DROP COLUMN {column}")
    for column in (
        "cancel_reason",
        "cancelled_at",
        "assigned_staff_id",
        "renewed_from_id",
        "discount",
        "original_ends_on",
    ):
        op.execute(f"ALTER TABLE gym_memberships DROP COLUMN {column}")
    for column in (
        "freeze_days_allowed",
        "session_allowance",
        "facilities",
        "plan_type",
    ):
        op.execute(f"ALTER TABLE gym_plans DROP COLUMN {column}")
    op.execute("ALTER TABLE crm_staff DROP COLUMN specialization")
