from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.future import select

from api.db.base_client import BaseDBClient
from api.db.models import DoNotCallNumberModel


class DoNotCallClient(BaseDBClient):
    async def add_do_not_call_numbers(
        self,
        organization_id: int,
        phone_numbers: list[str],
        *,
        source: str,
        note: str | None = None,
        workflow_run_id: int | None = None,
    ) -> int:
        """Add normalized numbers; returns how many were new."""
        if not phone_numbers:
            return 0
        async with self.async_session() as session:
            stmt = (
                insert(DoNotCallNumberModel)
                .values(
                    [
                        {
                            "organization_id": organization_id,
                            "phone_number": number,
                            "source": source,
                            "note": note,
                            "workflow_run_id": workflow_run_id,
                        }
                        for number in dict.fromkeys(phone_numbers)
                    ]
                )
                .on_conflict_do_nothing(constraint="uq_do_not_call_org_phone")
                .returning(DoNotCallNumberModel.id)
            )
            result = await session.execute(stmt)
            added = len(result.all())
            await session.commit()
            return added

    async def is_do_not_call_number(
        self, organization_id: int, phone_number: str
    ) -> bool:
        async with self.async_session() as session:
            result = await session.execute(
                select(DoNotCallNumberModel.id).where(
                    DoNotCallNumberModel.organization_id == organization_id,
                    DoNotCallNumberModel.phone_number == phone_number,
                )
            )
            return result.first() is not None

    async def get_do_not_call_numbers(
        self, organization_id: int, phone_numbers: list[str]
    ) -> set[str]:
        """Which of these normalized numbers are on the organization's list."""
        if not phone_numbers:
            return set()
        async with self.async_session() as session:
            result = await session.execute(
                select(DoNotCallNumberModel.phone_number).where(
                    DoNotCallNumberModel.organization_id == organization_id,
                    DoNotCallNumberModel.phone_number.in_(set(phone_numbers)),
                )
            )
            return {row[0] for row in result.all()}

    async def list_do_not_call_numbers(
        self,
        organization_id: int,
        *,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[DoNotCallNumberModel], int]:
        conditions = [DoNotCallNumberModel.organization_id == organization_id]
        if search:
            conditions.append(DoNotCallNumberModel.phone_number.contains(search))
        async with self.async_session() as session:
            total = await session.scalar(
                select(func.count(DoNotCallNumberModel.id)).where(*conditions)
            )
            result = await session.execute(
                select(DoNotCallNumberModel)
                .where(*conditions)
                .order_by(
                    DoNotCallNumberModel.created_at.desc(),
                    DoNotCallNumberModel.id.desc(),
                )
                .limit(limit)
                .offset(offset)
            )
            return list(result.scalars().all()), int(total or 0)

    async def delete_do_not_call_number(
        self, organization_id: int, entry_id: int
    ) -> bool:
        async with self.async_session() as session:
            result = await session.execute(
                delete(DoNotCallNumberModel).where(
                    DoNotCallNumberModel.id == entry_id,
                    DoNotCallNumberModel.organization_id == organization_id,
                )
            )
            await session.commit()
            return result.rowcount > 0
