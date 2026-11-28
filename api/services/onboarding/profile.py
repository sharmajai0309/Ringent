"""The first-run profile: reading it, saving a step, and what finishing it triggers."""

from api.db import db_client
from api.db.models import UserModel
from api.schemas.onboarding_profile import ProfileResponse, ProfileUpdate
from api.services import platform_settings

PERSON_FIELDS = ("name", "phone", "job_title")
# Stored in organizations.profile (the company name has its own column).
PROFILE_FIELDS = (
    "website",
    "city",
    "state",
    "business_type",
    "call_use",
    "monthly_calls",
    "team_size",
    "source",
)
COMPANY_FIELDS = ("company_name", "account_type", *PROFILE_FIELDS)


class CompanyEditNotAllowed(Exception):
    """The member may only change their own details, not the company's."""


async def get_profile(user: UserModel, *, can_edit_company: bool) -> ProfileResponse:
    fresh = await db_client.get_user_by_id(user.id) or user
    organization = await db_client.get_organization_by_id(user.selected_organization_id)
    stored = (organization.profile if organization else None) or {}
    return ProfileResponse(
        name=fresh.name,
        phone=fresh.phone,
        job_title=fresh.job_title,
        company_name=organization.name if organization else None,
        website=stored.get("website"),
        city=stored.get("city"),
        state=stored.get("state"),
        account_type=organization.account_type if organization else "developer",
        account_type_locked=bool(organization and organization.account_type_locked),
        business_type=stored.get("business_type"),
        call_use=stored.get("call_use"),
        monthly_calls=stored.get("monthly_calls"),
        team_size=stored.get("team_size"),
        source=stored.get("source"),
        completed=bool(organization and organization.profile_completed_at),
        can_edit_company=can_edit_company,
    )


async def save_profile(
    user: UserModel, update: ProfileUpdate, *, can_edit_company: bool
) -> tuple[ProfileResponse, dict]:
    """Apply the fields given. Returns the new profile and what changed (for the audit log).

    Raises CompanyEditNotAllowed when company fields are sent without permission.
    """
    sent = update.model_dump(exclude_unset=True)
    if not can_edit_company and any(f in sent for f in COMPANY_FIELDS):
        raise CompanyEditNotAllowed()

    person = {f: (sent[f] or None) for f in PERSON_FIELDS if f in sent}
    if person:
        await db_client.update_user_profile(user.id, **person)

    organization_id = user.selected_organization_id
    organization = await db_client.get_organization_by_id(organization_id)
    changes: dict = {"fields": sorted(sent)}
    previous_type = organization.account_type

    new_type = sent.get("account_type")
    # A superuser-locked type stays as it is; the rest of the step still saves.
    if new_type and new_type != previous_type and not organization.account_type_locked:
        await db_client.set_organization_account_type(
            organization_id, account_type=new_type
        )
        changes["account_type"] = {"from": previous_type, "to": new_type}

    patch = {f: (sent[f] or None) for f in PROFILE_FIELDS if f in sent}
    company_name = sent.get("company_name")
    if company_name is not None or patch:
        await db_client.update_organization_profile(
            organization_id, name=company_name, profile=patch
        )

    completed_now = False
    trial_credit = 0
    after = await get_profile(user, can_edit_company=can_edit_company)
    if (
        not after.completed
        and after.name
        and after.company_name
        and after.business_type
    ):
        completed_now = await db_client.update_organization_profile(
            organization_id, complete=True
        )
        if completed_now and after.account_type == "business":
            # The type is only known now, so this is when a new business gets its trial credit.
            trial_credit = await platform_settings.grant_business_trial_credit(
                organization_id
            )
        after = await get_profile(user, can_edit_company=can_edit_company)
    after.trial_credit_minor = trial_credit
    changes["completed"] = completed_now
    return after, changes
