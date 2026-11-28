"""Business templates: versioned manifests of what a business type gets.

A manifest names the call flow (the Quick setup industry that builds the agent and its
instructions), the CRM modules it turns on, its pipeline, lead sources, custom fields,
which agent CRM operations suit it, its screens, a knowledge-base guide and default
external field mappings. Module tables exist for every organization (Alembic); installing
records that the organization uses them and seeds its own stages and fields.

Installing again, or upgrading to a newer version, only adds: a stage, source or field the
organization already has (by key or name) is left as the owner edited it, and nothing is
deleted. The knowledge guide is a list of what to write, never facts an agent could quote.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from api.db import db_client
from api.db.crm_models import CrmCustomFieldDefinitionModel, CrmLeadSourceModel

CORE_MODULES = ("contacts", "leads", "tasks", "appointments", "activities")


@dataclass(frozen=True)
class TemplateManifest:
    key: str
    version: int
    name: str
    category: str
    description: str
    # The Quick setup industry (workflow_generator/smb_industries.py) that builds the agent.
    agent_business_type: str
    modules: tuple[str, ...]
    labels: dict[str, str]
    appointment_kinds: tuple[str, ...]
    stages: tuple[dict, ...]
    lead_sources: tuple[str, ...]
    custom_fields: tuple[dict, ...]
    agent_operations: tuple[str, ...]
    views: tuple[dict, ...]
    knowledge_guide: tuple[dict, ...]
    zoho_contact_mapping: dict[str, str] = field(default_factory=dict)


def _stages(*rows: tuple[str, str, str]) -> tuple[dict, ...]:
    return tuple(
        {"key": key, "name": name, "outcome": outcome, "position": i}
        for i, (key, name, outcome) in enumerate(rows)
    )


GYM = TemplateManifest(
    key="gym",
    version=2,
    name="Gym and fitness studio",
    category="Health and fitness",
    description="Members, plans, renewals, trials and trainer sessions.",
    agent_business_type="gym",
    modules=(
        *CORE_MODULES,
        "gym_plans",
        "gym_memberships",
        "gym_attendance",
        "gym_members",
        "gym_freezes",
        "gym_payments",
        "gym_sessions",
        "staff",
    ),
    labels={
        "contact": "Member",
        "contacts": "Members",
        "lead": "Enquiry",
        "leads": "Enquiries",
        "staff": "Trainer",
        "staff_plural": "Trainers",
    },
    appointment_kinds=("trial", "session", "consultation"),
    stages=_stages(
        ("new_enquiry", "New enquiry", "open"),
        ("trial_booked", "Trial booked", "open"),
        ("trial_done", "Trial done", "open"),
        ("negotiation", "Discussing plan", "open"),
        ("joined", "Joined", "won"),
        ("lost", "Not joining", "lost"),
    ),
    lead_sources=("Phone call", "Walk-in", "Website", "Instagram", "Referral"),
    custom_fields=(
        {
            "key": "fitness_goal",
            "label": "Fitness goal",
            "field_type": "select",
            "options": [
                "Weight loss",
                "Muscle gain",
                "General fitness",
                "Sports",
                "Rehab",
            ],
        },
        {
            "key": "preferred_time",
            "label": "Preferred time",
            "field_type": "select",
            "options": ["Early morning", "Morning", "Afternoon", "Evening", "Night"],
        },
        {"key": "date_of_birth", "label": "Date of birth", "field_type": "date"},
    ),
    agent_operations=(
        "find_customer",
        "create_lead",
        "update_lead_status",
        "check_availability",
        "book_appointment",
        "create_follow_up",
        "log_activity",
        "membership_status",
        "send_verification_code",
        "verify_code",
        "business_info",
        "freeze_status",
        "my_appointments",
        "reschedule_appointment",
        "cancel_appointment",
        "log_complaint",
    ),
    views=(
        {"key": "gym_dashboard", "label": "Dashboard", "path": "/crm/gym"},
        {"key": "members", "label": "Members", "path": "/crm/gym/members"},
        {"key": "plans", "label": "Membership plans", "path": "/crm/gym/plans"},
        {"key": "memberships", "label": "Memberships", "path": "/crm/gym/memberships"},
        {"key": "freezes", "label": "Freeze and hold", "path": "/crm/gym/freezes"},
        {"key": "attendance", "label": "Attendance", "path": "/crm/gym/attendance"},
        {"key": "trainers", "label": "Trainers", "path": "/crm/gym/trainers"},
        {
            "key": "sessions",
            "label": "Classes and sessions",
            "path": "/crm/gym/sessions",
        },
        {"key": "payments", "label": "Payments", "path": "/crm/gym/payments"},
    ),
    knowledge_guide=(
        {
            "section": "Plans and prices",
            "write": "Each plan's name, length, price, what it includes, joining fee, GST.",
        },
        {
            "section": "Opening hours",
            "write": "Hours per day, holidays, ladies-only or peak hours if any.",
        },
        {
            "section": "Trial policy",
            "write": "Is a trial free, how long, what to bring, how to book.",
        },
        {
            "section": "Trainers and classes",
            "write": "Trainers' specialities and the weekly class timetable.",
        },
        {
            "section": "Rules and refunds",
            "write": "Freeze, transfer, refund and cancellation rules.",
        },
        {"section": "Location", "write": "Address, landmark, parking."},
    ),
    zoho_contact_mapping={
        "name": "Last_Name",
        "phone": "Phone",
        "email": "Email",
        "interest": "Description",
        "custom:fitness_goal": "Fitness_Goal",
    },
)

REAL_ESTATE = TemplateManifest(
    key="real_estate",
    version=2,
    name="Real estate",
    category="Property",
    description="Buyer and seller enquiries, site visits and brokers, on the shared CRM.",
    agent_business_type="real_estate",
    modules=(
        *CORE_MODULES,
        "estate_parties",
        "estate_properties",
        "estate_listings",
        "estate_enquiries",
        "estate_site_visits",
        "estate_offers",
        "staff",
    ),
    labels={
        "contact": "Client",
        "contacts": "Clients",
        "lead": "Enquiry",
        "leads": "Enquiries",
        "staff": "Broker",
        "staff_plural": "Brokers",
    },
    appointment_kinds=("site_visit", "meeting"),
    stages=_stages(
        ("new_enquiry", "New enquiry", "open"),
        ("qualified", "Qualified", "open"),
        ("site_visit", "Site visit booked", "open"),
        ("negotiation", "Negotiation", "open"),
        ("closed_won", "Deal closed", "won"),
        ("closed_lost", "Lost", "lost"),
    ),
    lead_sources=(
        "Phone call",
        "99acres",
        "MagicBricks",
        "Housing.com",
        "Referral",
        "Website",
    ),
    custom_fields=(
        {
            "key": "looking_to",
            "label": "Looking to",
            "field_type": "select",
            "options": ["Buy", "Rent", "Sell"],
        },
        {"key": "budget", "label": "Budget (INR)", "field_type": "number"},
        {
            "key": "preferred_location",
            "label": "Preferred location",
            "field_type": "text",
        },
        {
            "key": "property_type",
            "label": "Property type",
            "field_type": "select",
            "options": ["Apartment", "Villa", "Plot", "Commercial"],
        },
    ),
    agent_operations=(
        "find_customer",
        "create_lead",
        "update_lead_status",
        "check_availability",
        "book_appointment",
        "create_follow_up",
        "log_activity",
    ),
    views=(
        {"key": "estate_dashboard", "label": "Dashboard", "path": "/crm/estate"},
        {"key": "properties", "label": "Properties", "path": "/crm/estate/properties"},
        {"key": "buyers", "label": "Buyers", "path": "/crm/estate/buyers"},
        {"key": "sellers", "label": "Sellers", "path": "/crm/estate/sellers"},
        {
            "key": "enquiries",
            "label": "Property enquiries",
            "path": "/crm/estate/enquiries",
        },
        {"key": "site_visits", "label": "Site visits", "path": "/crm/estate/visits"},
        {"key": "offers", "label": "Offers", "path": "/crm/estate/offers"},
        {"key": "brokers", "label": "Brokers", "path": "/crm/estate/brokers"},
    ),
    knowledge_guide=(
        {
            "section": "Projects",
            "write": "Each project: location, configurations, sizes, price range, RERA number, possession date.",
        },
        {
            "section": "Site visits",
            "write": "Visit days and times, meeting point, what the visitor should bring.",
        },
        {
            "section": "Policies",
            "write": "Booking amount, brokerage, payment plans, cancellation.",
        },
    ),
)

TEMPLATES: dict[str, TemplateManifest] = {t.key: t for t in (GYM, REAL_ESTATE)}


def manifest(key: str) -> TemplateManifest | None:
    return TEMPLATES.get(key)


async def install(organization_id: int, key: str, user_id: int | None) -> dict:
    """Installs or upgrades. Returns what was added, so the owner sees the effect."""
    template = TEMPLATES[key]
    stages = await db_client.add_missing_stages(organization_id, template.stages)
    sources = await db_client.add_missing_named(
        CrmLeadSourceModel,
        organization_id,
        [{"name": n} for n in template.lead_sources],
    )
    existing_fields = await db_client.count_custom_fields(organization_id, "contact")
    fields = await db_client.add_missing_named(
        CrmCustomFieldDefinitionModel,
        organization_id,
        [
            {"object_type": "contact", "position": existing_fields + i, **f}
            for i, f in enumerate(template.custom_fields)
        ],
        key="key",
    )
    installation = await db_client.upsert_template_installation(
        organization_id, key, template.version, list(template.modules), user_id
    )
    return {
        "installation": installation,
        "added": {"stages": stages, "lead_sources": sources, "custom_fields": fields},
    }


async def installed_modules(organization_id: int) -> set[str]:
    modules: set[str] = set()
    for installation in await db_client.get_template_installations(organization_id):
        modules.update(installation.modules or [])
    return modules
