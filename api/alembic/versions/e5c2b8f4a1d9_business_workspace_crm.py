"""business workspace: CRM, staff and shifts, template modules, knowledge collections,
external CRM sync, member record scope and the crm tool category

Revision ID: e5c2b8f4a1d9
Revises: d1a7c3e9f5b2

The table DDL is frozen here as SQL, compiled from api/db/crm_models.py when this revision
was written, so later model edits cannot change what this revision creates.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from alembic_postgresql_enum import TableReference

revision: str = "e5c2b8f4a1d9"
down_revision: Union[str, None] = "d1a7c3e9f5b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TOOL_CATEGORIES = [
    "http_api",
    "end_call",
    "transfer_call",
    "transfer_agent",
    "calculator",
    "native",
    "integration",
    "mcp",
    "calendar",
]

_TABLES = [
    "crm_pipeline_stages",
    "crm_lead_sources",
    "crm_contacts",
    "crm_activities",
    "crm_staff",
    "crm_staff_shifts",
    "crm_staff_time_off",
    "crm_tasks",
    "crm_appointments",
    "crm_custom_field_definitions",
    "organization_template_installations",
    "gym_plans",
    "gym_memberships",
    "gym_attendance",
    "knowledge_collections",
    "knowledge_collection_documents",
    "crm_connections",
    "crm_external_links",
    "crm_field_mappings",
    "crm_sync_jobs",
]

_DDL = """
CREATE TABLE crm_pipeline_stages (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	key VARCHAR(50) NOT NULL,
	name VARCHAR(80) NOT NULL,
	position INTEGER NOT NULL,
	outcome VARCHAR(10) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_stage_org_key UNIQUE (organization_id, key),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_pipeline_stages_organization_id ON crm_pipeline_stages (organization_id);

CREATE TABLE crm_lead_sources (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	name VARCHAR(80) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_source_org_name UNIQUE (organization_id, name),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_lead_sources_organization_id ON crm_lead_sources (organization_id);

CREATE TABLE crm_contacts (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	name VARCHAR(200),
	phone VARCHAR(40),
	phone_normalized VARCHAR(20),
	email VARCHAR(320),
	lifecycle VARCHAR(20) NOT NULL,
	stage_id INTEGER,
	source_id INTEGER,
	interest VARCHAR(300),
	assigned_user_id INTEGER,
	custom_fields JSONB DEFAULT '{}' NOT NULL,
	created_via VARCHAR(20) NOT NULL,
	created_by_user_id INTEGER,
	workflow_run_id INTEGER,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	deleted_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	CONSTRAINT ck_crm_contact_lifecycle CHECK (lifecycle IN ('lead', 'customer', 'inactive')),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(stage_id) REFERENCES crm_pipeline_stages (id) ON DELETE SET NULL,
	FOREIGN KEY(source_id) REFERENCES crm_lead_sources (id) ON DELETE SET NULL,
	FOREIGN KEY(assigned_user_id) REFERENCES users (id) ON DELETE SET NULL,
	FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL,
	FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs (id) ON DELETE SET NULL
);
CREATE INDEX ix_crm_contacts_org_assigned ON crm_contacts (organization_id, assigned_user_id);
CREATE INDEX ix_crm_contacts_org_created ON crm_contacts (organization_id, created_at);
CREATE INDEX ix_crm_contacts_org_lifecycle ON crm_contacts (organization_id, lifecycle);
CREATE INDEX ix_crm_contacts_organization_id ON crm_contacts (organization_id);
CREATE UNIQUE INDEX uq_crm_contacts_org_phone ON crm_contacts (organization_id, phone_normalized) WHERE deleted_at IS NULL AND phone_normalized IS NOT NULL;

CREATE TABLE crm_activities (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	contact_id INTEGER,
	kind VARCHAR(30) NOT NULL,
	summary VARCHAR(500) NOT NULL,
	body TEXT,
	details JSON,
	workflow_run_id INTEGER,
	actor_user_id INTEGER,
	actor_kind VARCHAR(20) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(contact_id) REFERENCES crm_contacts (id) ON DELETE CASCADE,
	FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs (id) ON DELETE SET NULL,
	FOREIGN KEY(actor_user_id) REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_crm_activities_contact ON crm_activities (organization_id, contact_id, created_at);
CREATE INDEX ix_crm_activities_org_created ON crm_activities (organization_id, created_at);
CREATE INDEX ix_crm_activities_organization_id ON crm_activities (organization_id);

CREATE TABLE crm_staff (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	name VARCHAR(120) NOT NULL,
	job_title VARCHAR(120),
	responsibilities VARCHAR(500),
	phone VARCHAR(40),
	email VARCHAR(320),
	user_id INTEGER,
	active BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_crm_staff_organization_id ON crm_staff (organization_id);
CREATE UNIQUE INDEX uq_crm_staff_org_user ON crm_staff (organization_id, user_id) WHERE user_id IS NOT NULL;

CREATE TABLE crm_staff_shifts (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	staff_id INTEGER NOT NULL,
	weekday INTEGER NOT NULL,
	start_time TIME WITHOUT TIME ZONE NOT NULL,
	end_time TIME WITHOUT TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_crm_shift_weekday CHECK (weekday BETWEEN 0 AND 6),
	CONSTRAINT ck_crm_shift_order CHECK (start_time < end_time),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(staff_id) REFERENCES crm_staff (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_staff_shifts_organization_id ON crm_staff_shifts (organization_id);
CREATE INDEX ix_crm_staff_shifts_staff_id ON crm_staff_shifts (staff_id);

CREATE TABLE crm_staff_time_off (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	staff_id INTEGER NOT NULL,
	starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
	ends_at TIMESTAMP WITH TIME ZONE NOT NULL,
	reason VARCHAR(200),
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_crm_time_off_order CHECK (starts_at < ends_at),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(staff_id) REFERENCES crm_staff (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_staff_time_off_organization_id ON crm_staff_time_off (organization_id);
CREATE INDEX ix_crm_staff_time_off_staff_id ON crm_staff_time_off (staff_id);

CREATE TABLE crm_tasks (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	contact_id INTEGER,
	title VARCHAR(300) NOT NULL,
	notes TEXT,
	due_at TIMESTAMP WITH TIME ZONE,
	status VARCHAR(20) NOT NULL,
	assigned_user_id INTEGER,
	created_via VARCHAR(20) NOT NULL,
	created_by_user_id INTEGER,
	workflow_run_id INTEGER,
	idempotency_key VARCHAR(64),
	completed_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_task_key UNIQUE (organization_id, idempotency_key),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(contact_id) REFERENCES crm_contacts (id) ON DELETE CASCADE,
	FOREIGN KEY(assigned_user_id) REFERENCES users (id) ON DELETE SET NULL,
	FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL,
	FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs (id) ON DELETE SET NULL
);
CREATE INDEX ix_crm_tasks_org_assigned ON crm_tasks (organization_id, assigned_user_id);
CREATE INDEX ix_crm_tasks_org_status_due ON crm_tasks (organization_id, status, due_at);
CREATE INDEX ix_crm_tasks_organization_id ON crm_tasks (organization_id);

CREATE TABLE crm_appointments (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	contact_id INTEGER NOT NULL,
	kind VARCHAR(30) NOT NULL,
	title VARCHAR(200),
	starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
	ends_at TIMESTAMP WITH TIME ZONE NOT NULL,
	status VARCHAR(20) NOT NULL,
	staff_id INTEGER,
	assigned_user_id INTEGER,
	location VARCHAR(200),
	notes TEXT,
	created_via VARCHAR(20) NOT NULL,
	created_by_user_id INTEGER,
	workflow_run_id INTEGER,
	idempotency_key VARCHAR(64),
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_appointment_key UNIQUE (organization_id, idempotency_key),
	CONSTRAINT ck_crm_appointment_order CHECK (starts_at < ends_at),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(contact_id) REFERENCES crm_contacts (id) ON DELETE CASCADE,
	FOREIGN KEY(staff_id) REFERENCES crm_staff (id) ON DELETE SET NULL,
	FOREIGN KEY(assigned_user_id) REFERENCES users (id) ON DELETE SET NULL,
	FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL,
	FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs (id) ON DELETE SET NULL
);
CREATE INDEX ix_crm_appointments_contact ON crm_appointments (contact_id);
CREATE INDEX ix_crm_appointments_org_start ON crm_appointments (organization_id, starts_at);
CREATE INDEX ix_crm_appointments_organization_id ON crm_appointments (organization_id);
CREATE INDEX ix_crm_appointments_staff_start ON crm_appointments (staff_id, starts_at);

CREATE TABLE crm_custom_field_definitions (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	object_type VARCHAR(20) NOT NULL,
	key VARCHAR(40) NOT NULL,
	label VARCHAR(80) NOT NULL,
	field_type VARCHAR(20) NOT NULL,
	options JSON,
	required BOOLEAN NOT NULL,
	position INTEGER NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_custom_field_key UNIQUE (organization_id, object_type, key),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_custom_field_definitions_organization_id ON crm_custom_field_definitions (organization_id);

CREATE TABLE organization_template_installations (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	template_key VARCHAR(40) NOT NULL,
	version INTEGER NOT NULL,
	modules JSON NOT NULL,
	installed_by_user_id INTEGER,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_template_install UNIQUE (organization_id, template_key),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(installed_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_organization_template_installations_organization_id ON organization_template_installations (organization_id);

CREATE TABLE gym_plans (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	name VARCHAR(120) NOT NULL,
	duration_days INTEGER NOT NULL,
	price NUMERIC(12, 2),
	currency VARCHAR(3) NOT NULL,
	description TEXT,
	active BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_gym_plan_name UNIQUE (organization_id, name),
	CONSTRAINT ck_gym_plan_duration CHECK (duration_days > 0),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE
);
CREATE INDEX ix_gym_plans_organization_id ON gym_plans (organization_id);

CREATE TABLE gym_memberships (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	contact_id INTEGER NOT NULL,
	plan_id INTEGER,
	starts_on DATE NOT NULL,
	ends_on DATE NOT NULL,
	status VARCHAR(20) NOT NULL,
	price NUMERIC(12, 2),
	payment_status VARCHAR(20) NOT NULL,
	notes TEXT,
	created_by_user_id INTEGER,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_gym_membership_order CHECK (starts_on <= ends_on),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(contact_id) REFERENCES crm_contacts (id) ON DELETE CASCADE,
	FOREIGN KEY(plan_id) REFERENCES gym_plans (id) ON DELETE SET NULL,
	FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_gym_memberships_contact ON gym_memberships (contact_id);
CREATE INDEX ix_gym_memberships_org_ends ON gym_memberships (organization_id, ends_on);
CREATE INDEX ix_gym_memberships_organization_id ON gym_memberships (organization_id);

CREATE TABLE gym_attendance (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	contact_id INTEGER NOT NULL,
	checked_in_at TIMESTAMP WITH TIME ZONE NOT NULL,
	staff_id INTEGER,
	recorded_by_user_id INTEGER,
	PRIMARY KEY (id),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(contact_id) REFERENCES crm_contacts (id) ON DELETE CASCADE,
	FOREIGN KEY(staff_id) REFERENCES crm_staff (id) ON DELETE SET NULL,
	FOREIGN KEY(recorded_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_gym_attendance_org_time ON gym_attendance (organization_id, checked_in_at);
CREATE INDEX ix_gym_attendance_organization_id ON gym_attendance (organization_id);

CREATE TABLE knowledge_collections (
	id SERIAL NOT NULL,
	collection_uuid VARCHAR(36) NOT NULL,
	organization_id INTEGER NOT NULL,
	name VARCHAR(120) NOT NULL,
	description VARCHAR(500),
	created_by_user_id INTEGER,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_knowledge_collection_name UNIQUE (organization_id, name),
	UNIQUE (collection_uuid),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_knowledge_collections_organization_id ON knowledge_collections (organization_id);

CREATE TABLE knowledge_collection_documents (
	collection_id INTEGER NOT NULL,
	document_id INTEGER NOT NULL,
	added_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (collection_id, document_id),
	FOREIGN KEY(collection_id) REFERENCES knowledge_collections (id) ON DELETE CASCADE,
	FOREIGN KEY(document_id) REFERENCES knowledge_base_documents (id) ON DELETE CASCADE
);

CREATE TABLE crm_connections (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	provider VARCHAR(30) NOT NULL,
	status VARCHAR(20) NOT NULL,
	mode VARCHAR(20) NOT NULL,
	authority JSON NOT NULL,
	tokens JSON,
	api_domain VARCHAR(200),
	accounts_server VARCHAR(200),
	connected_by_user_id INTEGER,
	last_error VARCHAR(500),
	last_synced_at TIMESTAMP WITH TIME ZONE,
	disconnected_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(connected_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);
CREATE INDEX ix_crm_connections_organization_id ON crm_connections (organization_id);
CREATE UNIQUE INDEX uq_crm_connection_live ON crm_connections (organization_id, provider) WHERE disconnected_at IS NULL;

CREATE TABLE crm_external_links (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	connection_id INTEGER NOT NULL,
	record_type VARCHAR(30) NOT NULL,
	local_id INTEGER NOT NULL,
	external_id VARCHAR(100) NOT NULL,
	external_module VARCHAR(40),
	last_synced_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_link_local UNIQUE (connection_id, record_type, local_id),
	CONSTRAINT uq_crm_link_external UNIQUE (connection_id, record_type, external_id),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(connection_id) REFERENCES crm_connections (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_external_links_organization_id ON crm_external_links (organization_id);

CREATE TABLE crm_field_mappings (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	connection_id INTEGER NOT NULL,
	record_type VARCHAR(30) NOT NULL,
	local_field VARCHAR(60) NOT NULL,
	external_field VARCHAR(100) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_field_mapping UNIQUE (connection_id, record_type, local_field),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(connection_id) REFERENCES crm_connections (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_field_mappings_organization_id ON crm_field_mappings (organization_id);

CREATE TABLE crm_sync_jobs (
	id SERIAL NOT NULL,
	organization_id INTEGER NOT NULL,
	connection_id INTEGER NOT NULL,
	record_type VARCHAR(30) NOT NULL,
	local_id INTEGER NOT NULL,
	operation VARCHAR(30) NOT NULL,
	idempotency_key VARCHAR(100) NOT NULL,
	status VARCHAR(20) NOT NULL,
	attempts INTEGER NOT NULL,
	next_attempt_at TIMESTAMP WITH TIME ZONE,
	last_error VARCHAR(1000),
	external_id VARCHAR(100),
	finished_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_crm_sync_job_key UNIQUE (connection_id, idempotency_key),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE CASCADE,
	FOREIGN KEY(connection_id) REFERENCES crm_connections (id) ON DELETE CASCADE
);
CREATE INDEX ix_crm_sync_jobs_due ON crm_sync_jobs (status, next_attempt_at);
CREATE INDEX ix_crm_sync_jobs_org_created ON crm_sync_jobs (organization_id, created_at);
CREATE INDEX ix_crm_sync_jobs_organization_id ON crm_sync_jobs (organization_id);
"""


def _sync_tool_categories(values: list[str]) -> None:
    op.sync_enum_values(
        enum_schema="public",
        enum_name="tool_category",
        new_values=values,
        affected_columns=[
            TableReference(
                table_schema="public", table_name="tools", column_name="category"
            )
        ],
        enum_values_to_rename=[],
    )


def upgrade() -> None:
    # btree_gist lets one exclusion constraint compare a staff id and a time range.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    for statement in _DDL.split(";"):
        if statement.strip():
            op.execute(statement)
    op.execute(
        """
        ALTER TABLE crm_appointments ADD CONSTRAINT ex_crm_appointment_staff_overlap
        EXCLUDE USING gist (staff_id WITH =, tstzrange(starts_at, ends_at) WITH &&)
        WHERE (status = 'booked' AND staff_id IS NOT NULL)
        """
    )
    op.add_column(
        "organization_users", sa.Column("record_scope", sa.String(20), nullable=True)
    )
    _sync_tool_categories([*_TOOL_CATEGORIES, "crm"])


def downgrade() -> None:
    op.execute("DELETE FROM tools WHERE category = 'crm'")
    _sync_tool_categories(_TOOL_CATEGORIES)
    op.drop_column("organization_users", "record_scope")
    for table in reversed(_TABLES):
        op.drop_table(table)
