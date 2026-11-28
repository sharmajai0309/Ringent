"""business workspaces: several independent businesses inside one organization

Adds business_workspaces (+ members, + reconciliation report), gives every CRM and gym
table a business_id tied to (organization_id, business_id) by composite foreign keys, and
moves uniqueness (stage key, phone, plan name, ...) from per organization to per business.

Existing data is assigned, never deleted: one workspace per installed template (or one
"Main business" when CRM rows exist without a template); rows go to the gym workspace if
the organization has one, else the first installed template's. Stages, sources and custom
fields of an organization with several templates are split by each template's manifest.
Organizations with more than one workspace get rows in workspace_reconciliation.

Downgrade restores the per-organization rules and fails, by design, once a business has
its own copy of a stage, source, plan or field (it would have to delete data).

Revision ID: c7d4e1a9b3f6
Revises: b5d7a2c9e4f1
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "c7d4e1a9b3f6"
down_revision: str | None = "b5d7a2c9e4f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Snapshot of the version-1 manifests (api/services/crm/templates.py) used only to split
# an organization's merged stages, sources and fields between its templates.
TEMPLATES = {
    "gym": {
        "name": "Gym and fitness studio",
        "stages": [
            "new_enquiry",
            "trial_booked",
            "trial_done",
            "negotiation",
            "joined",
            "lost",
        ],
        "sources": ["Phone call", "Walk-in", "Website", "Instagram", "Referral"],
        "fields": ["fitness_goal", "preferred_time", "date_of_birth"],
    },
    "real_estate": {
        "name": "Real estate",
        "stages": [
            "new_enquiry",
            "qualified",
            "site_visit",
            "negotiation",
            "closed_won",
            "closed_lost",
        ],
        "sources": [
            "Phone call",
            "99acres",
            "MagicBricks",
            "Housing.com",
            "Referral",
            "Website",
        ],
        "fields": ["looking_to", "budget", "preferred_location", "property_type"],
    },
}

SCOPED = [
    "crm_pipeline_stages",
    "crm_lead_sources",
    "crm_custom_field_definitions",
    "organization_template_installations",
    "crm_staff",
    "crm_staff_shifts",
    "crm_staff_time_off",
    "crm_contacts",
    "crm_activities",
    "crm_tasks",
    "crm_appointments",
    "gym_plans",
    "gym_memberships",
    "gym_attendance",
]
OPTIONAL = [
    "workflows",
    "telephony_phone_numbers",
    "knowledge_collections",
    "knowledge_base_documents",
]

# (table, key column, manifest list) for rows an organization with several templates merged
SPLIT = [
    ("crm_pipeline_stages", "key", "stages"),
    ("crm_lead_sources", "name", "sources"),
    ("crm_custom_field_definitions", "key", "fields"),
]
REPORTED = [
    "crm_contacts",
    "crm_activities",
    "crm_tasks",
    "crm_appointments",
    "crm_staff",
    "gym_plans",
    "gym_memberships",
    "gym_attendance",
]

# (child, column, parent, on delete)
CHILD_LINKS = [
    ("crm_contacts", "stage_id", "crm_pipeline_stages", "SET NULL (stage_id)"),
    ("crm_contacts", "source_id", "crm_lead_sources", "SET NULL (source_id)"),
    ("crm_activities", "contact_id", "crm_contacts", "CASCADE"),
    ("crm_tasks", "contact_id", "crm_contacts", "CASCADE"),
    ("crm_appointments", "contact_id", "crm_contacts", "CASCADE"),
    ("crm_appointments", "staff_id", "crm_staff", "SET NULL (staff_id)"),
    ("crm_staff_shifts", "staff_id", "crm_staff", "CASCADE"),
    ("crm_staff_time_off", "staff_id", "crm_staff", "CASCADE"),
    ("gym_memberships", "contact_id", "crm_contacts", "CASCADE"),
    ("gym_memberships", "plan_id", "gym_plans", "SET NULL (plan_id)"),
    ("gym_attendance", "contact_id", "crm_contacts", "CASCADE"),
    ("gym_attendance", "staff_id", "crm_staff", "SET NULL (staff_id)"),
]
PARENTS = [
    "crm_pipeline_stages",
    "crm_lead_sources",
    "crm_contacts",
    "crm_staff",
    "gym_plans",
]


def _create_workspace(conn, org: int, name: str, slug: str, template_key) -> int:
    return conn.execute(
        text(
            "INSERT INTO business_workspaces (organization_id, name, slug, template_key, status, settings, created_at, updated_at) "
            "VALUES (:o, :n, :s, :t, 'active', '{}', now(), now()) RETURNING id"
        ),
        {"o": org, "n": name, "s": slug, "t": template_key},
    ).scalar_one()


def _copy_row(conn, table: str, row_id: int, business_id: int) -> None:
    cols = [
        r[0]
        for r in conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = :t AND column_name NOT IN ('id', 'business_id') ORDER BY ordinal_position"
            ),
            {"t": table},
        )
    ]
    names = ", ".join(cols)
    conn.execute(
        text(
            f"INSERT INTO {table} ({names}, business_id) SELECT {names}, :b FROM {table} WHERE id = :i"
        ),
        {"b": business_id, "i": row_id},
    )


def _backfill_org(conn, org: int) -> None:
    installs = conn.execute(
        text(
            "SELECT id, template_key FROM organization_template_installations WHERE organization_id = :o ORDER BY id"
        ),
        {"o": org},
    ).all()
    if installs:
        workspaces = {
            key: _create_workspace(
                conn,
                org,
                TEMPLATES.get(key, {}).get("name") or key.replace("_", " ").title(),
                key,
                key,
            )
            for _, key in installs
        }
    else:
        workspaces = {None: _create_workspace(conn, org, "Main business", "main", None)}
    primary = workspaces.get("gym") or next(iter(workspaces.values()))
    many = len(workspaces) > 1

    for install_id, key in installs:
        conn.execute(
            text(
                "UPDATE organization_template_installations SET business_id = :b WHERE id = :i"
            ),
            {"b": workspaces[key], "i": install_id},
        )

    for table, key_col, manifest_field in SPLIT:
        rows = conn.execute(
            text(
                f"SELECT id, {key_col} FROM {table} WHERE organization_id = :o AND business_id IS NULL ORDER BY id"
            ),
            {"o": org},
        ).all()
        for row_id, key in rows:
            targets = (
                [
                    w
                    for tk, w in workspaces.items()
                    if tk in TEMPLATES and key in TEMPLATES[tk][manifest_field]
                ]
                if many
                else []
            ) or [primary]
            conn.execute(
                text(f"UPDATE {table} SET business_id = :b WHERE id = :i"),
                {"b": targets[0], "i": row_id},
            )
            for extra in targets[1:]:
                _copy_row(conn, table, row_id, extra)

    counts = {}
    for table in SCOPED:
        if table == "organization_template_installations":
            continue
        counts[table] = conn.execute(
            text(
                f"SELECT count(*) FROM {table} WHERE organization_id = :o AND business_id IS NULL"
            ),
            {"o": org},
        ).scalar_one()
        conn.execute(
            text(
                f"UPDATE {table} SET business_id = :b WHERE organization_id = :o AND business_id IS NULL"
            ),
            {"b": primary, "o": org},
        )

    # A contact keeps its stage and source by key/name inside its own business.
    conn.execute(
        text(
            "UPDATE crm_contacts c SET stage_id = (SELECT s2.id FROM crm_pipeline_stages s2 "
            "JOIN crm_pipeline_stages s1 ON s1.id = c.stage_id WHERE s2.business_id = c.business_id AND s2.key = s1.key) "
            "WHERE c.organization_id = :o AND c.stage_id IS NOT NULL "
            "AND (SELECT business_id FROM crm_pipeline_stages WHERE id = c.stage_id) <> c.business_id"
        ),
        {"o": org},
    )
    conn.execute(
        text(
            "UPDATE crm_contacts c SET source_id = (SELECT s2.id FROM crm_lead_sources s2 "
            "JOIN crm_lead_sources s1 ON s1.id = c.source_id WHERE s2.business_id = c.business_id AND s2.name = s1.name) "
            "WHERE c.organization_id = :o AND c.source_id IS NOT NULL "
            "AND (SELECT business_id FROM crm_lead_sources WHERE id = c.source_id) <> c.business_id"
        ),
        {"o": org},
    )

    resource_note = (
        "organization has several businesses: left unassigned, choose the business"
    )
    for table in OPTIONAL:
        n = conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE organization_id = :o"), {"o": org}
        ).scalar_one()
        if not n:
            continue
        if many:
            conn.execute(
                text(
                    "INSERT INTO workspace_reconciliation (organization_id, table_name, rows_assigned, assigned_business_id, reason, created_at) "
                    "VALUES (:o, :t, 0, NULL, :r, now())"
                ),
                {"o": org, "t": table, "r": f"{n} rows; {resource_note}"},
            )
        else:
            conn.execute(
                text(f"UPDATE {table} SET business_id = :b WHERE organization_id = :o"),
                {"b": primary, "o": org},
            )

    if many:
        for table in REPORTED:
            n = counts.get(table, 0)
            if n:
                conn.execute(
                    text(
                        "INSERT INTO workspace_reconciliation (organization_id, table_name, rows_assigned, assigned_business_id, reason, created_at) "
                        "VALUES (:o, :t, :n, :b, :r, now())"
                    ),
                    {
                        "o": org,
                        "t": table,
                        "n": n,
                        "b": primary,
                        "r": "organization had several templates; existing rows assigned to the gym (else first installed) business, review and move if wrong",
                    },
                )

    for business_id in workspaces.values():
        conn.execute(
            text(
                "INSERT INTO business_workspace_members (business_id, user_id, organization_id, created_at) "
                "SELECT :b, user_id, organization_id, now() FROM organization_users WHERE organization_id = :o "
                "ON CONFLICT DO NOTHING"
            ),
            {"b": business_id, "o": org},
        )


def upgrade() -> None:
    op.execute(
        """
