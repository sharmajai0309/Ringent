"""Business workspaces of an organization and who may open them
(architecture/13-business-workspaces.md).

A workspace row is organization-level data (it is what the business scope hooks point
at), so these queries take the organization id and filter by it, like every other client.
"""

from __future__ import annotations

import re
from typing import Iterable

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from api.db.base_client import BaseDBClient
from api.db.workspace_models import (
    BusinessWorkspaceMemberModel,
    BusinessWorkspaceModel,
    WorkspaceReconciliationModel,
)


class DuplicateBusinessError(Exception):
    """A business with this name already exists in the organization."""


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (slug or "business")[:50]


class WorkspaceClient(BaseDBClient):
    async def list_business_workspaces(
        self,
        organization_id: int,
        *,
        user_id: int | None = None,
        include_archived: bool = False,
    ) -> list[BusinessWorkspaceModel]:
        """``user_id`` None lists every business (owners, admins); otherwise only the
        businesses that member was assigned to."""
        query = select(BusinessWorkspaceModel).where(
            BusinessWorkspaceModel.organization_id == organization_id
        )
        if not include_archived:
            query = query.where(BusinessWorkspaceModel.status == "active")
        if user_id is not None:
            query = query.join(
                BusinessWorkspaceMemberModel,
                BusinessWorkspaceMemberModel.business_id == BusinessWorkspaceModel.id,
            ).where(BusinessWorkspaceMemberModel.user_id == user_id)
        async with self.async_session() as session:
            result = await session.execute(query.order_by(BusinessWorkspaceModel.id))
            return list(result.scalars().all())

    async def get_business_workspace(
        self, organization_id: int, business_id: int
    ) -> BusinessWorkspaceModel | None:
        async with self.async_session() as session:
            result = await session.execute(
                select(BusinessWorkspaceModel).where(
                    BusinessWorkspaceModel.id == business_id,
                    BusinessWorkspaceModel.organization_id == organization_id,
                )
            )
            return result.scalar_one_or_none()

    async def user_may_open_business(
        self, organization_id: int, business_id: int, user_id: int
    ) -> bool:
        async with self.async_session() as session:
            found = await session.execute(
                select(BusinessWorkspaceMemberModel.user_id).where(
                    BusinessWorkspaceMemberModel.organization_id == organization_id,
                    BusinessWorkspaceMemberModel.business_id == business_id,
                    BusinessWorkspaceMemberModel.user_id == user_id,
                )
            )
            return found.first() is not None

    async def create_business_workspace(
        self,
        organization_id: int,
        name: str,
        *,
        template_key: str | None = None,
        user_id: int | None = None,
    ) -> BusinessWorkspaceModel:
        base = slugify(name)
        async with self.async_session() as session:
            taken = set(
                (
                    await session.execute(
                        select(
                            BusinessWorkspaceModel.slug, BusinessWorkspaceModel.name
                        ).where(
                            BusinessWorkspaceModel.organization_id == organization_id
                        )
                    )
                ).all()
            )
            if any(n.lower() == name.lower() for _, n in taken):
                raise DuplicateBusinessError(name)
            slugs = {s for s, _ in taken}
            slug, n = base, 1
            while slug in slugs:
                n += 1
                slug = f"{base[:46]}-{n}"
            row = BusinessWorkspaceModel(
                organization_id=organization_id,
                name=name,
                slug=slug,
                template_key=template_key,
                created_by_user_id=user_id,
            )
            session.add(row)
            try:
                await session.flush()
            except IntegrityError as e:
                await session.rollback()
                raise DuplicateBusinessError(name) from e
            if user_id is not None:
                session.add(
                    BusinessWorkspaceMemberModel(
                        business_id=row.id,
                        user_id=user_id,
                        organization_id=organization_id,
                    )
                )
            await session.commit()
            await session.refresh(row)
            return row

    async def update_business_workspace(
        self, organization_id: int, business_id: int, **values
    ) -> BusinessWorkspaceModel | None:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(BusinessWorkspaceModel)
                    .where(
                        BusinessWorkspaceModel.id == business_id,
                        BusinessWorkspaceModel.organization_id == organization_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            for key, value in values.items():
                setattr(row, key, value)
            try:
                await session.commit()
            except IntegrityError as e:
                await session.rollback()
                raise DuplicateBusinessError(str(values.get("name", ""))) from e
            await session.refresh(row)
            return row

    async def list_business_member_ids(
        self, organization_id: int, business_id: int
    ) -> list[int]:
        async with self.async_session() as session:
            result = await session.execute(
                select(BusinessWorkspaceMemberModel.user_id).where(
                    BusinessWorkspaceMemberModel.organization_id == organization_id,
                    BusinessWorkspaceMemberModel.business_id == business_id,
                )
            )
            return sorted(result.scalars().all())

    async def set_business_members(
        self, organization_id: int, business_id: int, user_ids: Iterable[int]
    ) -> list[int]:
        """Replace the assigned members. Only members of the organization can be added."""
        wanted = set(user_ids)
        async with self.async_session() as session:
            from api.db.models import organization_users_association as members

            valid = set(
                (
                    await session.execute(
                        select(members.c.user_id).where(
                            members.c.organization_id == organization_id,
                            members.c.user_id.in_(wanted),
                        )
                    )
                )
                .scalars()
                .all()
            )
            await session.execute(
                delete(BusinessWorkspaceMemberModel).where(
                    BusinessWorkspaceMemberModel.organization_id == organization_id,
                    BusinessWorkspaceMemberModel.business_id == business_id,
                )
            )
            for uid in sorted(valid):
                session.add(
                    BusinessWorkspaceMemberModel(
                        business_id=business_id,
                        user_id=uid,
                        organization_id=organization_id,
                    )
                )
            await session.commit()
            return sorted(valid)

    async def add_business_member(
        self, organization_id: int, business_id: int, user_id: int
    ) -> None:
        async with self.async_session() as session:
            exists = await session.execute(
                select(BusinessWorkspaceMemberModel.user_id).where(
                    BusinessWorkspaceMemberModel.business_id == business_id,
                    BusinessWorkspaceMemberModel.user_id == user_id,
                )
            )
            if exists.first() is None:
                session.add(
                    BusinessWorkspaceMemberModel(
                        business_id=business_id,
                        user_id=user_id,
                        organization_id=organization_id,
                    )
                )
                await session.commit()

    async def count_business_workspaces(self, organization_id: int) -> int:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(func.count())
                    .select_from(BusinessWorkspaceModel)
                    .where(
                        BusinessWorkspaceModel.organization_id == organization_id,
                        BusinessWorkspaceModel.status == "active",
                    )
                )
            ).scalar_one()

    async def list_workspace_reconciliation(
        self, organization_id: int
    ) -> list[WorkspaceReconciliationModel]:
        async with self.async_session() as session:
            result = await session.execute(
                select(WorkspaceReconciliationModel)
                .where(WorkspaceReconciliationModel.organization_id == organization_id)
                .order_by(WorkspaceReconciliationModel.id)
            )
            return list(result.scalars().all())

    async def assign_resource_to_business(
        self,
        model,
        organization_id: int,
        resource_id: int,
        business_id: int | None,
    ) -> bool:
        """Point an agent, phone number, knowledge document or collection at a business
        (or clear it with None). The composite foreign key refuses a business that is not
        this organization's."""
        async with self.async_session() as session:
            result = await session.execute(
                update(model)
                .where(
                    model.id == resource_id, model.organization_id == organization_id
                )
                .values(business_id=business_id)
            )
            await session.commit()
            return result.rowcount > 0

    async def business_id_for_workflow_run(
        self, organization_id: int, run_id: int
    ) -> int | None:
        """The business of the agent a call ran for (None: the agent has none yet)."""
        from api.db.models import WorkflowModel, WorkflowRunModel

        async with self.async_session() as session:
            result = await session.execute(
                select(WorkflowModel.business_id)
                .join(
                    WorkflowRunModel, WorkflowRunModel.workflow_id == WorkflowModel.id
                )
                .where(
                    WorkflowRunModel.id == run_id,
                    WorkflowModel.organization_id == organization_id,
                )
            )
            return result.scalar_one_or_none()

    async def only_business_id(self, organization_id: int) -> int | None:
        """The business id when the organization has exactly one active business."""
        rows = await self.list_business_workspaces(organization_id)
        return rows[0].id if len(rows) == 1 else None

    async def workflow_business(
        self, organization_id: int, workflow_id: int
    ) -> int | None:
        from api.db.models import WorkflowModel

        async with self.async_session() as session:
            return (
                await session.execute(
                    select(WorkflowModel.business_id).where(
                        WorkflowModel.id == workflow_id,
                        WorkflowModel.organization_id == organization_id,
                    )
                )
            ).scalar_one_or_none()
