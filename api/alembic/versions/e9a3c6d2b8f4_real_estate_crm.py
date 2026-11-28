"""real estate CRM: buyer/seller profiles, properties, listings, enquiries, site visits, offers

Every table belongs to one business workspace and points only at parents of the same
business (composite keys). A site visit rides on a CRM appointment, which keeps the
database-level "a broker cannot be double booked" rule.

Revision ID: e9a3c6d2b8f4
Revises: d8e2f5b1c7a3
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e9a3c6d2b8f4"
down_revision: str | None = "d8e2f5b1c7a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_TABLES = [
    "estate_parties",
    "estate_properties",
    "estate_listings",
    "estate_enquiries",
    "estate_site_visits",
    "estate_offers",
]
PARENTS = ["crm_appointments", "estate_properties", "estate_enquiries"]
LINKS = [
    ("estate_parties", "contact_id", "crm_contacts", "CASCADE"),
    (
        "estate_properties",
        "seller_contact_id",
        "crm_contacts",
        "SET NULL (seller_contact_id)",
    ),
    (
        "estate_properties",
        "assigned_broker_id",
        "crm_staff",
        "SET NULL (assigned_broker_id)",
    ),
    ("estate_listings", "property_id", "estate_properties", "CASCADE"),
    ("estate_enquiries", "contact_id", "crm_contacts", "CASCADE"),
    ("estate_enquiries", "property_id", "estate_properties", "SET NULL (property_id)"),
    (
        "estate_enquiries",
        "assigned_broker_id",
        "crm_staff",
        "SET NULL (assigned_broker_id)",
    ),
    ("estate_site_visits", "appointment_id", "crm_appointments", "CASCADE"),
    ("estate_site_visits", "property_id", "estate_properties", "CASCADE"),
    ("estate_site_visits", "enquiry_id", "estate_enquiries", "SET NULL (enquiry_id)"),
    ("estate_offers", "property_id", "estate_properties", "CASCADE"),
    ("estate_offers", "contact_id", "crm_contacts", "CASCADE"),
    ("estate_offers", "enquiry_id", "estate_enquiries", "SET NULL (enquiry_id)"),
]

_BASE = """
	id SERIAL PRIMARY KEY,
	organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
	business_id INTEGER NOT NULL,"""


def upgrade() -> None:
    op.execute(
        f"""
CREATE TABLE estate_parties ({_BASE}
	contact_id INTEGER NOT NULL,
	roles JSONB NOT NULL DEFAULT '[]',
	looking_to VARCHAR(8),
	budget_min NUMERIC(14,2),
	budget_max NUMERIC(14,2),
	preferred_locations VARCHAR(300),
	property_types JSONB NOT NULL DEFAULT '[]',
	notes TEXT,
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT uq_estate_party_contact UNIQUE (business_id, contact_id),
	CONSTRAINT ck_estate_party_budget CHECK (budget_min IS NULL OR budget_max IS NULL OR budget_min <= budget_max)
)"""
    )
    op.execute(
        f"""
CREATE TABLE estate_properties ({_BASE}
	title VARCHAR(200) NOT NULL,
	property_type VARCHAR(16) NOT NULL DEFAULT 'apartment',
	purpose VARCHAR(6) NOT NULL DEFAULT 'sale',
	locality VARCHAR(160),
	city VARCHAR(100),
	address VARCHAR(400),
	price NUMERIC(14,2),
	area_sqft NUMERIC(10,2),
	bedrooms INTEGER,
	bathrooms INTEGER,
	status VARCHAR(12) NOT NULL DEFAULT 'draft',
	seller_contact_id INTEGER,
	assigned_broker_id INTEGER,
	description TEXT,
	attributes JSONB NOT NULL DEFAULT '{{}}',
	documents JSONB NOT NULL DEFAULT '[]',
	created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT ck_estate_property_type CHECK (property_type IN ('apartment','villa','house','plot','commercial','other')),
	CONSTRAINT ck_estate_property_purpose CHECK (purpose IN ('sale','rent')),
	CONSTRAINT ck_estate_property_status CHECK (status IN ('draft','available','under_offer','sold','rented','withdrawn')),
	CONSTRAINT ck_estate_property_price CHECK (price IS NULL OR price >= 0)
)"""
    )
    op.execute(
        f"""
CREATE TABLE estate_listings ({_BASE}
	property_id INTEGER NOT NULL,
	channel VARCHAR(12) NOT NULL DEFAULT 'own',
	reference VARCHAR(80),
	price NUMERIC(14,2),
	listed_on TIMESTAMPTZ NOT NULL,
	status VARCHAR(8) NOT NULL DEFAULT 'active',
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT ck_estate_listing_status CHECK (status IN ('active','paused','closed'))
)"""
    )
    op.execute(
        f"""
CREATE TABLE estate_enquiries ({_BASE}
	contact_id INTEGER NOT NULL,
	property_id INTEGER,
	assigned_broker_id INTEGER,
	status VARCHAR(16) NOT NULL DEFAULT 'new',
	channel VARCHAR(40),
	budget NUMERIC(14,2),
	notes TEXT,
	created_via VARCHAR(20) NOT NULL DEFAULT 'user',
	created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT ck_estate_enquiry_status CHECK (status IN ('new','contacted','visit_scheduled','negotiating','won','lost'))
)"""
    )
    op.execute(
        f"""
CREATE TABLE estate_site_visits ({_BASE}
	appointment_id INTEGER NOT NULL,
	property_id INTEGER NOT NULL,
	enquiry_id INTEGER,
	feedback TEXT,
	outcome VARCHAR(16),
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT uq_estate_visit_appointment UNIQUE (appointment_id),
	CONSTRAINT ck_estate_visit_outcome CHECK (outcome IS NULL OR outcome IN ('interested','not_interested','thinking','offer_made'))
)"""
    )
    op.execute(
        f"""
CREATE TABLE estate_offers ({_BASE}
	property_id INTEGER NOT NULL,
	contact_id INTEGER NOT NULL,
	enquiry_id INTEGER,
	amount NUMERIC(14,2) NOT NULL,
	status VARCHAR(10) NOT NULL DEFAULT 'submitted',
	notes TEXT,
	created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT ck_estate_offer_amount CHECK (amount > 0),
	CONSTRAINT ck_estate_offer_status CHECK (status IN ('submitted','countered','accepted','rejected','withdrawn'))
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
        "CREATE INDEX ix_estate_properties_business_status ON estate_properties (business_id, status)"
    )
    op.execute(
        "CREATE INDEX ix_estate_properties_broker ON estate_properties (assigned_broker_id)"
    )
    op.execute(
        "CREATE INDEX ix_estate_properties_seller ON estate_properties (seller_contact_id)"
    )
    op.execute(
        "CREATE INDEX ix_estate_listings_property ON estate_listings (property_id)"
    )
    op.execute(
        "CREATE INDEX ix_estate_enquiries_business_status ON estate_enquiries (business_id, status)"
    )
    op.execute(
        "CREATE INDEX ix_estate_enquiries_contact ON estate_enquiries (contact_id)"
    )
    op.execute(
        "CREATE INDEX ix_estate_enquiries_property ON estate_enquiries (property_id)"
    )
    op.execute(
        "CREATE INDEX ix_estate_visits_property ON estate_site_visits (property_id)"
    )
    op.execute(
        "CREATE INDEX ix_estate_offers_property ON estate_offers (property_id, status)"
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


def downgrade() -> None:
    for table in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE {table}")
    op.execute(
        "ALTER TABLE crm_appointments DROP CONSTRAINT uq_crm_appointments_business_id"
    )
