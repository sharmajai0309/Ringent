"""Remove deleted agents for good once their restore window has ended.

An agent the user deletes is only marked (``status = archived``, ``archived_at``): it can be
restored from Settings. This job, run daily, removes the ones deleted more than
``DELETED_AGENT_RETENTION_DAYS`` days ago together with their call history, then the stored
recordings and transcripts that belonged to them.

What it never does: touch an agent that was restored, or one a campaign still uses (it is
skipped and logged; remove the campaign and the next run takes it).
"""

from datetime import UTC, datetime, timedelta

from loguru import logger

from api import constants
from api.db import db_client
from api.services.storage import get_storage_for_backend


async def purge_expired_workflows(now: datetime | None = None, limit: int = 50) -> int:
    """Purge deleted agents past the retention period. Returns how many were removed."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=constants.DELETED_AGENT_RETENTION_DAYS)
    removed = 0
    for workflow_id in await db_client.list_expired_archived_workflow_ids(
        cutoff, limit
    ):
        try:
            result = await db_client.purge_workflow(workflow_id, cutoff)
        except Exception as error:  # noqa: BLE001 - one agent must not stop the rest
            logger.error(
                "Could not remove deleted agent {}: {}",
                workflow_id,
                type(error).__name__,
            )
            continue
        if result is None:
            logger.info(
                "Deleted agent {} was not removed (restored, or in a campaign)",
                workflow_id,
            )
            continue
        removed += 1
        missed = 0
        for backend, key in result["files"]:
            try:
                if not await get_storage_for_backend(backend).adelete_file(key):
                    missed += 1
            except Exception:  # noqa: BLE001 - the rows are gone; a leftover file is logged
                missed += 1
        logger.info(
            "Removed deleted agent {} ({} stored files, {} could not be deleted)",
            workflow_id,
            len(result["files"]),
            missed,
        )
    return removed
