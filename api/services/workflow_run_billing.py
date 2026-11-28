"""Workflow-run billing hook: charge the organization's wallet once a run
completes (see ``api.services.billing``)."""

from loguru import logger

from api.db import db_client
from api.services.billing import charge_completed_run
from api.services.billing.costs import record_run_cost
from api.services.platform.usage_events import record_run_usage


async def charge_completed_workflow_run(workflow_run_id: int) -> None:
    """Load a completed workflow run and charge its organization's wallet."""
    workflow_run = await db_client.get_workflow_run_by_id(workflow_run_id)
    if not workflow_run:
        logger.warning(
            "Skipping billing: workflow run {} not found",
            workflow_run_id,
        )
        return
    if not getattr(workflow_run, "is_completed", False):
        logger.warning(
            "Skipping billing: workflow run {} is not completed", workflow_run_id
        )
        return

    # Costed for every run, text chats and billing-off installs included, so
    # the superadmin sees what each customer costs before any of it is charged.
    try:
        cost_info = await record_run_cost(workflow_run)
        await record_run_usage(workflow_run, cost_info)
    except Exception as e:
        logger.error(
            f"Could not record the cost of workflow run {workflow_run_id}: {e}"
        )
    await charge_completed_run(workflow_run)
