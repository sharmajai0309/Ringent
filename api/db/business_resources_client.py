"""Which agents, phone numbers and knowledge belong to which business, and the connections
view that shows it (architecture/13-business-workspaces.md).

These resources are organization-level rows with an optional ``business_id``. Nothing here
guesses: a resource with no business is reported as unassigned, and a move that would make an
agent, a number or a collection reach across two businesses is refused with the names in it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from api.db.base_client import BaseDBClient
from api.db.crm_models import KnowledgeCollectionDocumentModel, KnowledgeCollectionModel
from api.db.models import (
    CampaignModel,
    KnowledgeBaseDocumentModel,
    TelephonyConfigurationModel,
    TelephonyPhoneNumberModel,
    ToolModel,
    WorkflowDefinitionModel,
    WorkflowModel,
    WorkflowRunModel,
)
from api.db.workspace_models import BusinessWorkspaceModel

RESOURCE_MODELS = {
    "agent": WorkflowModel,
    "phone_number": TelephonyPhoneNumberModel,
    "knowledge_collection": KnowledgeCollectionModel,
    "knowledge_document": KnowledgeBaseDocumentModel,
}


def _nodes(definition: dict | None) -> list[dict]:
    return [n.get("data") or {} for n in (definition or {}).get("nodes", []) or []]


def referenced(definition: dict | None, key: str) -> set[str]:
    return {u for data in _nodes(definition) for u in (data.get(key) or [])}


class BusinessResourcesClient(BaseDBClient):
    async def _current_definition(self, session, workflow_id: int) -> dict:
        found = (
            await session.execute(
                select(WorkflowDefinitionModel.workflow_json).where(
                    WorkflowDefinitionModel.workflow_id == workflow_id,
                    WorkflowDefinitionModel.is_current.is_(True),
                )
            )
        ).scalar_one_or_none()
        return found or {}

    async def _business_names(self, session, organization_id: int) -> dict[int, str]:
        rows = await session.execute(
            select(BusinessWorkspaceModel.id, BusinessWorkspaceModel.name).where(
                BusinessWorkspaceModel.organization_id == organization_id
            )
        )
        return dict(rows.all())

    async def business_assignment_conflicts(
        self,
        organization_id: int,
        resource_type: str,
        resource_id: int,
        business_id: int,
    ) -> list[str]:
        """Plain-language reasons this resource cannot move to ``business_id`` (empty = fine)."""
        problems: list[str] = []
        async with self.async_session() as session:
            names = await self._business_names(session, organization_id)

            def other(owner: int | None) -> bool:
                return owner is not None and owner != business_id

            if resource_type == "agent":
                numbers = (
                    await session.execute(
                        select(TelephonyPhoneNumberModel).where(
                            TelephonyPhoneNumberModel.organization_id
                            == organization_id,
                            TelephonyPhoneNumberModel.inbound_workflow_id
                            == resource_id,
                        )
                    )
                ).scalars()
                for n in numbers:
                    if other(n.business_id):
                        problems.append(
                            f"The number {n.address} answers this agent but belongs to {names.get(n.business_id, 'another business')}."
                        )
                definition = await self._current_definition(session, resource_id)
                for uuid in referenced(definition, "collection_uuids"):
                    c = (
                        await session.execute(
                            select(KnowledgeCollectionModel).where(
                                KnowledgeCollectionModel.collection_uuid == uuid,
                                KnowledgeCollectionModel.organization_id
                                == organization_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if c is not None and other(c.business_id):
                        problems.append(
                            f"The agent uses the knowledge collection '{c.name}' of {names.get(c.business_id, 'another business')}."
                        )
                for uuid in referenced(definition, "document_uuids"):
                    d = (
                        await session.execute(
                            select(KnowledgeBaseDocumentModel).where(
                                KnowledgeBaseDocumentModel.document_uuid == uuid,
                                KnowledgeBaseDocumentModel.organization_id
                                == organization_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if d is not None and other(d.business_id):
                        problems.append(
                            f"The agent uses the document '{d.filename}' of {names.get(d.business_id, 'another business')}."
                        )
            elif resource_type == "phone_number":
                number = await session.get(TelephonyPhoneNumberModel, resource_id)
                if number and number.inbound_workflow_id:
                    agent = await session.get(WorkflowModel, number.inbound_workflow_id)
                    if agent and other(agent.business_id):
                        problems.append(
                            f"This number answers the agent '{agent.name}' of {names.get(agent.business_id, 'another business')}."
                        )
            elif resource_type in ("knowledge_collection", "knowledge_document"):
                if resource_type == "knowledge_collection":
                    target = await session.get(KnowledgeCollectionModel, resource_id)
                    uuid_key, uuid = (
                        "collection_uuids",
                        target.collection_uuid if target else None,
                    )
                else:
                    target = await session.get(KnowledgeBaseDocumentModel, resource_id)
                    uuid_key, uuid = (
                        "document_uuids",
                        target.document_uuid if target else None,
                    )
                if uuid:
                    agents = (
                        await session.execute(
                            select(WorkflowModel).where(
                                WorkflowModel.organization_id == organization_id,
                                WorkflowModel.archived_at.is_(None),
                            )
                        )
                    ).scalars()
                    for a in agents:
                        if other(a.business_id) and uuid in referenced(
                            await self._current_definition(session, a.id), uuid_key
                        ):
                            problems.append(
                                f"The agent '{a.name}' of {names.get(a.business_id, 'another business')} uses it."
                            )
                if resource_type == "knowledge_document":
                    in_other = (
                        await session.execute(
                            select(
                                KnowledgeCollectionModel.name,
                                KnowledgeCollectionModel.business_id,
                            )
                            .join(
                                KnowledgeCollectionDocumentModel,
                                KnowledgeCollectionDocumentModel.collection_id
                                == KnowledgeCollectionModel.id,
                            )
                            .where(
                                KnowledgeCollectionDocumentModel.document_id
                                == resource_id
                            )
                        )
                    ).all()
                    for name, owner in in_other:
                        if other(owner):
                            problems.append(
                                f"It is in the collection '{name}' of {names.get(owner, 'another business')}."
                            )
        return problems

    async def business_connections(
        self, organization_id: int, business_id: int
    ) -> dict[str, Any]:
        """Everything that belongs to one business and how it is wired, from real rows."""
        from api.db.crm_models import CrmConnectionModel

        async with self.async_session() as session:
            agents = (
                (
                    await session.execute(
                        select(WorkflowModel)
                        .where(
                            WorkflowModel.organization_id == organization_id,
                            WorkflowModel.business_id == business_id,
                            WorkflowModel.archived_at.is_(None),
                        )
                        .order_by(WorkflowModel.id)
                    )
                )
                .scalars()
                .all()
            )
            numbers = (
                (
                    await session.execute(
                        select(TelephonyPhoneNumberModel)
                        .where(
                            TelephonyPhoneNumberModel.organization_id
                            == organization_id,
                            TelephonyPhoneNumberModel.business_id == business_id,
                        )
                        .order_by(TelephonyPhoneNumberModel.id)
                    )
                )
                .scalars()
                .all()
            )
            collections = (
                (
                    await session.execute(
                        select(KnowledgeCollectionModel)
                        .where(
                            KnowledgeCollectionModel.organization_id == organization_id,
                            KnowledgeCollectionModel.business_id == business_id,
                        )
                        .order_by(KnowledgeCollectionModel.id)
                    )
                )
                .scalars()
                .all()
            )
            counts = dict(
                (
                    await session.execute(
                        select(
                            KnowledgeCollectionDocumentModel.collection_id, func.count()
                        )
                        .join(
                            KnowledgeBaseDocumentModel,
                            KnowledgeBaseDocumentModel.id
                            == KnowledgeCollectionDocumentModel.document_id,
                        )
                        .where(KnowledgeBaseDocumentModel.archived_at.is_(None))
                        .group_by(KnowledgeCollectionDocumentModel.collection_id)
                    )
                ).all()
            )
            external = (
                (
                    await session.execute(
                        select(CrmConnectionModel)
                        .where(
                            CrmConnectionModel.organization_id == organization_id,
                            CrmConnectionModel.disconnected_at.is_(None),
                        )
                        .order_by(CrmConnectionModel.id.desc())
                    )
                )
                .scalars()
                .first()
            )
            campaign_agents = set(
                (
                    await session.execute(
                        select(CampaignModel.workflow_id).where(
                            CampaignModel.organization_id == organization_id
                        )
                    )
                ).scalars()
            )
            last_runs = dict(
                (
                    await session.execute(
                        select(
                            WorkflowRunModel.workflow_id,
                            func.max(WorkflowRunModel.created_at),
                        )
                        .where(
                            WorkflowRunModel.workflow_id.in_(
                                [a.id for a in agents] or [0]
                            )
                        )
                        .group_by(WorkflowRunModel.workflow_id)
                    )
                ).all()
            )
            run_counts = dict(
                (
                    await session.execute(
                        select(WorkflowRunModel.workflow_id, func.count())
                        .where(
                            WorkflowRunModel.workflow_id.in_(
                                [a.id for a in agents] or [0]
                            )
                        )
                        .group_by(WorkflowRunModel.workflow_id)
                    )
                ).all()
            )
            agent_out = []
            for a in agents:
                definition = await self._current_definition(session, a.id)
                tool_ids = referenced(definition, "tool_uuids")
                tools = (
                    (
                        await session.execute(
                            select(ToolModel).where(
                                ToolModel.organization_id == organization_id,
                                ToolModel.tool_uuid.in_(tool_ids),
                            )
                        )
                    )
                    .scalars()
                    .all()
                    if tool_ids
                    else []
                )
                crm_ops: list[str] = []
                has_crm_tool = False
                for t in tools:
                    if t.category == "crm":
                        has_crm_tool = True
                        crm_ops += list(
                            ((t.definition or {}).get("config") or {}).get("operations")
                            or []
                        )
                coll_uuids = referenced(definition, "collection_uuids")
                doc_uuids = referenced(definition, "document_uuids")
                agent_out.append(
                    {
                        "agent": a,
                        "numbers": [
                            n for n in numbers if n.inbound_workflow_id == a.id
                        ],
                        "outbound": a.id in campaign_agents,
                        "has_crm_tool": has_crm_tool,
                        "crm_operations": sorted(set(crm_ops)),
                        "collection_uuids": coll_uuids,
                        "document_uuids": doc_uuids,
                        "last_run": last_runs.get(a.id),
                        "runs": run_counts.get(a.id, 0),
                    }
                )
            unassigned = {
                "agents": (
                    await session.execute(
                        select(func.count()).where(
                            WorkflowModel.organization_id == organization_id,
                            WorkflowModel.business_id.is_(None),
                            WorkflowModel.archived_at.is_(None),
                        )
                    )
                ).scalar_one(),
                "phone_numbers": (
                    await session.execute(
                        select(func.count()).where(
                            TelephonyPhoneNumberModel.organization_id
                            == organization_id,
                            TelephonyPhoneNumberModel.business_id.is_(None),
                        )
                    )
                ).scalar_one(),
                "knowledge_collections": (
                    await session.execute(
                        select(func.count()).where(
                            KnowledgeCollectionModel.organization_id == organization_id,
                            KnowledgeCollectionModel.business_id.is_(None),
                        )
                    )
                ).scalar_one(),
            }
            providers = dict(
                (
                    await session.execute(
                        select(
                            TelephonyConfigurationModel.id,
                            TelephonyConfigurationModel.provider,
                        ).where(
                            TelephonyConfigurationModel.organization_id
                            == organization_id
                        )
                    )
                ).all()
            )
            return {
                "agents": agent_out,
                "providers": providers,
                "numbers": numbers,
                "collections": [(c, counts.get(c.id, 0)) for c in collections],
                "external_crm": external,
                "unassigned": unassigned,
            }

    async def list_unassigned_resources(
        self, organization_id: int
    ) -> dict[str, list[tuple[int, str]]]:
        """Id and name of every resource with no business yet, to offer in the assignment dialog."""
        async with self.async_session() as session:
            agents = (
                await session.execute(
                    select(WorkflowModel.id, WorkflowModel.name).where(
                        WorkflowModel.organization_id == organization_id,
                        WorkflowModel.business_id.is_(None),
                        WorkflowModel.archived_at.is_(None),
                    )
                )
            ).all()
            numbers = (
                await session.execute(
                    select(
                        TelephonyPhoneNumberModel.id, TelephonyPhoneNumberModel.address
                    ).where(
                        TelephonyPhoneNumberModel.organization_id == organization_id,
                        TelephonyPhoneNumberModel.business_id.is_(None),
                    )
                )
            ).all()
            collections = (
                await session.execute(
                    select(
                        KnowledgeCollectionModel.id, KnowledgeCollectionModel.name
                    ).where(
                        KnowledgeCollectionModel.organization_id == organization_id,
                        KnowledgeCollectionModel.business_id.is_(None),
                    )
                )
            ).all()
            return {
                "agent": [tuple(r) for r in agents],
                "phone_number": [tuple(r) for r in numbers],
                "knowledge_collection": [tuple(r) for r in collections],
            }

    async def knowledge_outside_business(
        self, organization_id: int, definition: dict | None, business_id: int | None
    ) -> list[str]:
        """Names of knowledge collections or documents an agent definition uses that belong
        to a different business than the agent. Items with no business are not a conflict."""
        if business_id is None:
            return []
        wanted_c, wanted_d = (
            referenced(definition, "collection_uuids"),
            referenced(definition, "document_uuids"),
        )
        out: list[str] = []
        async with self.async_session() as session:
            if wanted_c:
                for c in (
                    await session.execute(
                        select(KnowledgeCollectionModel).where(
                            KnowledgeCollectionModel.organization_id == organization_id,
                            KnowledgeCollectionModel.collection_uuid.in_(wanted_c),
                        )
                    )
                ).scalars():
                    if c.business_id is not None and c.business_id != business_id:
                        out.append(c.name)
            if wanted_d:
                for d in (
                    await session.execute(
                        select(KnowledgeBaseDocumentModel).where(
                            KnowledgeBaseDocumentModel.organization_id
                            == organization_id,
                            KnowledgeBaseDocumentModel.document_uuid.in_(wanted_d),
                        )
                    )
                ).scalars():
                    if d.business_id is not None and d.business_id != business_id:
                        out.append(d.filename)
        return out

    async def business_names(self, organization_id: int) -> dict[int, str]:
        async with self.async_session() as session:
            return await self._business_names(session, organization_id)
