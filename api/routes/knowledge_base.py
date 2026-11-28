"""API routes for knowledge base operations."""

import time
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Optional

import openai
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from loguru import logger
from pydantic import BaseModel, Field

from api import constants
from api.db import db_client
from api.db.knowledge_base_client import DocumentAlreadyExistsError
from api.db.models import KnowledgeBaseDocumentModel
from api.enums import PostHogEvent
from api.schemas.knowledge_base import (
    ChunkSearchRequestSchema,
    ChunkSearchResponseSchema,
    DocumentContentResponseSchema,
    DocumentContentUpdateRequestSchema,
    DocumentListResponseSchema,
    DocumentResponseSchema,
    DocumentUploadRequestSchema,
    DocumentUploadResponseSchema,
    ProcessDocumentRequestSchema,
)
from api.sdk_expose import sdk_expose
from api.services.auth.depends import get_user
from api.services.document_processing.processor import DocumentProcessingError
from api.services.knowledge_base_content import (
    DocumentContentConflictError,
    DocumentContentTooLargeError,
    DocumentNotEditableError,
    enqueue_document_processing,
    read_document_content,
    update_document_content,
)
from api.services.knowledge_base_text import (
    MAX_FILE_BYTES,
    MAX_KB_CHARS,
    MIN_KB_CHARS,
    check_conflicts,
    extract_text,
    prepare_text,
)
from api.services.knowledge_security import metrics as kb_metrics
from api.services.knowledge_security.ingestion_guard import (
    _MIME as MIME_BY_EXTENSION,
)
from api.services.knowledge_security.ingestion_guard import (
    IngestionRejected,
    check_extension,
    safe_filename,
)
from api.services.platform.guards import ensure_storage
from api.services.posthog_client import capture_event
from api.services.security import audit, rate_limit
from api.services.storage import storage_fs, storage_key_belongs_to_org

router = APIRouter(prefix="/knowledge-base", tags=["knowledge-base"])


class DeletedDocumentResponse(BaseModel):
    document_uuid: str
    filename: str
    archived_at: datetime | None
    purge_at: datetime
    purge_error: str | None = None


def _has_live_content(document: KnowledgeBaseDocumentModel) -> bool:
    # Processing only replaces full_text / chunks on success, so these reflect
    # the version agents retrieve even while a re-index is running or failed.
    if document.retrieval_mode == "full_document":
        # Retrieval skips empty text, so an empty document serves nothing.
        return bool(document.full_text)
    return document.total_chunks > 0


def _to_document_response(
    document: KnowledgeBaseDocumentModel,
) -> DocumentResponseSchema:
    return DocumentResponseSchema(
        id=document.id,
        document_uuid=document.document_uuid,
        filename=document.filename,
        file_size_bytes=document.file_size_bytes,
        file_hash=document.file_hash,
        mime_type=document.mime_type,
        processing_status=document.processing_status,
        processing_error=document.processing_error,
        total_chunks=document.total_chunks,
        retrieval_mode=document.retrieval_mode,
        custom_metadata=document.custom_metadata,
        docling_metadata=document.docling_metadata,
        source_url=document.source_url,
        created_at=document.created_at,
        updated_at=document.updated_at,
        organization_id=document.organization_id,
        created_by=document.created_by,
        is_active=document.is_active,
        business_id=document.business_id,
        security_status=document.security_status or "clean",
        security_flags=document.security_flags or [],
        has_live_content=_has_live_content(document),
    )


class KnowledgeBaseCapabilities(BaseModel):
    # Chunked search needs a working embeddings model; a full document never does.
    chunked_search_available: bool


_CAPABILITY_CACHE_SECONDS = 300
_capability_cache: dict[int, tuple[float, bool]] = {}


async def _embeddings_work(embeddings) -> bool:
    """Try one tiny embedding: a key can exist with no credit left. Costs next to nothing."""
    from api.services.gen_ai import build_embedding_service

    service = await build_embedding_service(
        db_client=db_client,
        provider=getattr(embeddings, "provider", None),
        api_key=embeddings.api_key,
        model=embeddings.model,
        base_url=getattr(embeddings, "base_url", None),
        endpoint=getattr(embeddings, "endpoint", None),
        api_version=getattr(embeddings, "api_version", None),
    )
    try:
        await service.embed_query("test")
    except openai.AuthenticationError:
        return False
    except openai.RateLimitError as e:
        # A plain rate limit passes; only no credit means search cannot work.
        return "insufficient_quota" not in (
            getattr(e, "code", None),
            getattr(e, "type", None),
        )
    except Exception as e:
        logger.warning(f"Could not test embeddings: {e!r}")  # unknown is not broken
    return True


