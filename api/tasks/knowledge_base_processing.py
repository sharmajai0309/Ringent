"""ARQ background task for processing knowledge base documents.

Downloads the file from storage, converts and chunks it locally with Docling
(api.services.document_processing), embeds the chunks with the organization's
embedding provider, and stores them.
"""

import asyncio
import os
import tempfile

import openai
from loguru import logger

from api.db import db_client
from api.db.models import KnowledgeBaseChunkModel
from api.services.document_processing import (
    DocumentProcessingError,
    process_document,
)
from api.services.gen_ai import build_embedding_service
from api.services.knowledge_security import metrics as kb_metrics
from api.services.knowledge_security.ingestion_guard import (
    IngestionRejected,
    check_extracted_text,
    scan_for_malware,
    validate_upload,
)
from api.services.knowledge_security.injection_scan import scan_text
from api.services.security import audit
from api.services.storage import storage_fs, storage_key_belongs_to_org
from api.services.workflow.tools.knowledge_base import MODEL_PICKED_CHUNKS

MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024
EMBEDDING_BATCH_SIZE = 64


async def _embed_texts_in_batches(
    embedding_service,
    texts: list[str],
    batch_size: int = EMBEDDING_BATCH_SIZE,
) -> list[list[float]]:
    """Generate embeddings in bounded batches for provider stability."""
    embeddings: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        logger.info(
            f"Generating embedding batch {start // batch_size + 1} ({len(batch)} texts)"
        )
        embeddings.extend(await embedding_service.embed_texts(batch))
    return embeddings


async def extract_knowledge_text(_ctx, data: bytes, filename: str) -> dict:
    """Read a PDF, Word or other document for the upload editor; nothing is stored."""
    from api.services.knowledge_base_text import read_document_text

    try:
        return {"text": await read_document_text(data, filename)}
    except DocumentProcessingError as e:
        return {"error": str(e)}


def _error_for_owner(error: Exception) -> str:
    """A provider's raw error names its billing pages and keys: not for customers."""
    if isinstance(error, openai.OpenAIError):
        logger.error(f"Embeddings provider failed: {error}")
        return (
            "Chunked search could not be set up right now. Try again later, or "
            "upload this file as a Full Document."
        )
    return str(error)


