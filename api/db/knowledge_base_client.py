"""Database client for managing knowledge base documents and chunks."""

import hashlib
import re
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
import contextlib
import os
from typing import List, Optional

from loguru import logger
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from api.db.base_client import BaseDBClient
from api.db.models import KnowledgeBaseChunkModel, KnowledgeBaseDocumentModel


class DocumentAlreadyExistsError(Exception):
    """A document with this id is already registered (by anyone)."""


class KnowledgeBaseClient(BaseDBClient):
    """Client for managing knowledge base documents and vector embeddings."""

    async def create_document(
        self,
        organization_id: int,
        created_by: int,
        filename: str,
        file_size_bytes: int,
        file_hash: str,
        mime_type: str,
        source_url: Optional[str] = None,
        custom_metadata: Optional[dict] = None,
        docling_metadata: Optional[dict] = None,
        document_uuid: Optional[str] = None,
        retrieval_mode: str = "chunked",
    ) -> KnowledgeBaseDocumentModel:
        """Create a new knowledge base document record.

        Args:
            organization_id: ID of the organization
            created_by: ID of the user uploading the document
            filename: Name of the file
            file_size_bytes: Size of the file in bytes
            file_hash: SHA-256 hash of the file
            mime_type: MIME type of the file
            source_url: Optional URL if document was fetched from web
            custom_metadata: Optional custom metadata dictionary
            docling_metadata: Optional docling processing metadata
            document_uuid: Optional UUID to use (if not provided, one will be generated)

        Returns:
            The created KnowledgeBaseDocumentModel
        """
        async with self.async_session() as session:
            document = KnowledgeBaseDocumentModel(
                organization_id=organization_id,
                created_by=created_by,
                filename=filename,
                file_size_bytes=file_size_bytes,
                file_hash=file_hash,
                mime_type=mime_type,
                source_url=source_url,
                custom_metadata=custom_metadata or {},
                docling_metadata=docling_metadata or {},
                processing_status="pending",
                total_chunks=0,
                retrieval_mode=retrieval_mode,
            )

            # Use provided UUID or let the model generate one
            if document_uuid:
                document.document_uuid = document_uuid

            session.add(document)
            try:
                await session.commit()
            except IntegrityError as error:
                await session.rollback()
                # Whoever owns the id, the caller learns only that it is taken.
                raise DocumentAlreadyExistsError(document_uuid or "") from error
            await session.refresh(document)

            logger.info(
                f"Created document '{filename}' ({document.document_uuid}) "
                f"for organization {organization_id}"
            )
            return document

    async def get_document_by_id(
        self,
        document_id: int,
    ) -> Optional[KnowledgeBaseDocumentModel]:
        """Get a document by its database ID.

        Args:
            document_id: The database ID of the document

        Returns:
            KnowledgeBaseDocumentModel if found, None otherwise
        """
        async with self.async_session() as session:
            query = select(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.id == document_id
            )

            result = await session.execute(query)
            return result.scalar_one_or_none()

    async def get_document_by_uuid(
        self,
        document_uuid: str,
        organization_id: int,
    ) -> Optional[KnowledgeBaseDocumentModel]:
        """Get a document by its UUID, scoped to organization.

        Args:
            document_uuid: The unique document UUID
            organization_id: ID of the organization

        Returns:
            KnowledgeBaseDocumentModel if found, None otherwise
        """
        async with self.async_session() as session:
            query = (
                select(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.document_uuid == document_uuid,
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active == True,
                )
                .options(selectinload(KnowledgeBaseDocumentModel.created_by_user))
            )

            result = await session.execute(query)
            return result.scalar_one_or_none()

    async def get_document_by_hash(
        self,
        file_hash: str,
        organization_id: int,
    ) -> Optional[KnowledgeBaseDocumentModel]:
        """Check if a document with the same hash already exists.

        Returns the first matching document if multiple exist (can happen with duplicates).

        Args:
            file_hash: SHA-256 hash of the file
            organization_id: ID of the organization

        Returns:
            KnowledgeBaseDocumentModel if found, None otherwise
        """
        async with self.async_session() as session:
            query = (
                select(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.file_hash == file_hash,
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active == True,
                )
                .order_by(KnowledgeBaseDocumentModel.created_at.asc())
                .limit(1)
            )

            result = await session.execute(query)
            return result.scalars().first()

    async def get_documents_for_organization(
        self,
        organization_id: int,
        processing_status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[KnowledgeBaseDocumentModel]:
        """Get all documents for an organization.

        Args:
            organization_id: ID of the organization
            processing_status: Optional filter by status
            limit: Maximum number of documents to return
            offset: Number of documents to skip

        Returns:
            List of KnowledgeBaseDocumentModel instances
        """
        async with self.async_session() as session:
            query = select(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.organization_id == organization_id,
                KnowledgeBaseDocumentModel.is_active == True,
            )

            if processing_status:
                query = query.where(
                    KnowledgeBaseDocumentModel.processing_status == processing_status
                )

            query = (
                query.order_by(KnowledgeBaseDocumentModel.created_at.desc())
                .limit(limit)
                .offset(offset)
            )

            result = await session.execute(query)
            return list(result.scalars().all())

    async def update_document_metadata(
        self,
        document_id: int,
        file_size_bytes: Optional[int] = None,
        file_hash: Optional[str] = None,
        mime_type: Optional[str] = None,
    ) -> Optional[KnowledgeBaseDocumentModel]:
        """Update document file metadata.

        Args:
            document_id: ID of the document
            file_size_bytes: Optional file size in bytes
            file_hash: Optional SHA-256 hash of the file
            mime_type: Optional MIME type

        Returns:
            Updated KnowledgeBaseDocumentModel
        """
        async with self.async_session() as session:
            query = select(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.id == document_id
            )
            result = await session.execute(query)
            document = result.scalar_one_or_none()

            if not document:
                return None

            if file_size_bytes is not None:
                document.file_size_bytes = file_size_bytes
            if file_hash is not None:
                document.file_hash = file_hash
            if mime_type is not None:
                document.mime_type = mime_type

            await session.commit()
            await session.refresh(document)

            logger.info(f"Updated document {document_id} metadata")
            return document

    async def update_document_status(
        self,
        document_id: int,
        status: str,
        error_message: Optional[str] = None,
        total_chunks: Optional[int] = None,
        docling_metadata: Optional[dict] = None,
    ) -> Optional[KnowledgeBaseDocumentModel]:
        """Update document processing status.

        Args:
            document_id: ID of the document
            status: New status (pending, processing, completed, failed)
            error_message: Optional error message if status is failed
            total_chunks: Optional total number of chunks
            docling_metadata: Optional docling metadata

        Returns:
            Updated KnowledgeBaseDocumentModel
        """
        async with self.async_session() as session:
            query = select(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.id == document_id
            )
            result = await session.execute(query)
            document = result.scalar_one_or_none()

            if not document:
                return None

            document.processing_status = status
            if error_message:
                document.processing_error = error_message
            if total_chunks is not None:
                document.total_chunks = total_chunks
            if docling_metadata:
                document.docling_metadata = docling_metadata

            await session.commit()
            await session.refresh(document)

            logger.info(f"Updated document {document_id} status to {status}")
            return document

    async def create_chunks_batch(
        self,
        chunks: List[KnowledgeBaseChunkModel],
    ) -> List[KnowledgeBaseChunkModel]:
        """Create multiple chunks in a batch.

        Args:
            chunks: List of KnowledgeBaseChunkModel instances

        Returns:
            List of created chunks with IDs
        """
        async with self.async_session() as session:
            session.add_all(chunks)
            await session.commit()

            for chunk in chunks:
                await session.refresh(chunk)

            logger.info(f"Created {len(chunks)} chunks")
            return chunks

    async def replace_chunks_for_document(
        self,
        document_id: int,
        organization_id: int,
        chunks: List[KnowledgeBaseChunkModel],
    ) -> List[KnowledgeBaseChunkModel]:
        """Replace all chunks for a document with a new precomputed batch."""
        async with self.async_session() as session:
            await session.execute(
                delete(KnowledgeBaseChunkModel).where(
                    KnowledgeBaseChunkModel.document_id == document_id,
                    KnowledgeBaseChunkModel.organization_id == organization_id,
                )
            )
            session.add_all(chunks)
            await session.commit()

            for chunk in chunks:
                await session.refresh(chunk)

            logger.info(
                f"Replaced chunks for document {document_id}: {len(chunks)} chunks"
            )
            return chunks

    async def get_model_picked_chunks(
        self, organization_id: int, document_uuids: Optional[List[str]]
    ) -> List[KnowledgeBaseChunkModel]:
        """Live passages with their document loaded, for picking without a vector search."""
        if document_uuids is not None and not document_uuids:
            return []
        conditions = [
            KnowledgeBaseChunkModel.organization_id == organization_id,
            KnowledgeBaseDocumentModel.organization_id == organization_id,
            KnowledgeBaseDocumentModel.is_active.is_(True),
            KnowledgeBaseDocumentModel.security_status != "quarantined",
        ]
        if document_uuids is not None:
            conditions.append(
                KnowledgeBaseDocumentModel.document_uuid.in_(document_uuids)
            )
        async with self.async_session() as session:
            result = await session.execute(
                select(KnowledgeBaseChunkModel)
                .join(KnowledgeBaseDocumentModel)
                .options(selectinload(KnowledgeBaseChunkModel.document))
                .where(*conditions)
                .order_by(
                    KnowledgeBaseChunkModel.document_id,
                    KnowledgeBaseChunkModel.chunk_index,
                )
            )
            return list(result.scalars().all())

    async def get_chunks_for_document(
        self,
        document_id: int,
        organization_id: int,
    ) -> List[KnowledgeBaseChunkModel]:
        """Get all chunks for a document.

        Args:
            document_id: ID of the document
            organization_id: ID of the organization (for authorization)

        Returns:
            List of KnowledgeBaseChunkModel instances
        """
        async with self.async_session() as session:
            query = (
                select(KnowledgeBaseChunkModel)
                .where(
                    KnowledgeBaseChunkModel.document_id == document_id,
                    KnowledgeBaseChunkModel.organization_id == organization_id,
                )
                .order_by(KnowledgeBaseChunkModel.chunk_index)
            )

            result = await session.execute(query)
            return list(result.scalars().all())

    # A document is served unless it is held for review (see api/services/knowledge_security).
    _SERVED = "d.security_status <> 'quarantined'"

    async def search_similar_chunks(
        self,
        query_embedding: List[float],
        organization_id: int,
        limit: int = 5,
        document_ids: Optional[List[int]] = None,
        document_uuids: Optional[List[str]] = None,
        embedding_model: Optional[str] = None,
        embedding_dimension: Optional[int] = None,
    ) -> List[dict]:
        """Nearest chunks by cosine similarity, inside one organization.

        ``None`` for ``document_ids`` / ``document_uuids`` means every document of the organization
        (the owner's own search); an empty list means none, and returns nothing. The organization
        is checked on the chunk and on its document. No similarity threshold is applied here: the
        caller decides what counts as relevant (api/services/knowledge_retrieval.py).

        An approximate vector index filters after it scans, so it can return fewer rows than asked
        for. When that happens the query is repeated as an exact scan of the organization's own
        chunks, so a short answer never comes from the index.
        """
        if (document_ids is not None and not document_ids) or (
            document_uuids is not None and not document_uuids
        ):
            return []
        async with self.async_session() as session:
            connection = await session.connection()
            raw_connection = await connection.get_raw_connection()
            driver = raw_connection.driver_connection

            where = [
                "c.organization_id = $2",
                "d.organization_id = $2",
                "d.is_active = true",
                self._SERVED,
            ]
            params: list = [None, organization_id, limit]
            index = 4
            if document_ids is not None:
                marks = ", ".join(f"${index + i}" for i in range(len(document_ids)))
                where.append(f"c.document_id IN ({marks})")
                params.extend(document_ids)
                index += len(document_ids)
            if document_uuids is not None:
                marks = ", ".join(f"${index + i}" for i in range(len(document_uuids)))
                where.append(f"d.document_uuid IN ({marks})")
                params.extend(document_uuids)
                index += len(document_uuids)
            if embedding_model:
                where.append(f"c.embedding_model = ${index}")
                params.append(embedding_model)
                index += 1
            if embedding_dimension:
                where.append(f"c.embedding_dimension = ${index}")
                params.append(embedding_dimension)
                index += 1
            where.append("c.embedding IS NOT NULL")
            sql = f"""
                SELECT c.id AS chunk_id, c.id, c.document_id, c.chunk_text, c.contextualized_text,
                       c.chunk_metadata, c.chunk_index, c.embedding_model,
                       d.filename, d.document_uuid, d.updated_at AS document_version,
                       1 - (c.embedding <=> $1::vector) AS similarity
                FROM knowledge_base_chunks c
                JOIN knowledge_base_documents d ON c.document_id = d.id
                WHERE {" AND ".join(where)}
                ORDER BY c.embedding <=> $1::vector
                LIMIT $3
            """
            params[0] = "[" + ",".join(map(str, query_embedding)) + "]"
            # set_config(..., true) lasts only for the current transaction, and this raw connection has none
            # of its own: without one every setting below was dropped before the search ran.
            transaction = (
                contextlib.nullcontext()
                if driver.is_in_transaction()
                else driver.transaction()
            )
            async with transaction:
                # If the planner does use the approximate index, keep scanning until enough rows pass the
                # filter. Measured (scripts/rag_eval/bench_dense_modes.py): the planner mostly scans the
                # tenant's own rows exactly, and probes/iterative settings change neither speed nor recall.
                await driver.execute(
                    "SELECT set_config('ivfflat.iterative_scan', 'relaxed_order', true)"
                )
                # A small organization is always searched exactly. The ivfflat index is only as good as the
                # centroids it was built from: built on an empty or different table (a fresh deployment, a
                # restore) it returns enough rows but not the nearest ones, and nothing notices. Measured
                # 2026-11-05 on the labelled corpus with a stale index: recall@4 fell from 0.93 to 0.65 (Hindi
                # 1.00 to 0.20); exact search of a tenant up to a few thousand passages costs 5-36 ms.
                own = await driver.fetchval(
                    "SELECT count(*) FROM knowledge_base_chunks c WHERE c.organization_id = $1 "
                    "AND c.embedding IS NOT NULL",
                    organization_id,
                )
                if own <= self.EXACT_SEARCH_MAX_CHUNKS:
                    await driver.execute(
                        "SELECT set_config('enable_indexscan', 'off', true)"
                    )
                rows = await driver.fetch(sql, *params)
                if len(rows) < limit and own > self.EXACT_SEARCH_MAX_CHUNKS:
                    # Could the organization have more to give? Then do not trust the index.
                    available = await driver.fetchval(
                        "SELECT count(*) FROM knowledge_base_chunks c JOIN knowledge_base_documents d "
                        "ON c.document_id = d.id WHERE c.organization_id = $1 AND d.is_active "
                        "AND c.embedding IS NOT NULL",
                        organization_id,
                    )
                    if (
                        available > len(rows)
                        and available <= self.EXACT_FALLBACK_MAX_CHUNKS
                    ):
                        await driver.execute(
                            "SELECT set_config('enable_indexscan', 'off', true)"
                        )
                        rows = await driver.fetch(sql, *params)
                        logger.info(
                            "Vector search under-filled; repeated as an exact scan"
                        )
            return [dict(row) for row in rows]

    # An exact scan reads every chunk of the organization: fine up to about this many.
    EXACT_FALLBACK_MAX_CHUNKS = 50_000
    # Below this an organization is never searched through the approximate index (see search_similar_chunks).
    EXACT_SEARCH_MAX_CHUNKS = int(os.getenv("KB_EXACT_SEARCH_MAX_CHUNKS", "20000"))

    async def search_chunks_keyword(
        self,
        terms: List[str],
        organization_id: int,
        limit: int = 20,
        document_uuids: Optional[List[str]] = None,
    ) -> List[dict]:
        """Chunks that contain any of ``terms`` (words and numbers), best match first.

        Uses the stored ``search_vector``. Terms are passed as data and turned into a query with
        ``to_tsquery`` after being reduced to letters and digits, so a caller's words cannot
        become query syntax. Same organization and served-document rules as the vector search.
        """
        clean = []
        for term in terms:
            for word in re.findall(r"\w+", term.lower()):
                if len(word) > 1 and word not in clean:
                    clean.append(word)
        if not clean or (document_uuids is not None and not document_uuids):
            return []
        clean = clean[:40]
        async with self.async_session() as session:
            connection = await session.connection()
            driver = (await connection.get_raw_connection()).driver_connection
            scope = [
                "c.organization_id = $2",
                "d.organization_id = $2",
                "d.is_active = true",
                self._SERVED,
            ]
            base_params: list = [None, organization_id, limit]
            if document_uuids is not None:
                marks = ", ".join(f"${4 + i}" for i in range(len(document_uuids)))
                scope.append(f"d.document_uuid IN ({marks})")
                base_params.extend(document_uuids)

            async def run(query: str) -> list[dict]:
                rows = await driver.fetch(
                    f"""
                    SELECT c.id AS chunk_id, c.id, c.document_id, c.chunk_text, c.contextualized_text,
                           c.chunk_metadata, c.chunk_index, c.embedding_model,
                           d.filename, d.document_uuid, d.updated_at AS document_version,
                           ts_rank(c.search_vector, to_tsquery('simple', $1)) AS keyword_rank
                    FROM knowledge_base_chunks c
                    JOIN knowledge_base_documents d ON c.document_id = d.id
                    WHERE {" AND ".join(scope)} AND c.search_vector @@ to_tsquery('simple', $1)
                    ORDER BY keyword_rank DESC, c.id
                    LIMIT $3
                    """,
                    query,
                    *base_params[1:],
                )
                return [dict(row) for row in rows]

            # Passages holding every one of the first few words first: measured about 3x cheaper than
            # the any-word query on 20,000 passages, and usually the exact answer. Only when they are few
            # does the wider any-word query run.
            found: list[dict] = []
            if len(clean) >= 2:
                found = await run(" & ".join(clean[:4]))
            if len(found) < min(limit, self.KEYWORD_STRICT_ENOUGH):
                seen = {r["chunk_id"] for r in found}
                found += [
                    r for r in await run(" | ".join(clean)) if r["chunk_id"] not in seen
                ]
            return found[:limit]

    # A passage that holds all the words is the exact-term rescue this search exists for; the dense
    # search supplies the near matches, so the wider any-word query runs only when none does.
    KEYWORD_STRICT_ENOUGH = 1

    async def list_chunked_document_ids(self, organization_id: int) -> List[int]:
        """Active documents of the organization that have passages (for re-embedding)."""
        async with self.async_session() as session:
            rows = await session.execute(
                select(KnowledgeBaseDocumentModel.id)
                .where(
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active.is_(True),
                    KnowledgeBaseDocumentModel.total_chunks > 0,
                )
                .order_by(KnowledgeBaseDocumentModel.id)
            )
            return [r[0] for r in rows.all()]

    async def swap_chunk_embeddings(
        self,
        document_id: int,
        organization_id: int,
        vectors: dict[int, List[float]],
        model_id: str,
        dimension: int,
    ) -> int:
        """Gives a document's passages their new vectors and model in one transaction, so a reader
        sees the old set or the new set of a document, never a mixture."""
        async with self.async_session() as session:
            changed = 0
            for chunk_id, vector in vectors.items():
                result = await session.execute(
                    update(KnowledgeBaseChunkModel)
                    .where(
                        KnowledgeBaseChunkModel.id == chunk_id,
                        KnowledgeBaseChunkModel.document_id == document_id,
                        KnowledgeBaseChunkModel.organization_id == organization_id,
                    )
                    .values(
                        embedding=vector,
                        embedding_model=model_id,
                        embedding_dimension=dimension,
                    )
                )
                changed += result.rowcount or 0
            await session.commit()
            return changed

    async def set_document_security(
        self,
        document_id: int,
        organization_id: int,
        status: str,
        flags: Optional[list] = None,
    ) -> None:
        async with self.async_session() as session:
            await session.execute(
                update(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.id == document_id,
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                )
                .values(
                    security_status=status,
                    security_flags=flags or [],
                    scanned_at=datetime.now(UTC),
                )
            )
            await session.commit()

    async def update_document_full_text(
        self,
        document_id: int,
        full_text: str,
    ) -> None:
        """Store full document text for full_document retrieval mode.

        Args:
            document_id: ID of the document
            full_text: The full extracted text content
        """
        async with self.async_session() as session:
            query = select(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.id == document_id
            )
            result = await session.execute(query)
            document = result.scalar_one_or_none()
            if document:
                document.full_text = full_text
                await session.commit()
                logger.info(
                    f"Stored full text for document {document_id} ({len(full_text)} chars)"
                )

    async def get_full_text_documents(
        self,
        organization_id: int,
        document_uuids: List[str],
    ) -> List[KnowledgeBaseDocumentModel]:
        """Get full_document mode documents by their UUIDs.

        Args:
            organization_id: Organization ID for scoping
            document_uuids: List of document UUIDs to fetch

        Returns:
            List of documents with retrieval_mode='full_document' and full_text set

        Filters on ``full_text`` rather than ``processing_status``: processing
        only overwrites ``full_text`` on success, so a document being
        re-indexed after an edit (or whose re-index failed) keeps serving its
        last good text instead of dropping out of retrieval.
        """
        async with self.async_session() as session:
            query = select(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.organization_id == organization_id,
                KnowledgeBaseDocumentModel.document_uuid.in_(document_uuids),
                KnowledgeBaseDocumentModel.retrieval_mode == "full_document",
                KnowledgeBaseDocumentModel.is_active == True,
                KnowledgeBaseDocumentModel.security_status != "quarantined",
                KnowledgeBaseDocumentModel.full_text.is_not(None),
            )
            result = await session.execute(query)
            return list(result.scalars().all())

    async def claim_document_for_content_update(
        self,
        document_uuid: str,
        organization_id: int,
        expected_file_hash: str,
        file_hash: str,
        file_size_bytes: int,
    ) -> KnowledgeBaseDocumentModel | None:
        """Atomically mark an idle document ``pending`` for new content.

        Matches only while the document is still at ``expected_file_hash`` and
        no processing job is queued or running, so two concurrent saves cannot
        both win and a save cannot race a job still reading the old file.
        Returns None when that guard fails.
        """
        async with self.async_session() as session:
            result = await session.execute(
                update(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.document_uuid == document_uuid,
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active == True,
                    KnowledgeBaseDocumentModel.file_hash == expected_file_hash,
                    KnowledgeBaseDocumentModel.processing_status.not_in(
                        ("pending", "processing")
                    ),
                )
                .values(
                    processing_status="pending",
                    processing_error=None,
                    file_hash=file_hash,
                    file_size_bytes=file_size_bytes,
                )
                .returning(KnowledgeBaseDocumentModel)
                .execution_options(synchronize_session=False)
            )
            document = result.scalar_one_or_none()
            await session.commit()
            if document is not None:
                await session.refresh(document)
            return document

    async def restore_document_after_failed_content_update(
        self,
        document_id: int,
        organization_id: int,
        processing_status: str,
        processing_error: str | None,
        file_hash: str,
        file_size_bytes: int | None,
    ) -> None:
        """Undo ``claim_document_for_content_update`` when the new file never
        reached storage, putting back the pre-claim status and file metadata."""
        async with self.async_session() as session:
            await session.execute(
                update(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.id == document_id,
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                )
                .values(
                    processing_status=processing_status,
                    processing_error=processing_error,
                    file_hash=file_hash,
                    file_size_bytes=file_size_bytes,
                )
            )
            await session.commit()

    async def delete_document(
        self,
        document_uuid: str,
        organization_id: int,
    ) -> bool:
        """Take a document out of use. Its file and passages stay for the restore window.

        Retrieval only reads active documents, so agents stop using it at once. The daily
        cleanup removes it after ``DELETED_DOCUMENT_RETENTION_DAYS``.

        Returns:
            True if document was deleted, False if not found
        """
        async with self.async_session() as session:
            result = await session.execute(
                update(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.document_uuid == document_uuid,
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active == True,
                )
                .values(is_active=False, archived_at=datetime.now(UTC))
            )
            await session.commit()
            return result.rowcount > 0

    async def restore_document(
        self, document_uuid: str, organization_id: int
    ) -> tuple[KnowledgeBaseDocumentModel | None, str | None]:
        """Bring a deleted document back. Returns it, or the name of the live copy of the
        same content that stops it (duplicates stay refused, as at upload)."""
        async with self.async_session() as session:
            document = (
                await session.execute(
                    select(KnowledgeBaseDocumentModel)
                    .where(
                        KnowledgeBaseDocumentModel.document_uuid == document_uuid,
                        KnowledgeBaseDocumentModel.organization_id == organization_id,
                        KnowledgeBaseDocumentModel.is_active == False,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if document is None:
                return None, None
            if document.file_hash:
                copy = (
                    await session.execute(
                        select(KnowledgeBaseDocumentModel.filename).where(
                            KnowledgeBaseDocumentModel.organization_id
                            == organization_id,
                            KnowledgeBaseDocumentModel.file_hash == document.file_hash,
                            KnowledgeBaseDocumentModel.is_active == True,
                            KnowledgeBaseDocumentModel.processing_status != "failed",
                        )
                    )
                ).first()
                if copy:
                    return None, copy[0]
            document.is_active = True
            document.archived_at = None
            metadata = dict(document.custom_metadata or {})
            metadata.pop("purge_error", None)
            document.custom_metadata = metadata
            await session.commit()
            await session.refresh(document)
            return document, None

    async def list_deleted_documents(
        self, organization_id: int, limit: int = 100
    ) -> List[KnowledgeBaseDocumentModel]:
        async with self.async_session() as session:
            result = await session.execute(
                select(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active == False,
                )
                .order_by(KnowledgeBaseDocumentModel.archived_at.desc())
                .limit(limit)
            )
            return list(result.scalars().all())

    @staticmethod
    def _deleted_before(cutoff: datetime):
        # Documents deleted before archived_at was set have only updated_at.
        return (
            KnowledgeBaseDocumentModel.is_active == False,
            func.coalesce(
                KnowledgeBaseDocumentModel.archived_at,
                KnowledgeBaseDocumentModel.updated_at,
            )
            < cutoff,
        )

    async def list_expired_deleted_document_ids(
        self, cutoff: datetime, limit: int = 100
    ) -> list[int]:
        async with self.async_session() as session:
            result = await session.execute(
                select(KnowledgeBaseDocumentModel.id)
                .where(*self._deleted_before(cutoff))
                .limit(limit)
            )
            return list(result.scalars().all())

    async def purge_document(
        self,
        document_id: int,
        cutoff: datetime,
        delete_file: Callable[[str], Awaitable[bool]],
    ) -> int:
        """Remove a deleted document for good. Returns how many were removed (0 or 1).

        The row is locked and re-checked, so a restore cannot slip in. The file goes
        first: if that fails the row stays, carrying the reason, and the next run tries
        again. Passages go with the row (foreign key).
        """
        async with self.async_session() as session:
            document = (
                await session.execute(
                    select(KnowledgeBaseDocumentModel)
                    .where(
                        KnowledgeBaseDocumentModel.id == document_id,
                        *self._deleted_before(cutoff),
                    )
                    .with_for_update(skip_locked=True)
                )
            ).scalar_one_or_none()
            if document is None:
                return 0
            s3_key = (document.custom_metadata or {}).get("s3_key")
            try:
                file_gone = not s3_key or await delete_file(s3_key)
                failure = None if file_gone else "storage refused the delete"
            except Exception as error:  # noqa: BLE001 - recorded on the row and retried
                failure = type(error).__name__
            if failure:
                logger.error(
                    "Deleted document {} kept: its file could not be removed ({})",
                    document_id,
                    failure,
                )
                document.custom_metadata = {
                    **(document.custom_metadata or {}),
                    "purge_error": failure,
                }
                await session.commit()
                return 0
            await session.delete(document)
            await session.commit()
            return 1

    async def claim_document_for_processing(self, document_id: int) -> bool:
        """Only one job works on a queued document, and never on a deleted one."""
        async with self.async_session() as session:
            result = await session.execute(
                update(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.id == document_id,
                    KnowledgeBaseDocumentModel.is_active == True,
                    KnowledgeBaseDocumentModel.processing_status == "pending",
                )
                .values(processing_status="processing")
            )
            await session.commit()
            return result.rowcount > 0

    async def claim_document_for_reprocessing(
        self, document_uuid: str, organization_id: int
    ) -> KnowledgeBaseDocumentModel | None:
        """Put a failed document back in the queue. Two clicks cannot both win."""
        async with self.async_session() as session:
            result = await session.execute(
                update(KnowledgeBaseDocumentModel)
                .where(
                    KnowledgeBaseDocumentModel.document_uuid == document_uuid,
                    KnowledgeBaseDocumentModel.organization_id == organization_id,
                    KnowledgeBaseDocumentModel.is_active == True,
                    KnowledgeBaseDocumentModel.processing_status == "failed",
                )
                .values(processing_status="pending", processing_error=None)
                .returning(KnowledgeBaseDocumentModel)
                .execution_options(synchronize_session=False)
            )
            document = result.scalar_one_or_none()
            await session.commit()
            if document is not None:
                await session.refresh(document)
            return document

    async def fail_stuck_documents(
        self,
        *,
        processing_before: datetime,
        pending_before: datetime,
        error_message: str,
    ) -> int:
        """Mark documents whose job was lost as failed, so they can be retried."""
        model = KnowledgeBaseDocumentModel
        async with self.async_session() as session:
            result = await session.execute(
                update(model)
                .where(
                    model.is_active == True,
                    or_(
                        (model.processing_status == "processing")
                        & (model.updated_at < processing_before),
                        (model.processing_status == "pending")
                        & (model.updated_at < pending_before),
                    ),
                )
                .values(processing_status="failed", processing_error=error_message)
            )
            await session.commit()
            return result.rowcount

    async def get_document_owners(
        self, document_uuids: Iterable[str]
    ) -> dict[str, int]:
        """document_uuid to organization id, across organizations and deleted documents."""
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    KnowledgeBaseDocumentModel.document_uuid,
                    KnowledgeBaseDocumentModel.organization_id,
                ).where(
                    KnowledgeBaseDocumentModel.document_uuid.in_(list(document_uuids))
                )
            )
            return {uuid: org for uuid, org in result.all()}

    @staticmethod
    def compute_file_hash(file_path: str) -> str:
        """Compute SHA-256 hash of a file.

        Args:
            file_path: Path to the file

        Returns:
            SHA-256 hash as hex string
        """
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()

    @staticmethod
    def get_mime_type(file_path: str) -> str:
        """Get MIME type based on file extension.

        Args:
            file_path: Path to the file

        Returns:
            MIME type string
        """
        extension = Path(file_path).suffix.lower()
        mime_types = {
            ".pdf": "application/pdf",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".doc": "application/msword",
            ".txt": "text/plain",
            ".json": "application/json",
            ".html": "text/html",
            ".md": "text/markdown",
        }
        return mime_types.get(extension, "application/octet-stream")