@router.get("/capabilities", response_model=KnowledgeBaseCapabilities)
async def get_capabilities(user=Depends(get_user)):
    """What this organization's model settings allow when uploading a document."""
    from api.services.configuration.ai_model_configuration import (
        get_resolved_ai_model_configuration,
    )

    org_id = user.selected_organization_id
    cached = _capability_cache.get(org_id)
    if cached and time.monotonic() - cached[0] < _CAPABILITY_CACHE_SECONDS:
        return KnowledgeBaseCapabilities(chunked_search_available=cached[1])
    resolved = await get_resolved_ai_model_configuration(organization_id=org_id)
    embeddings = resolved.effective.embeddings
    if resolved.effective.is_managed:
        works = True  # The managed model picks the passages; no embeddings needed.
    else:
        works = bool(embeddings and embeddings.api_key) and await _embeddings_work(
            embeddings
        )
    _capability_cache[org_id] = (time.monotonic(), works)
    return KnowledgeBaseCapabilities(chunked_search_available=works)


class FactCheckHours(BaseModel):
    days: list[int]
    open_time: str
    close_time: str
    closed_dates: list[str] = Field(default_factory=list)


class FactCheckFaq(BaseModel):
    question: str
    answer: str


class FactCheckRequest(BaseModel):
    # Manual create takes a longer description than the knowledge base limit.
    details: str = Field(default="", max_length=30000)
    owner_email: str = Field(default="", max_length=320)
    owner_phone: str = Field(default="", max_length=32)
    # An agent built by hand: its step prompts hold what it was told.
    workflow_id: Optional[int] = None
    hours: Optional[FactCheckHours] = None
    faqs: list[FactCheckFaq] = Field(default_factory=list, max_length=30)
    document_uuids: list[str] = Field(default_factory=list, max_length=20)
    confirmed_facts: list[str] = Field(default_factory=list, max_length=20)


class FactConflict(BaseModel):
    topic: str
    first: str
    second: str


class FactCheckResponse(BaseModel):
    checked: bool
    conflicts: list[FactConflict]


@router.post(
    "/check-conflicts",
    response_model=FactCheckResponse,
    summary="Find facts that disagree in what the agent will be told",
)
async def check_fact_conflicts(request: FactCheckRequest, user=Depends(get_user)):
    """Asks the model; the owner decides what is true. Nothing is saved or blocked."""
    from api.services.workflow_generator.smb_template import BusinessHours

    org_id = user.selected_organization_id
    if not org_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    await rate_limit.enforce(
        rate_limit.AGENT_GENERATION_PER_ORG,
        str(org_id),
        "Too many checks this hour. Try again later.",
    )
    sources = {"Business details": request.details}
    if request.hours:
        try:
            sources["Opening hours form"] = BusinessHours(
                **request.hours.model_dump()
            ).text()
        except (TypeError, ValueError) as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    sources["FAQ"] = "\n".join(f"Q: {f.question}\nA: {f.answer}" for f in request.faqs)
    if request.owner_email or request.owner_phone:
        sources["Owner contact form"] = (
            f"Owner email: {request.owner_email or 'not given'}. "
            f"Owner phone: {request.owner_phone or 'not given'}."
        )
    if request.workflow_id is not None:
        workflow = await db_client.get_workflow(
            request.workflow_id, organization_id=org_id
        )
        if workflow is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        draft = await db_client.get_draft_version(request.workflow_id)
        definition = (draft or workflow.released_definition).workflow_json or {}
        sources["Agent prompts"] = "\n\n".join(
            (node.get("data") or {}).get("prompt") or ""
            for node in definition.get("nodes", [])
        )
    if request.document_uuids:
        # Chunked documents have no full text here: they can be very long.
        for doc in await db_client.get_full_text_documents(
            organization_id=org_id, document_uuids=request.document_uuids
        ):
            sources[f"Document {doc.filename}"] = doc.full_text or ""
    sources["Confirmed by the owner"] = "\n".join(request.confirmed_facts)
    found = await check_conflicts(sources, org_id)
    return FactCheckResponse(
        checked=found.checked, conflicts=[FactConflict(**c) for c in found.conflicts]
    )


