"""The record of writes to outside systems. See api/services/external_operations.py."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from api.db.base_client import BaseDBClient
from api.db.models import ExternalOperationModel

STARTED = "started"
SUCCEEDED = "succeeded"
FAILED = "failed"
UNCERTAIN = "uncertain"


class ExternalOperationClient(BaseDBClient):
    async def claim_external_operation(
        self,
        *,
        organization_id: int,
        workflow_run_id: int,
        operation_key: str,
        kind: str,
        window_secs: float | None,
        stale_after: timedelta,
    ) -> tuple[str, dict | None]:
        """Returns ("claimed", None) when the caller should do the write, otherwise why
        not: ("done", stored result), ("running", None) or ("uncertain", None)."""
        now = datetime.now(UTC)
        model = ExternalOperationModel
        async with self.async_session() as session:
            inserted = await session.execute(
                insert(model.__table__)
                .values(
                    organization_id=organization_id,
                    workflow_run_id=workflow_run_id,
                    operation_key=operation_key,
                    kind=kind,
                    status=STARTED,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing(constraint="uq_external_operations_org_key")
            )
            if inserted.rowcount:
                await session.commit()
                return "claimed", None

            row = (
                await session.execute(
                    select(model)
                    .where(
                        model.organization_id == organization_id,
                        model.operation_key == operation_key,
                    )
                    .with_for_update()
                )
            ).scalar_one()
            age = (now - row.updated_at).total_seconds()
            if row.status == SUCCEEDED and (window_secs is None or age < window_secs):
                stored = row.result
                await session.commit()
                return "done", stored
            if row.status == UNCERTAIN:
                await session.commit()
                return "uncertain", None
            if row.status == STARTED:
                # The worker that started this may have sent it and died. Nobody can know.
                if age < stale_after.total_seconds():
                    await session.commit()
                    return "running", None
                row.status = UNCERTAIN
                row.updated_at = now
                await session.commit()
                return "uncertain", None
            # Failed for certain, or a success long enough ago to be a new request.
            row.status = STARTED
            row.result = None
            row.updated_at = now
            await session.commit()
            return "claimed", None

    async def finish_external_operation(
        self,
        *,
        organization_id: int,
        operation_key: str,
        status: str,
        result: dict | None,
    ) -> None:
        async with self.async_session() as session:
            await session.execute(
                update(ExternalOperationModel)
                .where(
                    ExternalOperationModel.organization_id == organization_id,
                    ExternalOperationModel.operation_key == operation_key,
                )
                .values(status=status, result=result, updated_at=datetime.now(UTC))
            )
            await session.commit()