CREATE TABLE business_workspaces (
	id SERIAL PRIMARY KEY,
	organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
	name VARCHAR(120) NOT NULL,
	slug VARCHAR(60) NOT NULL,
	template_key VARCHAR(40),
	status VARCHAR(12) NOT NULL DEFAULT 'active',
	settings JSONB NOT NULL DEFAULT '{}',
	created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
	created_at TIMESTAMPTZ NOT NULL,
	updated_at TIMESTAMPTZ NOT NULL,
	CONSTRAINT uq_business_org_id UNIQUE (organization_id, id),
	CONSTRAINT uq_business_org_slug UNIQUE (organization_id, slug)
)"""
    )
    op.execute(
        "CREATE INDEX ix_business_workspaces_organization_id ON business_workspaces (organization_id)"
    )
    op.execute(
        """
CREATE TABLE business_workspace_members (
	business_id INTEGER NOT NULL,
	user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
	organization_id INTEGER NOT NULL,
	created_at TIMESTAMPTZ NOT NULL,
	PRIMARY KEY (business_id, user_id),
	CONSTRAINT fk_business_member_business FOREIGN KEY (organization_id, business_id)
		REFERENCES business_workspaces (organization_id, id) ON DELETE CASCADE
)"""
    )
    op.execute(
        "CREATE INDEX ix_business_member_user ON business_workspace_members (user_id)"
    )
    op.execute(
        """