class PreparedTextResponse(BaseModel):
    text: str
    original_chars: int
    limit: int
    condensed: bool
    lost_numbers: list[str]
    note: str


@router.post(
    "/prepare-text",
    response_model=PreparedTextResponse,
    summary="Read a file and fit its text to the knowledge base limit",
)
async def prepare_knowledge_text(
    file: UploadFile = File(...),
    max_chars: int = Form(MAX_KB_CHARS, ge=MIN_KB_CHARS, le=MAX_KB_CHARS),
    user=Depends(get_user),
):
    """Return the file's text, shortened by the model when it is over the limit.

    Nothing is saved: the owner reads and edits the text first, then saves it.
    """
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    data = await file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="The file must be under 5MB.")
    # Shortening calls an LLM; same cap as generating an agent.
    await rate_limit.enforce(
        rate_limit.AGENT_GENERATION_PER_ORG,
        str(user.selected_organization_id),
        "Too many files shortened this hour. Try again later.",
    )
    try:
        text = await extract_text(data, file.filename or "document.txt")
    except DocumentProcessingError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    prepared = await prepare_text(text, user.selected_organization_id, max_chars)
    return PreparedTextResponse(
        text=prepared.text,
        original_chars=prepared.original_chars,
        limit=max_chars,
        condensed=prepared.condensed,
        lost_numbers=prepared.lost_numbers,
        note=prepared.note,
    )


@router.post(
    "/upload-url",
    response_model=DocumentUploadResponseSchema,
    summary="Get presigned URL for document upload",
)
async def get_upload_url(
    request: DocumentUploadRequestSchema,
    user=Depends(get_user),
):
    """Generate a presigned PUT URL for uploading a document.

    This endpoint:
    1. Generates a unique document UUID for organizing the S3 key
    2. Generates a presigned S3/MinIO URL for uploading the file
    3. Returns the upload URL and document metadata

    After uploading to the returned URL, call /process-document to create
    the document record and trigger processing.

    Access Control:
    * All authenticated users can upload documents scoped to their organization.
    """

    # A document's size is only stored after processing, so this refuses a new upload once
    # the plan's storage is already used up.
    await ensure_storage(user.selected_organization_id, 1)
    # Only supported file types are accepted, and the stored name is ours: no path, no control
    # characters, bounded length. The client's MIME type is not trusted (the content is checked after
    # upload, before anything parses it).
    try:
        extension = check_extension(request.filename)
    except IngestionRejected as rejected:
        kb_metrics.record("upload_rejected", rejected.code)
        raise HTTPException(status_code=400, detail=rejected.message) from rejected
    safe_name = safe_filename(request.filename)
    try:
        # Generate unique document UUID for S3 organization
        document_uuid = str(uuid.uuid4())

        # Generate S3 key: knowledge_base/{org_id}/{document_uuid}/{filename}
        s3_key = f"knowledge_base/{user.selected_organization_id}/{document_uuid}/{safe_name}"

        # Generate presigned PUT URL (valid for 30 minutes)
        upload_url = await storage_fs.aget_presigned_put_url(
            file_path=s3_key,
            expiration=1800,  # 30 minutes
            content_type=MIME_BY_EXTENSION[extension],
            max_size=MAX_FILE_BYTES,  # the processing job refuses anything larger
        )

        if not upload_url:
            raise HTTPException(
                status_code=500, detail="Failed to generate presigned upload URL"
            )

        logger.info(
            f"Generated upload URL for document {document_uuid}, "
            f"user {user.id}, org {user.selected_organization_id}"
        )

        return DocumentUploadResponseSchema(
            upload_url=upload_url,
            document_uuid=document_uuid,
            s3_key=s3_key,
        )

    except Exception as exc:
        logger.error(f"Error generating upload URL: {exc}")
        raise HTTPException(
            status_code=500, detail="Failed to generate upload URL"
        ) from exc


