"""Daily cleanup: remove deleted agents whose restore window has ended."""

from loguru import logger

from api.services.workflow.purge import purge_expired_workflows


async def purge_deleted_workflows(_ctx) -> int:
    """Safe to run on every worker at once: each agent is locked and re-checked before removal."""
    removed = await purge_expired_workflows()
    if removed:
        logger.info("Deleted-agent cleanup removed {} agent(s)", removed)
    return removed
