"""Knowledge-base cleanup: jobs that were lost, and documents past their restore window."""

from datetime import UTC, datetime, timedelta

from loguru import logger

from api import constants
from api.db import db_client
from api.services.knowledge_security import metrics as kb_metrics
from api.services.security import audit
from api.services.storage import storage_fs

# A job is cut off by ARQ long before this, so a document still "processing" has no job.
STUCK_PROCESSING_AFTER = timedelta(minutes=30)
# A queue can be long; a job not started in this time was lost.
STUCK_PENDING_AFTER = timedelta(minutes=60)
STUCK_MESSAGE = "Processing did not finish. Use Retry to process this document again."


async def sweep_stuck_knowledge_documents(_ctx) -> int:
    now = datetime.now(UTC)
    swept = await db_client.fail_stuck_documents(
        processing_before=now - STUCK_PROCESSING_AFTER,
        pending_before=now - STUCK_PENDING_AFTER,
        error_message=STUCK_MESSAGE,
    )
    if swept:
        logger.warning("Marked {} stuck knowledge document(s) as failed", swept)
        for _ in range(swept):
            kb_metrics.record("processing_failed")
    return swept


async def purge_deleted_knowledge_documents(_ctx) -> int:
    """Safe on every worker at once: each document is locked and re-checked first."""
    cutoff = datetime.now(UTC) - timedelta(
        days=constants.DELETED_DOCUMENT_RETENTION_DAYS
    )
    removed = 0
    for document_id in await db_client.list_expired_deleted_document_ids(cutoff):
        try:
            # The row is gone after the purge, so what the audit record needs is read first.
            before = await db_client.get_document_by_id(document_id)
            gone = await db_client.purge_document(
                document_id, cutoff, storage_fs.adelete_file
            )
            removed += gone
            if gone and before is not None:
                await audit.record(
                    audit.KNOWLEDGE_PURGED,
                    organization_id=before.organization_id,
                    target=before.document_uuid,
                    details={
                        "filename": before.filename,
                        "retention_days": constants.DELETED_DOCUMENT_RETENTION_DAYS,
                    },
                )
        except Exception as error:  # noqa: BLE001 - one document must not stop the rest
            logger.error(
                "Could not remove deleted document {}: {}",
                document_id,
                type(error).__name__,
            )
    if removed:
        logger.info("Knowledge-base cleanup removed {} document(s)", removed)
    return removed