@router.post(
    "/process-document",
    response_model=DocumentResponseSchema,
    summary="Trigger document processing",
)
async def process_document(
    request: ProcessDocumentRequestSchema,
    user=Depends(get_user),
):
    """Trigger asynchronous processing of an uploaded document.

    This endpoint should be called after successfully uploading a file to the presigned URL.
    It will:
    1. Create a document record in the database with the specified UUID
    2. Enqueue a background task to process the document (chunking and embedding)

    The document status will be updated from 'pending' -> 'processing' -> 'completed' or 'failed'.

    Embedding:
    Uses OpenAI text-embedding-3-small (1536-dimensional embeddings, requires API key configured in Model Configurations).

    Access Control:
    * Users can only process documents in their organization.
    """

    if not storage_key_belongs_to_org(
        request.s3_key, "knowledge_base", user.selected_organization_id
    ):
        raise HTTPException(status_code=403, detail="Access denied")
    # The document id must be the one in the file's own key. Without this a caller could register a
    # file under any id, including one that belongs to another organization.
    parts = request.s3_key.split("/")
    try:
        bound = len(parts) == 4 and str(uuid.UUID(parts[2])) == str(
            uuid.UUID(request.document_uuid)
        )
    except ValueError:
        bound = False
    if not bound:
        kb_metrics.record("uuid_binding_refused")
        raise HTTPException(
            status_code=400, detail="The document id does not match the uploaded file."
        )
    try:
        check_extension(parts[3])
    except IngestionRejected as rejected:
        kb_metrics.record("upload_rejected", rejected.code)
        raise HTTPException(status_code=400, detail=rejected.message) from rejected

    try:
        # Extract filename from s3_key
        filename = safe_filename(parts[3])

        # Create document record with the specific UUID from upload
        document = await db_client.create_document(
            organization_id=user.selected_organization_id,
            created_by=user.id,
            filename=filename,
            file_size_bytes=0,  # Will be updated by background task
            file_hash="",  # Will be computed by background task
            mime_type="application/octet-stream",  # Will be detected by background task
            custom_metadata={"s3_key": request.s3_key},
            document_uuid=request.document_uuid,  # Use UUID from upload
            retrieval_mode=request.retrieval_mode,
        )

        # Enqueue background task for processing
        await enqueue_document_processing(
            document_id=document.id,
            s3_key=request.s3_key,
            organization_id=user.selected_organization_id,
            created_by_provider_id=str(user.provider_id),
            retrieval_mode=request.retrieval_mode,
        )

        await audit.record(
            audit.KNOWLEDGE_UPLOADED,
            user=user,
            target=str(request.document_uuid),
            details={"filename": filename, "retrieval_mode": request.retrieval_mode},
        )

        logger.info(
            f"Created document {request.document_uuid} (id={document.id}) and enqueued processing "
            f"with OpenAI embeddings, org {user.selected_organization_id}"
        )

        capture_event(
            distinct_id=str(user.provider_id),
            event=PostHogEvent.KNOWLEDGE_BASE_CREATED,
            properties={
                "document_id": document.id,
                "document_uuid": str(request.document_uuid),
                "filename": filename,
                "retrieval_mode": request.retrieval_mode,
                "organization_id": user.selected_organization_id,
            },
        )

        return DocumentResponseSchema(
            id=document.id,
            document_uuid=request.document_uuid,
            filename=filename,
            file_size_bytes=0,
            file_hash="",
            mime_type="application/octet-stream",
            processing_status="pending",
            processing_error=None,
            total_chunks=0,
            retrieval_mode=request.retrieval_mode,
            custom_metadata={"s3_key": request.s3_key},
            docling_metadata={},
            source_url=None,
            created_at=document.created_at,
            updated_at=document.updated_at,
            organization_id=user.selected_organization_id,
            created_by=user.id,
            is_active=True,
        )

    except HTTPException:
        raise
    except DocumentAlreadyExistsError as exc:
        # The same answer whoever owns the id, so a caller cannot probe for other organizations' documents.
        raise HTTPException(
            status_code=409, detail="This document was already registered."
        ) from exc
    except Exception as exc:
        logger.error(f"Error processing document: {type(exc).__name__}")
        raise HTTPException(
            status_code=500, detail="Failed to process document"
        ) from exc


