"""Real-estate business tables (the Real Estate template): buyer/seller profiles,
properties with document records, listings, enquiries, site visits and offers.

Everything belongs to one business workspace (composite keys, see crm_models). People are
the shared CRM contacts; a profile only says which roles a contact plays here. Site visits
are scheduled as CRM appointments (so a broker cannot be double booked) and keep their
property and feedback here. Brokers are the business's CRM staff.
"""

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from api.db.crm_models import (
    SCOPED_TABLES,
    CrmAppointmentModel,
    CrmContactModel,
    CrmStaffModel,
    _business,
    _now,
    _org,
    _timestamps,
    _user_fk,
    wire_business_scope,
)
from api.db.models import Base


class EstatePartyModel(Base):
    """Buyer/seller details for a contact. One per contact; ``roles`` can hold both."""

    __tablename__ = "estate_parties"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(Integer, nullable=False)
    # Any of: buyer, seller
    roles = Column(JSONB, nullable=False, default=list, server_default="[]")
    # buy | rent (a buyer's intent)
    looking_to = Column(String(8), nullable=True)
    budget_min = Column(Numeric(14, 2), nullable=True)
    budget_max = Column(Numeric(14, 2), nullable=True)
    preferred_locations = Column(String(300), nullable=True)
    property_types = Column(JSONB, nullable=False, default=list, server_default="[]")
    notes = Column(Text, nullable=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint("business_id", "contact_id", name="uq_estate_party_contact"),
        CheckConstraint(
            "budget_min IS NULL OR budget_max IS NULL OR budget_min <= budget_max",
            name="ck_estate_party_budget",
        ),
    )


class EstatePropertyModel(Base):
    __tablename__ = "estate_properties"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    title = Column(String(200), nullable=False)
    # apartment | villa | house | plot | commercial | other
    property_type = Column(String(16), nullable=False, default="apartment")
    # sale | rent
    purpose = Column(String(6), nullable=False, default="sale")
    locality = Column(String(160), nullable=True)
    city = Column(String(100), nullable=True)
    address = Column(String(400), nullable=True)
    price = Column(Numeric(14, 2), nullable=True)
    area_sqft = Column(Numeric(10, 2), nullable=True)
    bedrooms = Column(Integer, nullable=True)
    bathrooms = Column(Integer, nullable=True)
    # draft | available | under_offer | sold | rented | withdrawn
    status = Column(String(12), nullable=False, default="draft")
    seller_contact_id = Column(Integer, nullable=True)
    assigned_broker_id = Column(Integer, nullable=True)
    description = Column(Text, nullable=True)
    # Type-specific facts: floor, facing, plot size, parking... (a villa has no floor).
    attributes = Column(JSONB, nullable=False, default=dict, server_default="{}")
    # Records of documents (title deed, sale agreement...), not the files themselves.
    documents = Column(JSONB, nullable=False, default=list, server_default="[]")
    created_by_user_id = _user_fk()
    created_at, updated_at = _timestamps()

    __table_args__ = (
        CheckConstraint(
            "property_type IN ('apartment','villa','house','plot','commercial','other')",
            name="ck_estate_property_type",
        ),
        CheckConstraint(
            "purpose IN ('sale','rent')", name="ck_estate_property_purpose"
        ),
        CheckConstraint(
            "status IN ('draft','available','under_offer','sold','rented','withdrawn')",
            name="ck_estate_property_status",
        ),
        CheckConstraint("price IS NULL OR price >= 0", name="ck_estate_property_price"),
        Index("ix_estate_properties_business_status", "business_id", "status"),
        Index("ix_estate_properties_broker", "assigned_broker_id"),
        Index("ix_estate_properties_seller", "seller_contact_id"),
    )


class EstateListingModel(Base):
    """Where and at what price a property is advertised."""

    __tablename__ = "estate_listings"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    property_id = Column(Integer, nullable=False)
    # own | 99acres | magicbricks | housing | other
    channel = Column(String(12), nullable=False, default="own")
    reference = Column(String(80), nullable=True)
    price = Column(Numeric(14, 2), nullable=True)
    listed_on = Column(DateTime(timezone=True), default=_now, nullable=False)
    # active | paused | closed
    status = Column(String(8), nullable=False, default="active")
    created_at, updated_at = _timestamps()

    __table_args__ = (
        CheckConstraint(
            "status IN ('active','paused','closed')", name="ck_estate_listing_status"
        ),
        Index("ix_estate_listings_property", "property_id"),
    )


