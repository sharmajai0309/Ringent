"""Queries for external CRM sync: connections, the outbox (``crm_sync_jobs``), external id
links and field mappings. The sync logic is in api/services/crm/sync.py."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Sequence

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from api.db.base_client import BaseDBClient
from api.db.crm_models import (
    CrmConnectionModel,
    CrmExternalLinkModel,
    CrmFieldMappingModel,
    CrmSyncJobModel,
)


def _now() -> datetime:
    return datetime.now(UTC)


class CrmSyncClient(BaseDBClient):
    async def live_crm_connection(
        self, organization_id: int
    ) -> CrmConnectionModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(CrmConnectionModel)
                    .where(
                        CrmConnectionModel.organization_id == organization_id,
                        CrmConnectionModel.disconnected_at.is_(None),
                    )
                    .order_by(CrmConnectionModel.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

    async def queue_crm_sync_job(
        self,
        connection: CrmConnectionModel,
        record_type: str,
        local_id: int,
        operation: str,
        key: str,
    ) -> int | None:
        """The new job's id, or None when this key is already queued."""
        async with self.async_session() as session:
            result = await session.execute(
                insert(CrmSyncJobModel)
                .values(
                    organization_id=connection.organization_id,
                    connection_id=connection.id,
                    record_type=record_type,
                    local_id=local_id,
                    operation=operation,
                    idempotency_key=key,
                    status="pending",
                    attempts=0,
                    next_attempt_at=_now(),
                    created_at=_now(),
                    updated_at=_now(),
                )
                .on_conflict_do_nothing(constraint="uq_crm_sync_job_key")
                .returning(CrmSyncJobModel.id)
            )
            job_id = result.scalar_one_or_none()
            await session.commit()
            return job_id

    async def claim_crm_sync_job(self, job_id: int) -> CrmSyncJobModel | None:
        """Moves a pending job to running and counts the attempt; None if not pending."""
        async with self.async_session() as session:
            result = await session.execute(
                update(CrmSyncJobModel)
                .where(
                    CrmSyncJobModel.id == job_id, CrmSyncJobModel.status == "pending"
                )
                .values(
                    status="running",
                    attempts=CrmSyncJobModel.attempts + 1,
                    updated_at=_now(),
                )
                .returning(CrmSyncJobModel)
            )
            job = result.scalar_one_or_none()
            if job is not None:
                session.expunge(job)  # keep its loaded values after the commit
            await session.commit()
            return job

    async def finish_crm_sync_job(
        self,
        job_id: int,
        status: str,
        *,
        error: str | None = None,
        external_id: str | None = None,
        retry_at: datetime | None = None,
    ) -> None:
        async with self.async_session() as session:
            await session.execute(
                update(CrmSyncJobModel)
                .where(CrmSyncJobModel.id == job_id)
                .values(
                    status=status,
                    last_error=error[:1000] if error else None,
                    external_id=external_id,
                    next_attempt_at=retry_at,
                    finished_at=None if status == "pending" else _now(),
                    updated_at=_now(),
                )
            )
            await session.commit()

    async def update_crm_connection(self, connection_id: int, **values) -> None:
        async with self.async_session() as session:
            await session.execute(
                update(CrmConnectionModel)
                .where(CrmConnectionModel.id == connection_id)
                .values(updated_at=_now(), **values)
            )
            await session.commit()

    async def crm_field_mapping(
        self, connection_id: int, record_type: str
    ) -> dict[str, str]:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(CrmFieldMappingModel).where(
                        CrmFieldMappingModel.connection_id == connection_id,
                        CrmFieldMappingModel.record_type == record_type,
                    )
                )
            ).scalars()
            return {r.local_field: r.external_field for r in rows}

    async def replace_crm_field_mappings(
        self, organization_id: int, connection_id: int, rows: Sequence[tuple[str, str]]
    ) -> bool:
        """False when a concurrent save got there first."""
        async with self.async_session() as session:
            await session.execute(
                delete(CrmFieldMappingModel).where(
                    CrmFieldMappingModel.organization_id == organization_id,
                    CrmFieldMappingModel.connection_id == connection_id,
                )
            )
            session.add_all(
                CrmFieldMappingModel(
                    organization_id=organization_id,
                    connection_id=connection_id,
                    record_type="contact",
                    local_field=local,
                    external_field=external,
                )
                for local, external in rows
            )
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                return False
            return True

    async def get_crm_link(
        self, connection_id: int, record_type: str, local_id: int
    ) -> CrmExternalLinkModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(CrmExternalLinkModel).where(
                        CrmExternalLinkModel.connection_id == connection_id,
                        CrmExternalLinkModel.record_type == record_type,
                        CrmExternalLinkModel.local_id == local_id,
                    )
                )
            ).scalar_one_or_none()

    async def save_crm_link(
        self,
        connection: CrmConnectionModel,
        local_id: int,
        external_id: str,
        module: str,
    ) -> None:
        async with self.async_session() as session:
            await session.execute(
                insert(CrmExternalLinkModel)
                .values(
                    organization_id=connection.organization_id,
                    connection_id=connection.id,
                    record_type="contact",
                    local_id=local_id,
                    external_id=external_id,
                    external_module=module,
                    last_synced_at=_now(),
                    created_at=_now(),
                )
                .on_conflict_do_update(
                    constraint="uq_crm_link_local",
                    set_={
                        "last_synced_at": _now(),
                        "external_id": external_id,
                        "external_module": module,
                    },
                )
            )
            await session.commit()

    async def due_crm_sync_jobs(
        self, stuck_after: timedelta, limit: int = 200
    ) -> list[int]:
        """Releases jobs a dead worker left running, then lists pending jobs that are due."""
        async with self.async_session() as session:
            await session.execute(
                update(CrmSyncJobModel)
                .where(
                    CrmSyncJobModel.status == "running",
                    CrmSyncJobModel.updated_at < _now() - stuck_after,
                )
                .values(status="pending", next_attempt_at=_now(), updated_at=_now())
            )
            due = list(
                (
                    await session.execute(
                        select(CrmSyncJobModel.id)
                        .where(
                            CrmSyncJobModel.status == "pending",
                            or_(
                                CrmSyncJobModel.next_attempt_at.is_(None),
                                CrmSyncJobModel.next_attempt_at <= _now(),
                            ),
                        )
                        .limit(limit)
                    )
                ).scalars()
            )
            await session.commit()
            return due

    async def requeue_crm_sync_job(
        self, organization_id: int, job_id: int, resolution: str | None
    ) -> CrmSyncJobModel | None:
        """A failed or conflicting job back to pending; ``keep_ringent`` marks the link as
        just synced so the conflict check lets Ringent's version through; ``keep_external``
        cancels the job instead. Other jobs come back unchanged."""
        async with self.async_session() as session:
            job = (
                await session.execute(
                    select(CrmSyncJobModel).where(
                        CrmSyncJobModel.id == job_id,
                        CrmSyncJobModel.organization_id == organization_id,
                    )
                )
            ).scalar_one_or_none()
            if job is None or job.status not in ("failed", "conflict"):
                return job
            if resolution == "keep_external":
                job.status = "cancelled"
                job.last_error = "Kept the external CRM's version."
                job.finished_at = _now()
            else:
                if job.status == "conflict" and resolution == "keep_ringent":
                    await session.execute(
                        update(CrmExternalLinkModel)
                        .where(
                            CrmExternalLinkModel.connection_id == job.connection_id,
                            CrmExternalLinkModel.record_type == job.record_type,
                            CrmExternalLinkModel.local_id == job.local_id,
                        )
                        .values(last_synced_at=_now() + timedelta(days=3650))
                    )
                job.status = "pending"
                job.attempts = 0
                job.next_attempt_at = _now()
                job.finished_at = None
            job.updated_at = _now()
            await session.commit()
            await session.refresh(job)
            return job

    async def close_crm_connection(self, connection_id: int) -> None:
        """Cancels queued jobs and deletes the tokens; links and history stay."""
        async with self.async_session() as session:
            await session.execute(
                update(CrmSyncJobModel)
                .where(
                    CrmSyncJobModel.connection_id == connection_id,
                    CrmSyncJobModel.status.in_(("pending", "running")),
                )
                .values(
                    status="cancelled",
                    last_error="The CRM was disconnected.",
                    finished_at=_now(),
                )
            )
            await session.execute(
                update(CrmConnectionModel)
                .where(CrmConnectionModel.id == connection_id)
                .values(
                    tokens=None,
                    status="disconnected",
                    disconnected_at=_now(),
                    updated_at=_now(),
                )
            )
            await session.commit()

    async def crm_sync_counts(self, organization_id: int) -> dict[str, int]:
        async with self.async_session() as session:
            rows = await session.execute(
                select(CrmSyncJobModel.status, func.count())
                .where(CrmSyncJobModel.organization_id == organization_id)
                .group_by(CrmSyncJobModel.status)
            )
            return {status: n for status, n in rows.all()}

    async def list_crm_sync_jobs(
        self, organization_id: int, status: str | None, offset: int, limit: int
    ) -> tuple[list[CrmSyncJobModel], int]:
        conditions = [CrmSyncJobModel.organization_id == organization_id]
        if status:
            conditions.append(CrmSyncJobModel.status == status)
        async with self.async_session() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(CrmSyncJobModel).where(*conditions)
                )
            ).scalar_one()
            items = list(
                (
                    await session.execute(
                        select(CrmSyncJobModel)
                        .where(*conditions)
                        .order_by(
                            CrmSyncJobModel.created_at.desc(), CrmSyncJobModel.id.desc()
                        )
                        .offset(offset)
                        .limit(limit)
                    )
                ).scalars()
            )
            return items, total