@router.get(
    "/documents",
    response_model=DocumentListResponseSchema,
    summary="List documents",
    **sdk_expose(
        method="list_documents",
        description="List knowledge base documents available to the authenticated organization.",
    ),
)
async def list_documents(
    status: Annotated[
        Optional[str],
        Query(description="Filter by processing status"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    user=Depends(get_user),
):
    """List all documents for the user's organization.

    Access Control:
    * Users can only see documents from their organization.
    """

    try:
        documents = await db_client.get_documents_for_organization(
            organization_id=user.selected_organization_id,
            processing_status=status,
            limit=limit,
            offset=offset,
        )

        document_list = [_to_document_response(doc) for doc in documents]

        return DocumentListResponseSchema(
            documents=document_list,
            total=len(document_list),
            limit=limit,
            offset=offset,
        )

    except Exception as exc:
        logger.error(f"Error listing documents: {exc}")
        raise HTTPException(status_code=500, detail="Failed to list documents") from exc


@router.get(
    "/documents/{document_uuid}",
    response_model=DocumentResponseSchema,
    summary="Get document details",
)
async def get_document(
    document_uuid: str,
    user=Depends(get_user),
):
    """Get details of a specific document.

    Access Control:
    * Users can only access documents from their organization.
    """

    try:
        document = await db_client.get_document_by_uuid(
            document_uuid=document_uuid,
            organization_id=user.selected_organization_id,
        )

        if not document:
            raise HTTPException(status_code=404, detail="Document not found")

        return _to_document_response(document)

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Error getting document: {exc}")
        raise HTTPException(status_code=500, detail="Failed to get document") from exc


@router.get(
    "/documents/{document_uuid}/content",
    response_model=DocumentContentResponseSchema,
    summary="Get editable document content",
)
async def get_document_content(
    document_uuid: str,
    user=Depends(get_user),
):
    """Return the raw text of a .txt or .md document for editing.

    Access Control:
    * Users can only read documents from their organization.
    """

    document = await db_client.get_document_by_uuid(
        document_uuid=document_uuid,
        organization_id=user.selected_organization_id,
    )
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        content = await read_document_content(document)
    except DocumentNotEditableError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"Error reading content of document {document_uuid}: {exc}")
        raise HTTPException(
            status_code=500, detail="Failed to load document content"
        ) from exc

    return DocumentContentResponseSchema(
        document_uuid=document.document_uuid,
        filename=document.filename,
        retrieval_mode=document.retrieval_mode,
        content=content,
        file_hash=document.file_hash,
    )


@router.put(
    "/documents/{document_uuid}/content",
    response_model=DocumentResponseSchema,
    summary="Replace document content and re-index",
)
async def save_document_content(
    document_uuid: str,
    request: DocumentContentUpdateRequestSchema,
    user=Depends(get_user),
):
    """Replace the text of a .txt or .md document and re-process it.

    The stored file is overwritten and the document is re-indexed in the
    background. Agents keep using the previous version until that succeeds.

    Access Control:
    * Users can only edit documents from their organization.
    """

    document = await db_client.get_document_by_uuid(
        document_uuid=document_uuid,
        organization_id=user.selected_organization_id,
    )
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        updated = await update_document_content(
            document,
            content=request.content,
            expected_file_hash=request.expected_file_hash,
            created_by_provider_id=str(user.provider_id),
        )
    except DocumentNotEditableError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DocumentContentConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DocumentContentTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"Error updating content of document {document_uuid}: {exc}")
        raise HTTPException(status_code=500, detail="Failed to save document") from exc

    await audit.record(
        audit.KNOWLEDGE_UPDATED,
        user=user,
        target=document_uuid,
        details={"filename": updated.filename},
    )

    logger.info(
        f"Updated content of document {document_uuid} "
        f"(status={updated.processing_status}), user {user.id}, "
        f"org {user.selected_organization_id}"
    )

    capture_event(
        distinct_id=str(user.provider_id),
        event=PostHogEvent.KNOWLEDGE_BASE_UPDATED,
        properties={
            "document_id": updated.id,
            "document_uuid": updated.document_uuid,
            "retrieval_mode": updated.retrieval_mode,
            "reprocessing": updated.processing_status == "pending",
            "organization_id": user.selected_organization_id,
        },
    )

    return _to_document_response(updated)