class EstateEnquiryModel(Base):
    """A buyer's interest, usually in one property."""

    __tablename__ = "estate_enquiries"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(Integer, nullable=False)
    property_id = Column(Integer, nullable=True)
    assigned_broker_id = Column(Integer, nullable=True)
    # new | contacted | visit_scheduled | negotiating | won | lost
    status = Column(String(16), nullable=False, default="new")
    channel = Column(String(40), nullable=True)
    budget = Column(Numeric(14, 2), nullable=True)
    notes = Column(Text, nullable=True)
    created_via = Column(String(20), nullable=False, default="user")
    created_by_user_id = _user_fk()
    created_at, updated_at = _timestamps()

    __table_args__ = (
        CheckConstraint(
            "status IN ('new','contacted','visit_scheduled','negotiating','won','lost')",
            name="ck_estate_enquiry_status",
        ),
        Index("ix_estate_enquiries_business_status", "business_id", "status"),
        Index("ix_estate_enquiries_contact", "contact_id"),
        Index("ix_estate_enquiries_property", "property_id"),
    )


class EstateSiteVisitModel(Base):
    """The property and outcome of a scheduled visit. The time and broker live on the
    appointment, which already refuses a broker who is double booked or on leave."""

    __tablename__ = "estate_site_visits"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    appointment_id = Column(Integer, nullable=False)
    property_id = Column(Integer, nullable=False)
    enquiry_id = Column(Integer, nullable=True)
    feedback = Column(Text, nullable=True)
    # interested | not_interested | thinking | offer_made
    outcome = Column(String(16), nullable=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint("appointment_id", name="uq_estate_visit_appointment"),
        CheckConstraint(
            "outcome IS NULL OR outcome IN ('interested','not_interested','thinking','offer_made')",
            name="ck_estate_visit_outcome",
        ),
        Index("ix_estate_visits_property", "property_id"),
    )


class EstateOfferModel(Base):
    __tablename__ = "estate_offers"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    property_id = Column(Integer, nullable=False)
    contact_id = Column(Integer, nullable=False)
    enquiry_id = Column(Integer, nullable=True)
    amount = Column(Numeric(14, 2), nullable=False)
    # submitted | countered | accepted | rejected | withdrawn
    status = Column(String(10), nullable=False, default="submitted")
    notes = Column(Text, nullable=True)
    created_by_user_id = _user_fk()
    created_at, updated_at = _timestamps()

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_estate_offer_amount"),
        CheckConstraint(
            "status IN ('submitted','countered','accepted','rejected','withdrawn')",
            name="ck_estate_offer_status",
        ),
        Index("ix_estate_offers_property", "property_id", "status"),
    )


NEW_MODELS = [
    EstatePartyModel,
    EstatePropertyModel,
    EstateListingModel,
    EstateEnquiryModel,
    EstateSiteVisitModel,
    EstateOfferModel,
]
_PARENTS = [EstatePropertyModel, EstateEnquiryModel]
_LINKS = [
    (EstatePartyModel, "contact_id", CrmContactModel, "CASCADE"),
    (
        EstatePropertyModel,
        "seller_contact_id",
        CrmContactModel,
        "SET NULL (seller_contact_id)",
    ),
    (
        EstatePropertyModel,
        "assigned_broker_id",
        CrmStaffModel,
        "SET NULL (assigned_broker_id)",
    ),
    (EstateListingModel, "property_id", EstatePropertyModel, "CASCADE"),
    (EstateEnquiryModel, "contact_id", CrmContactModel, "CASCADE"),
    (EstateEnquiryModel, "property_id", EstatePropertyModel, "SET NULL (property_id)"),
    (
        EstateEnquiryModel,
        "assigned_broker_id",
        CrmStaffModel,
        "SET NULL (assigned_broker_id)",
    ),
    (EstateSiteVisitModel, "appointment_id", CrmAppointmentModel, "CASCADE"),
    (EstateSiteVisitModel, "property_id", EstatePropertyModel, "CASCADE"),
    (EstateSiteVisitModel, "enquiry_id", EstateEnquiryModel, "SET NULL (enquiry_id)"),
    (EstateOfferModel, "property_id", EstatePropertyModel, "CASCADE"),
    (EstateOfferModel, "contact_id", CrmContactModel, "CASCADE"),
    (EstateOfferModel, "enquiry_id", EstateEnquiryModel, "SET NULL (enquiry_id)"),
]

# crm_appointments is a parent here: give it the composite key the visit points at.
CrmAppointmentModel.__table__.append_constraint(
    UniqueConstraint(
        "organization_id", "business_id", "id", name="uq_crm_appointments_business_id"
    )
)
wire_business_scope(NEW_MODELS, _PARENTS, _LINKS)
SCOPED_TABLES.extend(NEW_MODELS)
