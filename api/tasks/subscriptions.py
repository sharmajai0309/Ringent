"""ARQ entry point for the subscription renewal sweep (api/services/platform/plans.py)."""

from api.services.platform import plans


async def sweep_subscriptions(ctx) -> dict[str, int]:
    return await plans.process_due_subscriptions()
