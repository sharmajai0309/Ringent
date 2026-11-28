"""Business workspace data: the customer's own CRM, staff, template modules, knowledge
collections and external CRM sync (architecture/08).

Every table is organization-scoped. Gym tables hold what a gym member pays the gym; they
never touch billing_* tables, which are what the organization pays Ringent.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from api.db.encrypted_json import EncryptedJSON
from api.db.models import Base


def _now():
    return datetime.now(UTC)


def _org():
    return Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def _business():
    # The business workspace the row belongs to. The composite foreign key to
    # business_workspaces(organization_id, id) is added at the end of this file.
    return Column(Integer, nullable=False, index=True)


def _user_fk():
    return Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


def _run_fk():
    # purge_workflow deletes runs; CRM history must outlive them.
    return Column(
        Integer, ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True
    )


def _timestamps():
    return (
        Column(DateTime(timezone=True), default=_now, nullable=False),
        Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False),
    )


class CrmPipelineStageModel(Base):
    __tablename__ = "crm_pipeline_stages"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    key = Column(String(50), nullable=False)
    name = Column(String(80), nullable=False)
    position = Column(Integer, nullable=False, default=0)
    # open | won | lost: a won stage makes the contact a customer.
    outcome = Column(String(10), nullable=False, default="open")
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("business_id", "key", name="uq_crm_stage_org_key"),
    )


class CrmLeadSourceModel(Base):
    __tablename__ = "crm_lead_sources"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    name = Column(String(80), nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("business_id", "name", name="uq_crm_source_org_name"),
    )


class CrmContactModel(Base):
    """A person the business deals with. A lead is a contact whose lifecycle is
    ``lead``; there is no second table for leads."""

    __tablename__ = "crm_contacts"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    name = Column(String(200), nullable=True)
    phone = Column(String(40), nullable=True)
    # E.164 from api.services.compliance.phone; the duplicate check runs on it.
    phone_normalized = Column(String(20), nullable=True)
    email = Column(String(320), nullable=True)
    # lead | customer | inactive
    lifecycle = Column(String(20), nullable=False, default="lead")
    stage_id = Column(
        Integer,
        ForeignKey("crm_pipeline_stages.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_id = Column(
        Integer, ForeignKey("crm_lead_sources.id", ondelete="SET NULL"), nullable=True
    )
    interest = Column(String(300), nullable=True)
    assigned_user_id = _user_fk()
    custom_fields = Column(JSONB, nullable=False, default=dict, server_default="{}")
    # user | agent | import | sync
    created_via = Column(String(20), nullable=False, default="user")
    created_by_user_id = _user_fk()
    workflow_run_id = _run_fk()
    created_at, updated_at = _timestamps()
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "uq_crm_contacts_org_phone",
            "business_id",
            "phone_normalized",
            unique=True,
            postgresql_where=text(
                "deleted_at IS NULL AND phone_normalized IS NOT NULL"
            ),
        ),
        Index("ix_crm_contacts_org_lifecycle", "organization_id", "lifecycle"),
        Index("ix_crm_contacts_org_assigned", "organization_id", "assigned_user_id"),
        Index("ix_crm_contacts_org_created", "organization_id", "created_at"),
        CheckConstraint(
            "lifecycle IN ('lead', 'customer', 'inactive')",
            name="ck_crm_contact_lifecycle",
        ),
    )


class CrmActivityModel(Base):
    """Append-only history of a contact: calls, notes, status changes, bookings."""

    __tablename__ = "crm_activities"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(
        Integer, ForeignKey("crm_contacts.id", ondelete="CASCADE"), nullable=True
    )
    # call | note | status_change | assignment | appointment | task | membership | sync
    kind = Column(String(30), nullable=False)
    summary = Column(String(500), nullable=False)
    body = Column(Text, nullable=True)
    details = Column(JSON, nullable=True)
    workflow_run_id = _run_fk()
    actor_user_id = _user_fk()
    # user | agent | system | sync
    actor_kind = Column(String(20), nullable=False, default="user")
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        Index(
            "ix_crm_activities_contact", "organization_id", "contact_id", "created_at"
        ),
        Index("ix_crm_activities_org_created", "organization_id", "created_at"),
    )


class CrmStaffModel(Base):
    """One of the business's own people (a trainer, a broker). Needs no login; may be
    linked to a team member who has one."""

    __tablename__ = "crm_staff"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    name = Column(String(120), nullable=False)
    job_title = Column(String(120), nullable=True)
    responsibilities = Column(String(500), nullable=True)
    # A trainer's focus, e.g. "Strength, weight loss".
    specialization = Column(String(200), nullable=True)
    phone = Column(String(40), nullable=True)
    email = Column(String(320), nullable=True)
    user_id = _user_fk()
    active = Column(Boolean, nullable=False, default=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        Index(
            "uq_crm_staff_org_user",
            "business_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
    )


class CrmStaffShiftModel(Base):
    """A weekly working window. It says when someone works, not that they are free."""

    __tablename__ = "crm_staff_shifts"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    staff_id = Column(
        Integer,
        ForeignKey("crm_staff.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    weekday = Column(Integer, nullable=False)  # 0 = Monday
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)

    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_crm_shift_weekday"),
        # ponytail: no overnight shifts; split one at midnight if a business needs it.
        CheckConstraint("start_time < end_time", name="ck_crm_shift_order"),
    )


class CrmStaffTimeOffModel(Base):
    """Leave or any other date-specific absence."""

    __tablename__ = "crm_staff_time_off"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    staff_id = Column(
        Integer,
        ForeignKey("crm_staff.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)
    reason = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        CheckConstraint("starts_at < ends_at", name="ck_crm_time_off_order"),
    )


class CrmTaskModel(Base):
    __tablename__ = "crm_tasks"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(
        Integer, ForeignKey("crm_contacts.id", ondelete="CASCADE"), nullable=True
    )
    title = Column(String(300), nullable=False)
    notes = Column(Text, nullable=True)
    due_at = Column(DateTime(timezone=True), nullable=True)
    # open | done | cancelled
    status = Column(String(20), nullable=False, default="open")
    assigned_user_id = _user_fk()
    created_via = Column(String(20), nullable=False, default="user")
    created_by_user_id = _user_fk()
    workflow_run_id = _run_fk()
    idempotency_key = Column(String(64), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_crm_task_key"),
        Index("ix_crm_tasks_org_status_due", "organization_id", "status", "due_at"),
        Index("ix_crm_tasks_org_assigned", "organization_id", "assigned_user_id"),
    )


class CrmAppointmentModel(Base):
    """A booked time with a contact, optionally served by a staff member. Two booked
    appointments for one staff member cannot overlap: the database refuses it."""

    __tablename__ = "crm_appointments"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(
        Integer, ForeignKey("crm_contacts.id", ondelete="CASCADE"), nullable=False
    )
    # trial | session | visit | interview | meeting | appointment
    kind = Column(String(30), nullable=False, default="appointment")
    title = Column(String(200), nullable=True)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)
    # booked | completed | cancelled | no_show
    status = Column(String(20), nullable=False, default="booked")
    staff_id = Column(
        Integer, ForeignKey("crm_staff.id", ondelete="SET NULL"), nullable=True
    )
    assigned_user_id = _user_fk()
    location = Column(String(200), nullable=True)
    notes = Column(Text, nullable=True)
    created_via = Column(String(20), nullable=False, default="user")
    created_by_user_id = _user_fk()
    workflow_run_id = _run_fk()
    idempotency_key = Column(String(64), nullable=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_crm_appointment_key"
        ),
        CheckConstraint("starts_at < ends_at", name="ck_crm_appointment_order"),
        Index("ix_crm_appointments_org_start", "organization_id", "starts_at"),
        Index("ix_crm_appointments_contact", "contact_id"),
        Index("ix_crm_appointments_staff_start", "staff_id", "starts_at"),
        # The exclusion constraint (no overlap per staff member) is in the migration;
        # SQLAlchemy has no portable spelling for it.
    )


class CrmCustomFieldDefinitionModel(Base):
    __tablename__ = "crm_custom_field_definitions"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    object_type = Column(String(20), nullable=False, default="contact")
    key = Column(String(40), nullable=False)
    label = Column(String(80), nullable=False)
    # text | number | date | select | boolean
    field_type = Column(String(20), nullable=False)
    options = Column(JSON, nullable=True)
    required = Column(Boolean, nullable=False, default=False)
    position = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "business_id", "object_type", "key", name="uq_crm_custom_field_key"
        ),
    )


class TemplateInstallationModel(Base):
    """A business template an organization installed, at which version, with which
    modules. Upgrades add; they never remove or overwrite."""

    __tablename__ = "organization_template_installations"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    template_key = Column(String(40), nullable=False)
    version = Column(Integer, nullable=False)
    modules = Column(JSON, nullable=False, default=list)
    installed_by_user_id = _user_fk()
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint("business_id", "template_key", name="uq_template_install"),
    )


class GymPlanModel(Base):
    __tablename__ = "gym_plans"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    name = Column(String(120), nullable=False)
    duration_days = Column(Integer, nullable=False)
    price = Column(Numeric(12, 2), nullable=True)
    currency = Column(String(3), nullable=False, default="INR")
    description = Column(Text, nullable=True)
    # monthly | quarterly | half_yearly | annual | custom
    plan_type = Column(
        String(20), nullable=False, default="custom", server_default="custom"
    )
    # What the plan includes, as a list of short names ("Cardio", "Steam room").
    facilities = Column(JSONB, nullable=False, default=list, server_default="[]")
    # Personal-training or class sessions included; NULL = not limited by sessions.
    session_allowance = Column(Integer, nullable=True)
    # Freeze days this plan allows; NULL = the business's freeze policy decides.
    freeze_days_allowed = Column(Integer, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint("business_id", "name", name="uq_gym_plan_name"),
        CheckConstraint("duration_days > 0", name="ck_gym_plan_duration"),
    )


class GymMembershipModel(Base):
    __tablename__ = "gym_memberships"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(
        Integer, ForeignKey("crm_contacts.id", ondelete="CASCADE"), nullable=False
    )
    plan_id = Column(
        Integer, ForeignKey("gym_plans.id", ondelete="SET NULL"), nullable=True
    )
    starts_on = Column(Date, nullable=False)
    ends_on = Column(Date, nullable=False)
    # active | frozen | cancelled. Expired is read from ends_on.
    status = Column(String(20), nullable=False, default="active")
    price = Column(Numeric(12, 2), nullable=True)
    # unpaid | partial | paid | waived
    payment_status = Column(String(20), nullable=False, default="unpaid")
    notes = Column(Text, nullable=True)
    # The expiry the member bought. ends_on moves when a freeze extends the membership.
    original_ends_on = Column(Date, nullable=True)
    discount = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    # The membership this one renews (a renewal chain, oldest first).
    renewed_from_id = Column(Integer, nullable=True)
    assigned_staff_id = Column(Integer, nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancel_reason = Column(String(300), nullable=True)
    created_by_user_id = _user_fk()
    created_at, updated_at = _timestamps()

    __table_args__ = (
        CheckConstraint("starts_on <= ends_on", name="ck_gym_membership_order"),
        Index("ix_gym_memberships_org_ends", "organization_id", "ends_on"),
        Index("ix_gym_memberships_contact", "contact_id"),
    )


class GymAttendanceModel(Base):
    __tablename__ = "gym_attendance"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    business_id = _business()
    contact_id = Column(
        Integer, ForeignKey("crm_contacts.id", ondelete="CASCADE"), nullable=False
    )
    checked_in_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    checked_out_at = Column(DateTime(timezone=True), nullable=True)
    # desk | app | agent
    source = Column(String(12), nullable=False, default="desk", server_default="desk")
    session_id = Column(Integer, nullable=True)
    staff_id = Column(
        Integer, ForeignKey("crm_staff.id", ondelete="SET NULL"), nullable=True
    )
    recorded_by_user_id = _user_fk()

    __table_args__ = (
        Index("ix_gym_attendance_org_time", "organization_id", "checked_in_at"),
    )


class KnowledgeCollectionModel(Base):
    """A named group of documents. An agent step that names a collection gets its
    documents, resolved to document UUIDs when the call starts."""

    __tablename__ = "knowledge_collections"

    id = Column(Integer, primary_key=True)
    collection_uuid = Column(
        String(36), unique=True, nullable=False, default=lambda: str(uuid.uuid4())
    )
    organization_id = _org()
    name = Column(String(120), nullable=False)
    description = Column(String(500), nullable=True)
    created_by_user_id = _user_fk()
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint(
            "organization_id", "name", name="uq_knowledge_collection_name"
        ),
    )


class KnowledgeCollectionDocumentModel(Base):
    __tablename__ = "knowledge_collection_documents"

    collection_id = Column(
        Integer,
        ForeignKey("knowledge_collections.id", ondelete="CASCADE"),
        primary_key=True,
    )
    document_id = Column(
        Integer,
        ForeignKey("knowledge_base_documents.id", ondelete="CASCADE"),
        primary_key=True,
    )
    added_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class CrmConnectionModel(Base):
    """An external CRM an organization connected: where and how to sync, and its tokens."""

    __tablename__ = "crm_connections"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    provider = Column(String(30), nullable=False)
    # connected | error | disconnected
    status = Column(String(20), nullable=False, default="connected")
    # external_only | hybrid
    mode = Column(String(20), nullable=False, default="hybrid")
    # Which system is authoritative per record type, e.g. {"contact": "ringent"}.
    authority = Column(JSON, nullable=False, default=dict)
    # OAuth tokens, encrypted by the column type. Never returned by any route.
    tokens = Column(EncryptedJSON(), nullable=True)
    api_domain = Column(String(200), nullable=True)
    accounts_server = Column(String(200), nullable=True)
    connected_by_user_id = _user_fk()
    last_error = Column(String(500), nullable=True)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    disconnected_at = Column(DateTime(timezone=True), nullable=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        Index(
            "uq_crm_connection_live",
            "organization_id",
            "provider",
            unique=True,
            postgresql_where=text("disconnected_at IS NULL"),
        ),
    )


class CrmExternalLinkModel(Base):
    """Ringent record <-> external record. Unique both ways, so a retried or repeated
    sync can never create a second external record or link two locals to one."""

    __tablename__ = "crm_external_links"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    connection_id = Column(
        Integer, ForeignKey("crm_connections.id", ondelete="CASCADE"), nullable=False
    )
    record_type = Column(String(30), nullable=False)
    local_id = Column(Integer, nullable=False)
    external_id = Column(String(100), nullable=False)
    external_module = Column(String(40), nullable=True)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "connection_id", "record_type", "local_id", name="uq_crm_link_local"
        ),
        UniqueConstraint(
            "connection_id", "record_type", "external_id", name="uq_crm_link_external"
        ),
    )


class CrmFieldMappingModel(Base):
    __tablename__ = "crm_field_mappings"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    connection_id = Column(
        Integer, ForeignKey("crm_connections.id", ondelete="CASCADE"), nullable=False
    )
    record_type = Column(String(30), nullable=False)
    local_field = Column(String(60), nullable=False)
    external_field = Column(String(100), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "connection_id", "record_type", "local_field", name="uq_crm_field_mapping"
        ),
    )


class CrmSyncJobModel(Base):
    """Outbox row and sync history in one: what to send, how it went, why it failed."""

    __tablename__ = "crm_sync_jobs"

    id = Column(Integer, primary_key=True)
    organization_id = _org()
    connection_id = Column(
        Integer, ForeignKey("crm_connections.id", ondelete="CASCADE"), nullable=False
    )
    record_type = Column(String(30), nullable=False)
    local_id = Column(Integer, nullable=False)
    # upsert_contact | create_note
    operation = Column(String(30), nullable=False)
    idempotency_key = Column(String(100), nullable=False)
    # pending | running | succeeded | failed | conflict | cancelled
    status = Column(String(20), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    next_attempt_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(String(1000), nullable=True)
    external_id = Column(String(100), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    created_at, updated_at = _timestamps()

    __table_args__ = (
        UniqueConstraint(
            "connection_id", "idempotency_key", name="uq_crm_sync_job_key"
        ),
        Index("ix_crm_sync_jobs_due", "status", "next_attempt_at"),
        Index("ix_crm_sync_jobs_org_created", "organization_id", "created_at"),
    )


# --------------------------------------------------------------------------------------
# Business scope wiring. Every table above that has ``business_id`` belongs to exactly one
# business workspace of its organization. The database enforces it with composite keys:
#   (organization_id, business_id)            -> business_workspaces(organization_id, id)
#   (organization_id, business_id, <parent>)  -> parent(organization_id, business_id, id)
# so a row can never name another organization's business, and a child (a membership, an
# appointment) can never point at a parent (a contact, a trainer) of another business.
# --------------------------------------------------------------------------------------

SCOPED_TABLES = [
    CrmPipelineStageModel,
    CrmLeadSourceModel,
    CrmContactModel,
    CrmActivityModel,
    CrmStaffModel,
    CrmStaffShiftModel,
    CrmStaffTimeOffModel,
    CrmTaskModel,
    CrmAppointmentModel,
    CrmCustomFieldDefinitionModel,
    TemplateInstallationModel,
    GymPlanModel,
    GymMembershipModel,
    GymAttendanceModel,
]

# Parents that children reference through the composite key.
_PARENTS = [
    CrmPipelineStageModel,
    CrmLeadSourceModel,
    CrmContactModel,
    CrmStaffModel,
    GymPlanModel,
]

# (child, child column, parent, on delete)
_CHILD_LINKS = [
    (CrmContactModel, "stage_id", CrmPipelineStageModel, "SET NULL (stage_id)"),
    (CrmContactModel, "source_id", CrmLeadSourceModel, "SET NULL (source_id)"),
    (CrmActivityModel, "contact_id", CrmContactModel, "CASCADE"),
    (CrmTaskModel, "contact_id", CrmContactModel, "CASCADE"),
    (CrmAppointmentModel, "contact_id", CrmContactModel, "CASCADE"),
    (CrmAppointmentModel, "staff_id", CrmStaffModel, "SET NULL (staff_id)"),
    (CrmStaffShiftModel, "staff_id", CrmStaffModel, "CASCADE"),
    (CrmStaffTimeOffModel, "staff_id", CrmStaffModel, "CASCADE"),
    (GymMembershipModel, "contact_id", CrmContactModel, "CASCADE"),
    (GymMembershipModel, "plan_id", GymPlanModel, "SET NULL (plan_id)"),
    (GymAttendanceModel, "contact_id", CrmContactModel, "CASCADE"),
    (GymAttendanceModel, "staff_id", CrmStaffModel, "SET NULL (staff_id)"),
]


def wire_business_scope(models, parents, links) -> None:
    """Tie ``models`` to their business and ``links`` to same-business parents. Called
    for the tables above and by modules defined elsewhere (gym_models.py)."""
    for model in models:
        table = model.__table__
        table.append_constraint(
            ForeignKeyConstraint(
                ["organization_id", "business_id"],
                ["business_workspaces.organization_id", "business_workspaces.id"],
                ondelete="RESTRICT",
                name=f"fk_{table.name}_business",
            )
        )
    for model in parents:
        model.__table__.append_constraint(
            UniqueConstraint(
                "organization_id",
                "business_id",
                "id",
                name=f"uq_{model.__table__.name}_business_id",
            )
        )
    for child, column, parent, ondelete in links:
        table, parent_table = child.__table__, parent.__table__
        table.append_constraint(
            ForeignKeyConstraint(
                ["organization_id", "business_id", column],
                [
                    f"{parent_table.name}.organization_id",
                    f"{parent_table.name}.business_id",
                    f"{parent_table.name}.id",
                ],
                ondelete=ondelete,
                name=f"fk_{table.name}_{column}_business",
            )
        )


wire_business_scope(SCOPED_TABLES, _PARENTS, _CHILD_LINKS)