CREATE TABLE workspace_reconciliation (
	id SERIAL PRIMARY KEY,
	organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
	table_name VARCHAR(60) NOT NULL,
	rows_assigned INTEGER NOT NULL,
	assigned_business_id INTEGER,
	reason VARCHAR(300) NOT NULL,
	created_at TIMESTAMPTZ NOT NULL
)"""
    )
    op.execute(
        "CREATE INDEX ix_workspace_reconciliation_org ON workspace_reconciliation (organization_id)"
    )

    for table in SCOPED + OPTIONAL:
        op.execute(f"ALTER TABLE {table} ADD COLUMN business_id INTEGER")

    # old per-organization uniqueness goes first: backfill copies a stage/source/field into
    # each business that uses it
    op.execute("ALTER TABLE crm_pipeline_stages DROP CONSTRAINT uq_crm_stage_org_key")
    op.execute("ALTER TABLE crm_lead_sources DROP CONSTRAINT uq_crm_source_org_name")
    op.execute("DROP INDEX uq_crm_contacts_org_phone")
    op.execute("DROP INDEX uq_crm_staff_org_user")
    op.execute(
        "ALTER TABLE crm_custom_field_definitions DROP CONSTRAINT uq_crm_custom_field_key"
    )
    op.execute(
        "ALTER TABLE organization_template_installations DROP CONSTRAINT uq_template_install"
    )
    op.execute("ALTER TABLE gym_plans DROP CONSTRAINT uq_gym_plan_name")

    conn = op.get_bind()
    orgs = {
        r[0]
        for t in SCOPED + ["organization_template_installations"]
        for r in conn.execute(text(f"SELECT DISTINCT organization_id FROM {t}"))
    }
    for org in sorted(orgs):
        _backfill_org(conn, org)

    for table in SCOPED:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN business_id SET NOT NULL")
        op.execute(f"CREATE INDEX ix_{table}_business_id ON {table} (business_id)")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT fk_{table}_business FOREIGN KEY (organization_id, business_id) "
            "REFERENCES business_workspaces (organization_id, id) ON DELETE RESTRICT"
        )
    for table in OPTIONAL:
        op.execute(f"CREATE INDEX ix_{table}_business_id ON {table} (business_id)")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT fk_{table}_business FOREIGN KEY (organization_id, business_id) "
            "REFERENCES business_workspaces (organization_id, id) ON DELETE RESTRICT"
        )

    # uniqueness per business instead of per organization (same names, so code that
    # recognises a violation by constraint name keeps working)
    op.execute(
        "ALTER TABLE crm_pipeline_stages ADD CONSTRAINT uq_crm_stage_org_key UNIQUE (business_id, key)"
    )
    op.execute(
        "ALTER TABLE crm_lead_sources ADD CONSTRAINT uq_crm_source_org_name UNIQUE (business_id, name)"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_crm_contacts_org_phone ON crm_contacts (business_id, phone_normalized) "
        "WHERE deleted_at IS NULL AND phone_normalized IS NOT NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_crm_staff_org_user ON crm_staff (business_id, user_id) WHERE user_id IS NOT NULL"
    )
    op.execute(
        "ALTER TABLE crm_custom_field_definitions ADD CONSTRAINT uq_crm_custom_field_key UNIQUE (business_id, object_type, key)"
    )
    op.execute(
        "ALTER TABLE organization_template_installations ADD CONSTRAINT uq_template_install UNIQUE (business_id, template_key)"
    )
    op.execute(
        "ALTER TABLE gym_plans ADD CONSTRAINT uq_gym_plan_name UNIQUE (business_id, name)"
    )

    # children point only at parents of their own business
    for parent in PARENTS:
        op.execute(
            f"ALTER TABLE {parent} ADD CONSTRAINT uq_{parent}_business_id UNIQUE (organization_id, business_id, id)"
        )
    for child, column, parent, ondelete in CHILD_LINKS:
        op.execute(
            f"ALTER TABLE {child} ADD CONSTRAINT fk_{child}_{column}_business "
            f"FOREIGN KEY (organization_id, business_id, {column}) "
            f"REFERENCES {parent} (organization_id, business_id, id) ON DELETE {ondelete}"
        )


def downgrade() -> None:
    # Safe only while no business has more than one copy of a stage, source, plan or field.
    for child, column, _parent, _ondelete in CHILD_LINKS:
        op.execute(f"ALTER TABLE {child} DROP CONSTRAINT fk_{child}_{column}_business")
    for parent in PARENTS:
        op.execute(f"ALTER TABLE {parent} DROP CONSTRAINT uq_{parent}_business_id")

    op.execute("ALTER TABLE gym_plans DROP CONSTRAINT uq_gym_plan_name")
    op.execute(
        "ALTER TABLE gym_plans ADD CONSTRAINT uq_gym_plan_name UNIQUE (organization_id, name)"
    )
    op.execute(
        "ALTER TABLE organization_template_installations DROP CONSTRAINT uq_template_install"
    )
    op.execute(
        "ALTER TABLE organization_template_installations ADD CONSTRAINT uq_template_install UNIQUE (organization_id, template_key)"
    )
    op.execute(
        "ALTER TABLE crm_custom_field_definitions DROP CONSTRAINT uq_crm_custom_field_key"
    )
    op.execute(
        "ALTER TABLE crm_custom_field_definitions ADD CONSTRAINT uq_crm_custom_field_key UNIQUE (organization_id, object_type, key)"
    )
    op.execute("DROP INDEX uq_crm_staff_org_user")
    op.execute(
        "CREATE UNIQUE INDEX uq_crm_staff_org_user ON crm_staff (organization_id, user_id) WHERE user_id IS NOT NULL"
    )
    op.execute("DROP INDEX uq_crm_contacts_org_phone")
    op.execute(
        "CREATE UNIQUE INDEX uq_crm_contacts_org_phone ON crm_contacts (organization_id, phone_normalized) "
        "WHERE deleted_at IS NULL AND phone_normalized IS NOT NULL"
    )
    op.execute("ALTER TABLE crm_lead_sources DROP CONSTRAINT uq_crm_source_org_name")
    op.execute(
        "ALTER TABLE crm_lead_sources ADD CONSTRAINT uq_crm_source_org_name UNIQUE (organization_id, name)"
    )
    op.execute("ALTER TABLE crm_pipeline_stages DROP CONSTRAINT uq_crm_stage_org_key")
    op.execute(
        "ALTER TABLE crm_pipeline_stages ADD CONSTRAINT uq_crm_stage_org_key UNIQUE (organization_id, key)"
    )

    for table in OPTIONAL + SCOPED:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT fk_{table}_business")
        op.execute(f"DROP INDEX ix_{table}_business_id")
        op.execute(f"ALTER TABLE {table} DROP COLUMN business_id")
    op.execute("DROP TABLE workspace_reconciliation")
    op.execute("DROP TABLE business_workspace_members")
    op.execute("DROP TABLE business_workspaces")
