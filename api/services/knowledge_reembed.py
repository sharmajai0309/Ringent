"""Moving an organization's passages to another embedding model without a gap.

Every vector of a document is computed first; nothing is written until all of them exist and have the
size the column needs. The write is one transaction per document, so a failure (a provider outage, a
wrong key) leaves the old vectors exactly as they were. Search only compares vectors of its own model
and dimension, and keyword search does not use vectors, so while a migration runs a passage is found by
words either way. Switch the organization's embedding setting after ``reembed_organization`` reports no
failures; documents of the old model are simply not compared once it is switched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from api.db import db_client

COLUMN_SIZE = 1536


@dataclass
class ReembedReport:
    documents: int = 0
    passages: int = 0
    skipped: int = 0
    failed: list[int] = field(default_factory=list)


async def reembed_document(document_id: int, organization_id: int, service: Any) -> int:
    """Returns how many passages changed (0 when the document is already on this model)."""
    chunks = await db_client.get_chunks_for_document(document_id, organization_id)
    todo = [c for c in chunks if c.embedding_model != service.get_model_id()]
    if not todo:
        return 0
    texts = [c.contextualized_text or c.chunk_text for c in todo]
    vectors: list[list[float]] = []
    for i in range(0, len(texts), 64):
        vectors.extend(await service.embed_texts(texts[i : i + 64]))
    if len(vectors) != len(todo) or any(len(v) != COLUMN_SIZE for v in vectors):
        raise ValueError("The new model returned vectors the column cannot hold.")
    return await db_client.swap_chunk_embeddings(
        document_id,
        organization_id,
        {c.id: v for c, v in zip(todo, vectors)},
        service.get_model_id(),
        service.get_embedding_dimension(),
    )


async def reembed_organization(organization_id: int, service: Any) -> ReembedReport:
    report = ReembedReport()
    for document_id in await db_client.list_chunked_document_ids(organization_id):
        try:
            changed = await reembed_document(document_id, organization_id, service)
        except Exception as e:  # keep going: the other documents can still move
            logger.error(
                f"Re-embedding document {document_id} failed: {type(e).__name__}"
            )
            report.failed.append(document_id)
            continue
        report.documents += 1 if changed else 0
        report.passages += changed
        report.skipped += 0 if changed else 1
    return report
