"""Settings a superuser changes from the admin panel, kept in the database.

Today there is one: the trial credit a new business account starts with.
"""

from api.db import db_client

BUSINESS_TRIAL_CREDIT_KEY = "business_trial_credit_minor"
# Rs 10,000 in paise: a typo guard, not a business rule.
MAX_TRIAL_CREDIT_MINOR = 1_000_000


async def get_business_trial_credit_minor() -> int:
    value = await db_client.get_platform_setting(BUSINESS_TRIAL_CREDIT_KEY)
    return value if isinstance(value, int) and value > 0 else 0


async def set_business_trial_credit_minor(
    amount_minor: int, *, updated_by: int
) -> None:
    if not 0 <= amount_minor <= MAX_TRIAL_CREDIT_MINOR:
        raise ValueError(
            f"Trial credit must be between 0 and {MAX_TRIAL_CREDIT_MINOR} paise"
        )
    await db_client.set_platform_setting(
        BUSINESS_TRIAL_CREDIT_KEY, amount_minor, updated_by=updated_by
    )


async def grant_business_trial_credit(organization_id: int) -> int:
    """Give a new business its trial credit, once. Returns the paise granted (0 if none)."""
    amount = await get_business_trial_credit_minor()
    entry = await db_client.grant_credit_once(
        organization_id=organization_id,
        origin="trial",
        amount_minor=amount,
        description="Trial credit",
    )
    return amount if entry is not None else 0
