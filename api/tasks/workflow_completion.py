from datetime import UTC, datetime, timedelta

from loguru import logger
from pipecat.utils.run_context import set_current_run_id

from api.db import db_client
from api.services.billing import config as billing_config
from api.services.compliance import record_opt_out_from_run
from api.services.telephony.external_pbx_writeback import (
    sync_external_pbx_call_record,
)
from api.services.workflow_run_billing import charge_completed_workflow_run
from api.tasks.run_integrations import run_integrations_post_workflow_run


async def process_workflow_completion(
    _ctx,
    workflow_run_id: int,
):
    """Process workflow completion: run integrations and report billing.

    Recording/transcript uploads happen in the pipeline process itself
    (api/services/workflow_run_artifacts.py) before this job is enqueued,
    so this task needs no shared filesystem with the web tier.

    Args:
        _ctx: ARQ context (unused)
        workflow_run_id: The workflow run ID
    """
    run_id = str(workflow_run_id)
    set_current_run_id(run_id)

    logger.info(f"Processing workflow completion for run {workflow_run_id}")

    # Run integrations including QA analysis (after uploads are complete)
    try:
        await run_integrations_post_workflow_run(_ctx, workflow_run_id)
    except Exception as e:
        logger.error(f"Error running integrations for workflow {workflow_run_id}: {e}")

    # A caller who asked not to be called again goes on the do-not-call list.
    try:
        await record_opt_out_from_run(workflow_run_id)
    except Exception as e:
        logger.error(f"Error recording opt-out for workflow {workflow_run_id}: {e}")

    # The call goes on the history of the customers it concerned (CRM).
    try:
        from api.services.crm.call_activity import record_call

        await record_call(workflow_run_id)
    except Exception as e:
        logger.error(
            f"Error recording the call on CRM history for {workflow_run_id}: {e}"
        )

    # Charge the organization's wallet for the completed call.
    try:
        await charge_completed_workflow_run(workflow_run_id)
    except Exception as e:
        logger.error(f"Error charging wallet for workflow {workflow_run_id}: {e}")

    # Deliberately last. The write-back reads the run's gathered context to
    # resolve the workflow's mapped lead fields, and on an abrupt hangup the
    # final variable extraction can still be in flight when this job starts --
    # it is an LLM call on a dead socket. The steps above are themselves slow
    # (QA is another LLM round-trip), so running after them gives that
    # extraction time to land instead of writing the lead without it. No-ops
    # for runs that never had a PBX leg.
    try:
        await sync_external_pbx_call_record(workflow_run_id)
    except Exception as e:
        logger.error(
            f"Error writing back to external PBX for workflow {workflow_run_id}: {e}"
        )

    logger.info(f"Completed workflow completion processing for run {workflow_run_id}")


async def sweep_unbilled_workflow_runs(_ctx) -> None:
    """Safety net: charge completed calls the completion job never billed.

    The job is lost when the process dies between marking the run complete and
    enqueueing it, or when Redis is down at that moment, and a billing error
    inside the job is only logged. Charging is idempotent per run, so this may
    overlap a job that is still running. Integrations are not re-run here.
    """
    if not billing_config.BILLING_ENABLED:
        return
    now = datetime.now(UTC)
    run_ids = await db_client.get_unbilled_completed_run_ids(
        created_after=now - timedelta(hours=24),
        # Leave the completion job time to bill the run itself.
        created_before=now - timedelta(minutes=30),
    )
    for run_id in run_ids:
        try:
            await charge_completed_workflow_run(run_id)
        except Exception as e:
            logger.error(f"Unbilled-run sweep could not charge run {run_id}: {e}")
    if run_ids:
        logger.warning(f"Unbilled-run sweep charged up to {len(run_ids)} run(s)")