async def process_knowledge_base_document(
    ctx,
    document_id: int,
    s3_key: str,
    organization_id: int,
    created_by_provider_id: str,
    max_tokens: int = 128,
    retrieval_mode: str = "chunked",
):
    """Process a knowledge base document: download, convert/chunk with Docling, embed, store.

    Args:
        ctx: ARQ context
        document_id: Database ID of the document
        s3_key: S3 key where the file is stored
        organization_id: Organization ID
        created_by_provider_id: Uploading user's provider ID
        max_tokens: Maximum number of tokens per chunk (default: 128)
        retrieval_mode: "chunked" for vector search or "full_document" for full text
    """
    logger.info(
        f"Processing knowledge base document: document_id={document_id}, "
        f"s3_key={s3_key}, org={organization_id}, mode={retrieval_mode}"
    )

    temp_file_path = None

    try:
        if not await db_client.claim_document_for_processing(document_id):
            logger.info(f"Document {document_id} is not queued (repeat job or deleted)")
            return

        if not storage_key_belongs_to_org(s3_key, "knowledge_base", organization_id):
            raise ValueError("Document file does not belong to this organization")
        # The job's organization must be the document's own. The enqueue sites are trusted today;
        # this keeps one bad job from writing chunks under another organization.
        owner_check = await db_client.get_document_by_id(document_id)
        if owner_check is None or owner_check.organization_id != organization_id:
            kb_metrics.record("worker_org_mismatch")
            logger.error(
                f"Refusing document {document_id}: job organization does not match the document"
            )
            await db_client.update_document_status(
                document_id,
                "failed",
                error_message="This document could not be processed.",
            )
            return

        filename = s3_key.split("/")[-1]
        file_extension = os.path.splitext(filename)[1] or ".bin"

        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=file_extension)
        temp_file_path = temp_file.name
        temp_file.close()

        logger.info(f"Downloading file from S3: {s3_key}")
        download_success = await storage_fs.adownload_file(s3_key, temp_file_path)
        if not download_success:
            raise Exception(f"Failed to download file from S3: {s3_key}")
        if not os.path.exists(temp_file_path):
            raise FileNotFoundError(f"Downloaded file not found: {temp_file_path}")

        file_size = os.path.getsize(temp_file_path)
        logger.info(f"Downloaded file size: {file_size} bytes")

        if file_size > MAX_FILE_SIZE_BYTES:
            error_message = (
                f"File size ({file_size / (1024 * 1024):.1f}MB) exceeds the "
                f"maximum allowed size of {MAX_FILE_SIZE_BYTES // (1024 * 1024)}MB."
            )
            logger.warning(f"Document {document_id}: {error_message}")
            await db_client.update_document_status(
                document_id, "failed", error_message=error_message
            )
            return

        with open(temp_file_path, "rb") as handle:
            raw_bytes = handle.read()
        try:
            validated = validate_upload(filename, raw_bytes)
            await scan_for_malware(raw_bytes)
        except IngestionRejected as rejected:
            kb_metrics.record(
                "malware_detected" if rejected.code == "malware" else "upload_rejected",
                rejected.code,
            )
            logger.warning(f"Document {document_id} refused: {rejected.code}")
            await db_client.update_document_status(
                document_id, "failed", error_message=rejected.message
            )
            return

        file_hash = db_client.compute_file_hash(temp_file_path)
        mime_type = validated.mime_type

        document = await db_client.get_document_by_id(document_id)
        if not document:
            raise Exception(f"Document {document_id} not found")

        # Reject duplicates (same hash already ingested for this org).
        existing_doc = await db_client.get_document_by_hash(file_hash, organization_id)
        # A copy that failed holds nothing, so it must not block trying again.
        if (
            existing_doc
            and existing_doc.id != document_id
            and existing_doc.processing_status != "failed"
        ):
            error_message = (
                f"This content is identical to '{existing_doc.filename}'. "
                f"Keep only one copy of it in the knowledge base."
            )
            logger.warning(
                f"Duplicate document detected: {document_id} is duplicate of "
                f"{existing_doc.id} ({existing_doc.filename})"
            )
            await db_client.update_document_metadata(
                document_id,
                file_size_bytes=file_size,
                file_hash=file_hash,
                mime_type=mime_type,
            )
            await db_client.update_document_status(
                document_id,
                "failed",
                error_message=error_message,
                docling_metadata={
                    "duplicate_of": existing_doc.document_uuid,
                    "duplicate_filename": existing_doc.filename,
                },
            )
            return

        await db_client.update_document_metadata(
            document_id,
            file_size_bytes=file_size,
            file_hash=file_hash,
            mime_type=mime_type,
        )

        embeddings_provider = None
        embeddings_api_key = None
        embeddings_model = None
        embeddings_base_url = None
        embeddings_endpoint = None
        embeddings_api_version = None
        if retrieval_mode == "chunked":
            from api.services.configuration.ai_model_configuration import (
                get_resolved_ai_model_configuration,
            )

            resolved_config = await get_resolved_ai_model_configuration(
                organization_id=document.organization_id,
            )
            effective_config = resolved_config.effective
            if effective_config.embeddings:
                embeddings_provider = getattr(
                    effective_config.embeddings, "provider", None
                )
                embeddings_api_key = effective_config.embeddings.api_key
                embeddings_model = effective_config.embeddings.model
                embeddings_base_url = getattr(
                    effective_config.embeddings, "base_url", None
                )
                embeddings_endpoint = getattr(
                    effective_config.embeddings, "endpoint", None
                )
                embeddings_api_version = getattr(
                    effective_config.embeddings, "api_version", None
                )
                logger.info(
                    f"Using user embeddings config: provider={embeddings_provider}, "
                    f"model={embeddings_model}"
                )

        picked_by_model = (
            retrieval_mode == "chunked"
            and not embeddings_api_key
            and effective_config.is_managed
        )
        if (
            retrieval_mode == "chunked"
            and not embeddings_api_key
            and not picked_by_model
        ):
            error_message = (
                "API key not configured. Please set your API key in "
                "Model Configurations > Embedding to process documents."
            )
            logger.warning(f"Document {document_id}: {error_message}")
            await db_client.update_document_status(
                document_id, "failed", error_message=error_message
            )
            return

        try:
            processed = await process_document(
                file_path=temp_file_path,
                filename=filename,
                retrieval_mode=retrieval_mode,
                max_tokens=max_tokens,
            )
        except DocumentProcessingError as e:
            logger.warning(f"Document {document_id}: {e}")
            await db_client.update_document_status(
                document_id, "failed", error_message=_error_for_owner(e)
            )
            return

        docling_metadata = processed.get("docling_metadata", {})

        # Text that came out of the parser is checked before it is stored or embedded.
        extracted = processed.get("full_text") or "\n".join(
            c.get("chunk_text", "") for c in processed.get("chunks", [])
        )
        try:
            check_extracted_text(extracted)
        except IngestionRejected as rejected:
            kb_metrics.record("upload_rejected", rejected.code)
            await db_client.update_document_status(
                document_id, "failed", error_message=rejected.message
            )
            return
        scan = scan_text(
            extracted,
            raw_html=raw_bytes.decode("utf-8", errors="ignore")
            if validated.extension in (".html", ".htm")
            else None,
        )
        findings = scan.findings + [
            {"rule": flag, "count": 1, "weight": 2} for flag in validated.flags
        ]
        hold = scan.suspicious or bool(validated.flags)
        await db_client.set_document_security(
            document_id, organization_id, "quarantined" if hold else "clean", findings
        )
        if hold:
            kb_metrics.record(
                "injection_detected" if scan.suspicious else "document_quarantined"
            )
            kb_metrics.record("document_quarantined")
            await audit.record(
                audit.KNOWLEDGE_QUARANTINED,
                organization_id=organization_id,
                target=document.document_uuid,
                details={"rules": [f["rule"] for f in findings]},
            )
            logger.warning(
                f"Document {document_id} held for review: {[f['rule'] for f in findings]}"
            )

        if retrieval_mode == "full_document":
            full_text = processed.get("full_text") or ""
            await db_client.update_document_full_text(document_id, full_text)
            await db_client.update_document_status(
                document_id,
                "completed",
                total_chunks=0,
                docling_metadata=docling_metadata,
            )
            logger.info(
                f"Successfully processed full_document {document_id}. "
                f"Text length: {len(full_text)} chars"
            )
            return

        if picked_by_model:
            # Managed models have no embeddings: the model reads an outline at call time.
            records = [
                KnowledgeBaseChunkModel(
                    document_id=document_id,
                    organization_id=organization_id,
                    chunk_text=chunk["chunk_text"],
                    contextualized_text=chunk.get("contextualized_text")
                    or chunk["chunk_text"],
                    chunk_index=chunk["chunk_index"],
                    chunk_metadata=chunk.get("chunk_metadata") or {},
                    embedding_model=MODEL_PICKED_CHUNKS,
                    embedding_dimension=0,
                    token_count=chunk.get("token_count", 0),
                )
                for chunk in processed.get("chunks", [])
            ]
            await db_client.replace_chunks_for_document(
                document_id, organization_id, records
            )
            await db_client.update_document_status(
                document_id,
                "completed",
                total_chunks=len(records),
                docling_metadata=docling_metadata,
            )
            return

        embedding_service = await build_embedding_service(
            db_client=db_client,
            provider=embeddings_provider,
            api_key=embeddings_api_key,
            model=embeddings_model,
            base_url=embeddings_base_url,
            endpoint=embeddings_endpoint,
            api_version=embeddings_api_version,
        )

        doc_chunks = processed.get("chunks", [])

        chunk_records = []
        chunk_texts = []
        for chunk in doc_chunks:
            contextualized = chunk.get("contextualized_text") or chunk["chunk_text"]
            chunk_records.append(
                KnowledgeBaseChunkModel(
                    document_id=document_id,
                    organization_id=organization_id,
                    chunk_text=chunk["chunk_text"],
                    contextualized_text=contextualized,
                    chunk_index=chunk["chunk_index"],
                    chunk_metadata=chunk.get("chunk_metadata") or {},
                    embedding_model=embedding_service.get_model_id(),
                    embedding_dimension=embedding_service.get_embedding_dimension(),
                    token_count=chunk.get("token_count", 0),
                )
            )
            chunk_texts.append(contextualized)

        logger.info(
            f"Generating embeddings for {len(chunk_texts)} chunks "
            f"using {embedding_service.get_model_id()}"
        )
        embeddings = await _embed_texts_in_batches(embedding_service, chunk_texts)
        if len(embeddings) != len(chunk_records):
            raise ValueError(
                "Embedding count mismatch: "
                f"expected {len(chunk_records)}, got {len(embeddings)}"
            )
        for chunk_record, embedding in zip(chunk_records, embeddings):
            chunk_record.embedding = embedding

        logger.info("Storing chunks in database")
        await db_client.replace_chunks_for_document(
            document_id=document_id,
            organization_id=organization_id,
            chunks=chunk_records,
        )

        await db_client.update_document_status(
            document_id,
            "completed",
            total_chunks=len(chunk_records),
            docling_metadata=docling_metadata,
        )

        logger.info(
            f"Successfully processed knowledge base document {document_id}. "
            f"Total chunks: {len(chunk_records)}"
        )

    except asyncio.CancelledError:
        # ARQ's job timeout lands here. Say so now rather than waiting for the sweep.
        await db_client.update_document_status(
            document_id,
            "failed",
            error_message="Processing took too long. Use Retry to try again.",
        )
        raise

    except Exception as e:
        logger.exception(
            "Error processing knowledge base document {}: {}", document_id, e
        )
        await db_client.update_document_status(
            document_id, "failed", error_message=str(e)
        )
        raise

    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.remove(temp_file_path)
                logger.debug(f"Cleaned up temp file: {temp_file_path}")
            except Exception as e:
                logger.warning(f"Failed to clean up temp file {temp_file_path}: {e}")
