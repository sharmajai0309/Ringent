"""Knowledge collections: named groups of an organization's documents."""

from __future__ import annotations

from typing import Iterable

from sqlalchemy import delete, func, select

from api.db.base_client import BaseDBClient
from api.db.crm_models import KnowledgeCollectionDocumentModel, KnowledgeCollectionModel
from api.db.models import KnowledgeBaseDocumentModel


class KnowledgeCollectionClient(BaseDBClient):
    async def list_knowledge_collections(
        self, organization_id: int
    ) -> list[tuple[KnowledgeCollectionModel, list[str]]]:
        """Each collection with the UUIDs of its live documents."""
        async with self.async_session() as session:
            collections = list(
                (
                    await session.execute(
                        select(KnowledgeCollectionModel)
                        .where(
                            KnowledgeCollectionModel.organization_id == organization_id
                        )
                        .order_by(KnowledgeCollectionModel.name)
                    )
                ).scalars()
            )
            members = await session.execute(
                select(
                    KnowledgeCollectionDocumentModel.collection_id,
                    KnowledgeBaseDocumentModel.document_uuid,
                )
                .join(
                    KnowledgeBaseDocumentModel,
                    KnowledgeBaseDocumentModel.id
                    == KnowledgeCollectionDocumentModel.document_id,
                )
                .where(
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active.is_(True),
                )
            )
            by_collection: dict[int, list[str]] = {}
            for collection_id, document_uuid in members.all():
                by_collection.setdefault(collection_id, []).append(document_uuid)
            return [(c, by_collection.get(c.id, [])) for c in collections]

    async def get_knowledge_collection(
        self, organization_id: int, collection_uuid: str
    ) -> KnowledgeCollectionModel | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(KnowledgeCollectionModel).where(
                        KnowledgeCollectionModel.organization_id == organization_id,
                        KnowledgeCollectionModel.collection_uuid == collection_uuid,
                    )
                )
            ).scalar_one_or_none()

    async def set_knowledge_collection_documents(
        self, organization_id: int, collection_id: int, document_uuids: Iterable[str]
    ) -> list[str]:
        """Replaces the collection's documents with these, keeping only the
        organization's own live documents. Returns the UUIDs kept."""
        uuids = list(dict.fromkeys(document_uuids))
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(
                        KnowledgeBaseDocumentModel.id,
                        KnowledgeBaseDocumentModel.document_uuid,
                    ).where(
                        KnowledgeBaseDocumentModel.organization_id == organization_id,
                        KnowledgeBaseDocumentModel.document_uuid.in_(uuids),
                        KnowledgeBaseDocumentModel.is_active.is_(True),
                    )
                )
            ).all()
            await session.execute(
                delete(KnowledgeCollectionDocumentModel).where(
                    KnowledgeCollectionDocumentModel.collection_id == collection_id
                )
            )
            session.add_all(
                KnowledgeCollectionDocumentModel(
                    collection_id=collection_id, document_id=doc_id
                )
                for doc_id, _ in rows
            )
            await session.commit()
            return [u for _, u in rows]

    async def document_uuids_for_collections(
        self, organization_id: int, collection_uuids: Iterable[str]
    ) -> dict[str, list[str]]:
        """collection UUID -> its live document UUIDs, for this organization only. A UUID
        of another organization's collection resolves to nothing."""
        uuids = list(set(collection_uuids))
        if not uuids:
            return {}
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    KnowledgeCollectionModel.collection_uuid,
                    KnowledgeBaseDocumentModel.document_uuid,
                )
                .join(
                    KnowledgeCollectionDocumentModel,
                    KnowledgeCollectionDocumentModel.collection_id
                    == KnowledgeCollectionModel.id,
                )
                .join(
                    KnowledgeBaseDocumentModel,
                    KnowledgeBaseDocumentModel.id
                    == KnowledgeCollectionDocumentModel.document_id,
                )
                .where(
                    KnowledgeCollectionModel.organization_id == organization_id,
                    KnowledgeCollectionModel.collection_uuid.in_(uuids),
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active.is_(True),
                )
                .order_by(KnowledgeBaseDocumentModel.id)
            )
            out: dict[str, list[str]] = {}
            for collection_uuid, document_uuid in result.all():
                out.setdefault(collection_uuid, []).append(document_uuid)
            return out

    async def get_collection_owners(
        self, collection_uuids: Iterable[str]
    ) -> dict[str, int]:
        uuids = list(set(collection_uuids))
        if not uuids:
            return {}
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    KnowledgeCollectionModel.collection_uuid,
                    KnowledgeCollectionModel.organization_id,
                ).where(KnowledgeCollectionModel.collection_uuid.in_(uuids))
            )
            return dict(result.all())

    async def count_knowledge_collections(self, organization_id: int) -> int:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(func.count())
                    .select_from(KnowledgeCollectionModel)
                    .where(KnowledgeCollectionModel.organization_id == organization_id)
                )
            ).scalar_one()