@router.delete(
    "/documents/{document_uuid}",
    summary="Delete document",
)
async def delete_document(
    document_uuid: str,
    user=Depends(get_user),
):
    """Take a document out of use. It can be restored until the retention period ends.

    Access Control:
    * Users can only delete documents from their organization.
    """

    try:
        success = await db_client.delete_document(
            document_uuid=document_uuid,
            organization_id=user.selected_organization_id,
        )

        if not success:
            raise HTTPException(status_code=404, detail="Document not found")

        await audit.record(audit.KNOWLEDGE_DELETED, user=user, target=document_uuid)

        logger.info(
            f"Deleted document {document_uuid}, "
            f"user {user.id}, org {user.selected_organization_id}"
        )

        return {"success": True, "message": "Document deleted successfully"}

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Error deleting document: {exc}")
        raise HTTPException(
            status_code=500, detail="Failed to delete document"
        ) from exc


@router.post(
    "/documents/{document_uuid}/reprocess",
    response_model=DocumentResponseSchema,
    summary="Process a failed document again",
)
async def reprocess_document(document_uuid: str, user=Depends(get_user)):
    """Queue a failed document for processing again, from its stored file.

    Access Control:
    * Users can only retry documents from their organization.
    """
    document = await db_client.claim_document_for_reprocessing(
        document_uuid, user.selected_organization_id
    )
    if document is None:
        raise HTTPException(
            status_code=409, detail="Only a failed document can be processed again."
        )
    s3_key = (document.custom_metadata or {}).get("s3_key") or ""
    try:
        if not storage_key_belongs_to_org(
            s3_key, "knowledge_base", user.selected_organization_id
        ):
            raise ValueError("Document file does not belong to this organization")
        await enqueue_document_processing(
            document_id=document.id,
            s3_key=s3_key,
            organization_id=user.selected_organization_id,
            created_by_provider_id=str(user.provider_id),
            retrieval_mode=document.retrieval_mode,
        )
    except Exception as exc:
        logger.error(f"Could not queue document {document_uuid}: {type(exc).__name__}")
        await db_client.update_document_status(
            document.id,
            "failed",
            error_message="Could not queue the document. Try again.",
        )
        raise HTTPException(
            status_code=500, detail="Could not queue the document"
        ) from exc
    await audit.record(audit.KNOWLEDGE_REPROCESSED, user=user, target=document_uuid)
    return _to_document_response(document)


@router.get("/deleted", summary="List deleted documents and when each is removed")
async def list_deleted_documents(
    user=Depends(get_user),
) -> list[DeletedDocumentResponse]:
    """Deleted documents still in their restore window, and any cleanup failure."""
    documents = await db_client.list_deleted_documents(user.selected_organization_id)
    retention = timedelta(days=constants.DELETED_DOCUMENT_RETENTION_DAYS)
    return [
        DeletedDocumentResponse(
            document_uuid=doc.document_uuid,
            filename=doc.filename,
            archived_at=doc.archived_at,
            purge_at=(doc.archived_at or doc.updated_at) + retention,
            purge_error=(doc.custom_metadata or {}).get("purge_error"),
        )
        for doc in documents
    ]


@router.post(
    "/documents/{document_uuid}/restore",
    response_model=DocumentResponseSchema,
    summary="Restore a deleted document",
)
async def restore_document(document_uuid: str, user=Depends(get_user)):
    """Bring a deleted document back, with its passages.

    Access Control:
    * Users can only restore documents from their organization.
    """
    document, duplicate_of = await db_client.restore_document(
        document_uuid, user.selected_organization_id
    )
    if duplicate_of:
        raise HTTPException(
            status_code=409, detail=f"The same content is already in '{duplicate_of}'."
        )
    if document is None:
        raise HTTPException(status_code=404, detail="Deleted document not found")
    await audit.record(audit.KNOWLEDGE_RESTORED, user=user, target=document_uuid)
    return _to_document_response(document)


