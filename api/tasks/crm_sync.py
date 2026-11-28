"""ARQ entry points for external CRM sync (api/services/crm/sync.py)."""

from api.services.crm import sync


async def process_crm_sync_job(ctx, job_id: int) -> str:
    return await sync.process_job(job_id)


async def sweep_crm_sync_jobs(ctx) -> int:
    return await sync.sweep()