@router.post(
    "/documents/{document_uuid}/approve",
    response_model=DocumentResponseSchema,
    summary="Approve a document held for review",
)
async def approve_document(document_uuid: str, user=Depends(get_user)):
    """A document whose text looked like instructions to the agent is held back from every agent until
    the owner has read it (Edit content) and approves it here.

    Access Control:
    * Users can only approve documents of their organization.
    """
    document = await db_client.get_document_by_uuid(
        document_uuid, user.selected_organization_id
    )
    if document is None or not document.is_active:
        raise HTTPException(status_code=404, detail="Document not found")
    if document.security_status != "quarantined":
        raise HTTPException(
            status_code=409, detail="This document is not held for review."
        )
    await db_client.set_document_security(
        document.id, user.selected_organization_id, "approved", document.security_flags
    )
    kb_metrics.record("document_approved")
    await audit.record(
        audit.KNOWLEDGE_APPROVED,
        user=user,
        target=document_uuid,
        details={
            "flags": [
                f.get("rule")
                for f in (document.security_flags or [])
                if isinstance(f, dict)
            ]
        },
    )
    document = await db_client.get_document_by_uuid(
        document_uuid, user.selected_organization_id
    )
    return _to_document_response(document)


@router.post(
    "/search",
    response_model=ChunkSearchResponseSchema,
    summary="Search for similar chunks",
)
async def search_chunks(
    request: ChunkSearchRequestSchema,
    user=Depends(get_user),
):
    """Search for document chunks similar to the query.

    This endpoint uses vector similarity search to find relevant chunks.
    Results are returned without threshold filtering - apply similarity
    thresholds at the application layer after optional reranking.

    Access Control:
    * Users can only search documents from their organization.
    """

    try:
        # Import here to avoid circular dependency
        from api.services.configuration.ai_model_configuration import (
            get_resolved_ai_model_configuration,
        )
        from api.services.gen_ai import build_embedding_service

        # Try to get the organization's embeddings configuration
        resolved_config = await get_resolved_ai_model_configuration(
            organization_id=user.selected_organization_id,
        )
        effective_config = resolved_config.effective
        embeddings_api_key = None
        embeddings_model = None
        embeddings_provider = None
        embeddings_base_url = None
        embeddings_endpoint = None
        embeddings_api_version = None

        if effective_config.embeddings:
            embeddings_api_key = effective_config.embeddings.api_key
            embeddings_model = effective_config.embeddings.model
            embeddings_provider = getattr(effective_config.embeddings, "provider", None)
            embeddings_endpoint = getattr(effective_config.embeddings, "endpoint", None)
            embeddings_base_url = getattr(effective_config.embeddings, "base_url", None)
            embeddings_api_version = getattr(
                effective_config.embeddings, "api_version", None
            )

        embedding_service = await build_embedding_service(
            db_client=db_client,
            provider=embeddings_provider,
            api_key=embeddings_api_key,
            model=embeddings_model,
            base_url=embeddings_base_url,
            endpoint=embeddings_endpoint,
            api_version=embeddings_api_version,
        )

        # Perform search
        results = await embedding_service.search_similar_chunks(
            query=request.query,
            organization_id=user.selected_organization_id,
            limit=request.limit,
            document_uuids=request.document_uuids,
        )

        # Apply similarity threshold if provided
        if request.min_similarity is not None:
            results = [r for r in results if r["similarity"] >= request.min_similarity]

        # Convert to response schema
        from api.schemas.knowledge_base import ChunkResponseSchema

        chunks = [
            ChunkResponseSchema(
                id=r["id"],
                document_id=r["document_id"],
                chunk_text=r["chunk_text"],
                contextualized_text=r.get("contextualized_text"),
                chunk_index=r["chunk_index"],
                chunk_metadata=r["chunk_metadata"],
                filename=r["filename"],
                document_uuid=r["document_uuid"],
                similarity=r["similarity"],
            )
            for r in results
        ]

        return ChunkSearchResponseSchema(
            chunks=chunks,
            query=request.query,
            total_results=len(chunks),
        )

    except Exception as exc:
        logger.error(f"Error searching chunks: {exc}")
        raise HTTPException(status_code=500, detail="Failed to search chunks") from exc


# ---------------------------------------------------------------------- collections


class CollectionResponse(BaseModel):
    collection_uuid: str
    name: str
    description: str | None
    document_uuids: list[str]
    updated_at: datetime | None
    business_id: int | None = None


class CollectionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class CollectionDocumentsRequest(BaseModel):
    document_uuids: list[str] = Field(default_factory=list, max_length=500)


MAX_COLLECTIONS = 100


def _collection_response(collection, document_uuids: list[str]) -> CollectionResponse:
    return CollectionResponse(
        collection_uuid=collection.collection_uuid,
        name=collection.name,
        description=collection.description,
        document_uuids=document_uuids,
        updated_at=collection.updated_at,
        business_id=collection.business_id,
    )


@router.get(
    "/collections",
    response_model=list[CollectionResponse],
    summary="List knowledge collections",
)
async def list_collections(user=Depends(get_user)):
    rows = await db_client.list_knowledge_collections(user.selected_organization_id)
    return [_collection_response(c, docs) for c, docs in rows]


@router.post(
    "/collections", response_model=CollectionResponse, summary="Create a collection"
)
async def create_collection(body: CollectionRequest, user=Depends(get_user)):
    from api.db.crm_client import DuplicateKeyError
    from api.db.crm_models import KnowledgeCollectionModel

    organization_id = user.selected_organization_id
    if await db_client.count_knowledge_collections(organization_id) >= MAX_COLLECTIONS:
        raise HTTPException(
            status_code=400, detail=f"Up to {MAX_COLLECTIONS} collections."
        )
    try:
        collection = await db_client.crm_create(
            KnowledgeCollectionModel,
            organization_id,
            name=body.name.strip(),
            description=body.description,
            created_by_user_id=user.id,
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409, detail="A collection with this name exists."
        )
    await audit.record(
        audit.KNOWLEDGE_COLLECTION_CHANGED,
        user=user,
        target=f"collection:{collection.collection_uuid}",
        details={"created": body.name},
    )
    return _collection_response(collection, [])


async def _collection_or_404(user, collection_uuid: str):
    collection = await db_client.get_knowledge_collection(
        user.selected_organization_id, collection_uuid
    )
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    return collection


async def _collection_documents(user, collection) -> list[str]:
    for c, docs in await db_client.list_knowledge_collections(
        user.selected_organization_id
    ):
        if c.id == collection.id:
            return docs
    return []


@router.patch(
    "/collections/{collection_uuid}",
    response_model=CollectionResponse,
    summary="Rename a collection",
)
async def update_collection(
    collection_uuid: str, body: CollectionRequest, user=Depends(get_user)
):
    from api.db.crm_client import DuplicateKeyError
    from api.db.crm_models import KnowledgeCollectionModel

    collection = await _collection_or_404(user, collection_uuid)
    try:
        collection = await db_client.crm_update(
            KnowledgeCollectionModel,
            user.selected_organization_id,
            collection.id,
            name=body.name.strip(),
            description=body.description,
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409, detail="A collection with this name exists."
        )
    return _collection_response(
        collection, await _collection_documents(user, collection)
    )


@router.put(
    "/collections/{collection_uuid}/documents",
    response_model=CollectionResponse,
    summary="Set the documents in a collection",
)
async def set_collection_documents(
    collection_uuid: str, body: CollectionDocumentsRequest, user=Depends(get_user)
):
    collection = await _collection_or_404(user, collection_uuid)
    kept = await db_client.set_knowledge_collection_documents(
        user.selected_organization_id, collection.id, body.document_uuids
    )
    if len(kept) != len(set(body.document_uuids)):
        # Nothing of another organization is ever added; say so rather than drop silently.
        logger.info(
            "Collection update skipped documents that are not this organization's"
        )
    await audit.record(
        audit.KNOWLEDGE_COLLECTION_CHANGED,
        user=user,
        target=f"collection:{collection_uuid}",
        details={"documents": len(kept)},
    )
    return _collection_response(collection, kept)


@router.delete(
    "/collections/{collection_uuid}", status_code=204, summary="Delete a collection"
)
async def delete_collection(collection_uuid: str, user=Depends(get_user)):
    """The documents stay; agents that named the collection stop getting them."""
    from api.db.crm_models import KnowledgeCollectionModel

    collection = await _collection_or_404(user, collection_uuid)
    await db_client.crm_delete(
        KnowledgeCollectionModel, user.selected_organization_id, collection.id
    )
    await audit.record(
        audit.KNOWLEDGE_COLLECTION_CHANGED,
        user=user,
        target=f"collection:{collection_uuid}",
        details={"deleted": collection.name},
    )
