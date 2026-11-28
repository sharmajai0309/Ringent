"""Document ownership, deletion, recovery and audit, on a real database."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, text

from api.db import db_client
from api.db.models import (
    AuditEventModel,
    KnowledgeBaseChunkModel,
    KnowledgeBaseDocumentModel,
)
from api.routes import knowledge_base as routes
from api.routes import workflow as workflow_routes
from api.services.workflow.document_access import foreign_document_uuids
from api.tasks import knowledge_base_maintenance as maintenance
from api.tasks import knowledge_base_processing as processing

NOW = datetime.now(UTC)
LONG_AGO = NOW - timedelta(days=40)


@pytest.fixture
async def tenants(setup_test_database):
    made = []
    for side in "ab":
        tag = f"{side}{uuid.uuid4().hex[:8]}"
        user, _ = await db_client.get_or_create_user_by_provider_id(f"kbl_u_{tag}")
        org, _ = await db_client.get_or_create_organization_by_provider_id(
            f"kbl_o_{tag}", user.id
        )
        made.append(
            SimpleNamespace(
                id=user.id,
                provider_id=f"kbl_u_{tag}",
                email=None,
                selected_organization_id=org.id,
                org=org,
                user=user,
            )
        )
    yield made
    async with db_client.async_session() as session:
        ids = [t.org.id for t in made]
        await session.execute(
            delete(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.organization_id.in_(ids)
            )
        )
        await session.execute(
            delete(AuditEventModel).where(AuditEventModel.organization_id.in_(ids))
        )
        await session.commit()


async def _document(tenant, status="completed", chunks=2, content_hash=None):
    doc_uuid = str(uuid.uuid4())
    doc = await db_client.create_document(
        organization_id=tenant.org.id,
        created_by=tenant.user.id,
        filename="policy.txt",
        file_size_bytes=10,
        file_hash=content_hash or uuid.uuid4().hex,
        mime_type="text/plain",
        custom_metadata={
            "s3_key": f"knowledge_base/{tenant.org.id}/{doc_uuid}/policy.txt"
        },
        document_uuid=doc_uuid,
        retrieval_mode="chunked",
    )
    async with db_client.async_session() as session:
        for i in range(chunks):
            session.add(
                KnowledgeBaseChunkModel(
                    document_id=doc.id,
                    organization_id=tenant.org.id,
                    chunk_text=f"text {i}",
                    contextualized_text=f"text {i}",
                    chunk_index=i,
                    chunk_metadata={},
                    embedding_model="model-picked",
                    embedding_dimension=0,
                    token_count=1,
                )
            )
        await session.execute(
            text(
                "UPDATE knowledge_base_documents SET processing_status=:s WHERE id=:i"
            ),
            {"s": status, "i": doc.id},
        )
        await session.commit()
    return doc


async def _chunk_count(document_id) -> int:
    async with db_client.async_session() as session:
        return len(
            (
                await session.execute(
                    select(KnowledgeBaseChunkModel.id).where(
                        KnowledgeBaseChunkModel.document_id == document_id
                    )
                )
            ).all()
        )


async def _row(document_id):
    async with db_client.async_session() as session:
        return await session.get(KnowledgeBaseDocumentModel, document_id)


async def _age(document_id, when):
    async with db_client.async_session() as session:
        await session.execute(
            text("UPDATE knowledge_base_documents SET archived_at=:w WHERE id=:i"),
            {"w": when, "i": document_id},
        )
        await session.commit()


async def _audit_actions(org_id) -> list[str]:
    await asyncio.sleep(0)
    async with db_client.async_session() as session:
        return list(
            (
                await session.execute(
                    select(AuditEventModel.action).where(
                        AuditEventModel.organization_id == org_id
                    )
                )
            ).scalars()
        )


def _flow(*uuids):
    return {
        "nodes": [
            {"id": "1", "type": "agentNode", "data": {"document_uuids": list(uuids)}}
        ]
    }


@pytest.mark.asyncio
async def test_a_document_of_another_organization_is_refused_in_a_flow(tenants):
    mine, other = tenants
    own = await _document(mine)
    theirs = await _document(other)
    assert await foreign_document_uuids(_flow(own.document_uuid), mine.org.id) == set()
    assert await foreign_document_uuids(
        _flow(own.document_uuid, theirs.document_uuid), mine.org.id
    ) == {theirs.document_uuid}
    # A document that has been purged names nothing: the owner can still save.
    assert await foreign_document_uuids(_flow(str(uuid.uuid4())), mine.org.id) == set()

    with pytest.raises(HTTPException) as e:
        await workflow_routes._reject_foreign_documents(
            _flow(theirs.document_uuid), mine.org.id
        )
    assert e.value.status_code == 422


@pytest.mark.asyncio
async def test_canvas_save_route_refuses_a_foreign_document(tenants):
    mine, other = tenants
    theirs = await _document(other)
    request = SimpleNamespace(
        name="x",
        workflow_definition=_flow(theirs.document_uuid),
        template_context_variables=None,
        workflow_configurations=None,
    )
    with pytest.raises(HTTPException) as e:
        await workflow_routes.update_workflow(1, request, mine)
    assert e.value.status_code == 422


@pytest.mark.asyncio
async def test_deleting_hides_a_document_from_retrieval_and_keeps_it_for_restore(
    tenants,
):
    mine, _ = tenants
    doc = await _document(mine)
    assert await routes.delete_document(doc.document_uuid, mine)
    row = await _row(doc.id)
    assert row.is_active is False and row.archived_at is not None
    assert await _chunk_count(doc.id) == 2
    assert (
        await db_client.get_model_picked_chunks(mine.org.id, [doc.document_uuid]) == []
    )
    assert await db_client.get_document_by_uuid(doc.document_uuid, mine.org.id) is None
    with pytest.raises(HTTPException) as e:
        await routes.delete_document(doc.document_uuid, mine)
    assert e.value.status_code == 404
    assert "knowledge.deleted" in await _audit_actions(mine.org.id)

    restored = await routes.restore_document(doc.document_uuid, mine)
    assert restored.document_uuid == doc.document_uuid
    assert (
        len(await db_client.get_model_picked_chunks(mine.org.id, [doc.document_uuid]))
        == 2
    )
    assert "knowledge.restored" in await _audit_actions(mine.org.id)


@pytest.mark.asyncio
async def test_another_organization_cannot_delete_restore_or_retry(tenants):
    mine, other = tenants
    doc = await _document(mine, status="failed")
    with pytest.raises(HTTPException) as e:
        await routes.delete_document(doc.document_uuid, other)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        await routes.reprocess_document(doc.document_uuid, other)
    assert e.value.status_code == 409
    await db_client.delete_document(doc.document_uuid, mine.org.id)
    with pytest.raises(HTTPException) as e:
        await routes.restore_document(doc.document_uuid, other)
    assert e.value.status_code == 404
    assert await routes.list_deleted_documents(other) == []


@pytest.mark.asyncio
async def test_restore_refuses_a_duplicate_of_a_live_document(tenants):
    mine, _ = tenants
    shared = uuid.uuid4().hex
    first = await _document(mine, content_hash=shared)
    await db_client.delete_document(first.document_uuid, mine.org.id)
    await _document(mine, content_hash=shared)
    with pytest.raises(HTTPException) as e:
        await routes.restore_document(first.document_uuid, mine)
    assert e.value.status_code == 409


@pytest.mark.asyncio
async def test_purge_waits_for_retention_then_removes_file_row_and_chunks(tenants):
    mine, _ = tenants
    recent = await _document(mine)
    old = await _document(mine)
    live = await _document(mine)
    await db_client.delete_document(recent.document_uuid, mine.org.id)
    await db_client.delete_document(old.document_uuid, mine.org.id)
    await _age(old.id, LONG_AGO)

    delete_file = AsyncMock(return_value=True)
    with patch.object(
        maintenance, "storage_fs", SimpleNamespace(adelete_file=delete_file)
    ):
        await maintenance.purge_deleted_knowledge_documents(None)

    assert await _row(old.id) is None
    assert await _chunk_count(old.id) == 0
    delete_file.assert_any_await(old.custom_metadata["s3_key"])
    assert await _row(recent.id) is not None
    assert await _row(live.id) is not None
    assert await _chunk_count(recent.id) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["refused", "raises"])
async def test_a_storage_failure_keeps_the_row_says_why_and_retries(tenants, failure):
    mine, _ = tenants
    doc = await _document(mine)
    await db_client.delete_document(doc.document_uuid, mine.org.id)
    await _age(doc.id, LONG_AGO)
    bad = (
        AsyncMock(return_value=False)
        if failure == "refused"
        else AsyncMock(side_effect=ConnectionError("secret-endpoint"))
    )
    cutoff = NOW - timedelta(days=30)
    assert await db_client.purge_document(doc.id, cutoff, bad) == 0
    row = await _row(doc.id)
    assert row is not None and row.custom_metadata["purge_error"]
    assert "secret-endpoint" not in row.custom_metadata["purge_error"]
    assert await _chunk_count(doc.id) == 2

    listed = await routes.list_deleted_documents(mine)
    assert listed[0].purge_error == row.custom_metadata["purge_error"]

    assert (
        await db_client.purge_document(doc.id, cutoff, AsyncMock(return_value=True))
        == 1
    )
    assert await _row(doc.id) is None


@pytest.mark.asyncio
async def test_a_restored_document_is_not_purged(tenants):
    mine, _ = tenants
    doc = await _document(mine)
    await db_client.delete_document(doc.document_uuid, mine.org.id)
    await _age(doc.id, LONG_AGO)
    await db_client.restore_document(doc.document_uuid, mine.org.id)
    delete_file = AsyncMock(return_value=True)
    assert await db_client.purge_document(doc.id, NOW, delete_file) == 0
    delete_file.assert_not_awaited()


@pytest.mark.asyncio
async def test_old_deleted_rows_without_a_date_are_cleaned_too(tenants):
    mine, _ = tenants
    doc = await _document(mine)
    async with db_client.async_session() as session:
        await session.execute(
            text(
                "UPDATE knowledge_base_documents SET is_active=false, archived_at=NULL, "
                "updated_at=:w WHERE id=:i"
            ),
            {"w": LONG_AGO, "i": doc.id},
        )
        await session.commit()
    assert doc.id in await db_client.list_expired_deleted_document_ids(
        NOW - timedelta(days=30)
    )


@pytest.mark.asyncio
async def test_reprocess_only_a_failed_document_and_two_clicks_queue_once(tenants):
    mine, _ = tenants
    done = await _document(mine)
    failed = await _document(mine, status="failed")
    enqueue = AsyncMock()
    with patch.object(routes, "enqueue_document_processing", enqueue):
        with pytest.raises(HTTPException) as e:
            await routes.reprocess_document(done.document_uuid, mine)
        assert e.value.status_code == 409

        results = await asyncio.gather(
            routes.reprocess_document(failed.document_uuid, mine),
            routes.reprocess_document(failed.document_uuid, mine),
            return_exceptions=True,
        )
    assert sum(isinstance(r, HTTPException) for r in results) == 1
    assert enqueue.await_count == 1
    assert (await _row(failed.id)).processing_status == "pending"
    assert "knowledge.reprocessed" in await _audit_actions(mine.org.id)


@pytest.mark.asyncio
async def test_a_queue_failure_leaves_the_document_failed_not_stuck(tenants):
    mine, _ = tenants
    doc = await _document(mine, status="failed")
    with (
        patch.object(
            routes, "enqueue_document_processing", AsyncMock(side_effect=OSError)
        ),
        pytest.raises(HTTPException),
    ):
        await routes.reprocess_document(doc.document_uuid, mine)
    assert (await _row(doc.id)).processing_status == "failed"


@pytest.mark.asyncio
async def test_only_one_job_claims_a_document_and_never_a_deleted_one(tenants):
    mine, _ = tenants
    doc = await _document(mine, status="pending")
    claims = await asyncio.gather(
        *[db_client.claim_document_for_processing(doc.id) for _ in range(5)]
    )
    assert sum(claims) == 1

    deleted = await _document(mine, status="pending")
    await db_client.delete_document(deleted.document_uuid, mine.org.id)
    assert await db_client.claim_document_for_processing(deleted.id) is False


@pytest.mark.asyncio
async def test_a_repeat_job_does_nothing(tenants):
    mine, _ = tenants
    doc = await _document(mine, status="processing")
    with patch.object(processing.storage_fs, "adownload_file", AsyncMock()) as download:
        await processing.process_knowledge_base_document(
            {}, doc.id, doc.custom_metadata["s3_key"], mine.org.id, "x"
        )
    download.assert_not_awaited()
    assert (await _row(doc.id)).processing_status == "processing"


@pytest.mark.asyncio
async def test_replacing_chunks_twice_leaves_one_set(tenants):
    mine, _ = tenants
    doc = await _document(mine)
    for _ in range(2):
        await db_client.replace_chunks_for_document(
            doc.id,
            mine.org.id,
            [
                KnowledgeBaseChunkModel(
                    document_id=doc.id,
                    organization_id=mine.org.id,
                    chunk_text="new",
                    contextualized_text="new",
                    chunk_index=0,
                    chunk_metadata={},
                    embedding_model="model-picked",
                    embedding_dimension=0,
                    token_count=1,
                )
            ],
        )
    assert await _chunk_count(doc.id) == 1


@pytest.mark.asyncio
async def test_sweep_fails_lost_jobs_and_leaves_working_ones(tenants):
    mine, _ = tenants
    lost = await _document(mine, status="processing")
    busy = await _document(mine, status="processing")
    queued = await _document(mine, status="pending")
    async with db_client.async_session() as session:
        await session.execute(
            text("UPDATE knowledge_base_documents SET updated_at=:w WHERE id=ANY(:i)"),
            {"w": NOW - timedelta(hours=2), "i": [lost.id]},
        )
        await session.commit()
    await maintenance.sweep_stuck_knowledge_documents(None)
    row = await _row(lost.id)
    assert row.processing_status == "failed" and "Retry" in row.processing_error
    assert (await _row(busy.id)).processing_status == "processing"
    assert (await _row(queued.id)).processing_status == "pending"


@pytest.mark.asyncio
async def test_a_job_cut_off_by_the_timeout_marks_the_document_failed(tenants):
    mine, _ = tenants
    doc = await _document(mine, status="pending")
    with (
        patch.object(
            processing.storage_fs,
            "adownload_file",
            AsyncMock(side_effect=asyncio.CancelledError),
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await processing.process_knowledge_base_document(
            {}, doc.id, f"knowledge_base/{mine.org.id}/x/policy.txt", mine.org.id, "x"
        )
    assert (await _row(doc.id)).processing_status == "failed"


@pytest.mark.asyncio
async def test_uploads_and_assignment_changes_are_audited_without_content(tenants):
    mine, _ = tenants
    doc = await _document(mine)
    with (
        patch.object(db_client, "get_draft_version", AsyncMock(return_value=None)),
        patch.object(
            db_client,
            "get_workflow",
            AsyncMock(
                return_value=SimpleNamespace(
                    released_definition=SimpleNamespace(workflow_json=_flow())
                )
            ),
        ),
    ):
        await workflow_routes._audit_document_assignment(
            5, _flow(doc.document_uuid), mine
        )
    async with db_client.async_session() as session:
        event = (
            await session.execute(
                select(AuditEventModel).where(
                    AuditEventModel.organization_id == mine.org.id,
                    AuditEventModel.action == "knowledge.assignment_changed",
                )
            )
        ).scalar_one()
    assert event.target == "workflow:5"
    assert event.details == {"added": [doc.document_uuid], "removed": []}
    assert event.actor_user_id == mine.id


async def _search(org_id, uuids):
    return await db_client.search_similar_chunks(
        query_embedding=[0.0] * 1536,
        organization_id=org_id,
        limit=10,
        document_uuids=uuids,
    )


async def _with_vectors(doc, org_id):
    async with db_client.async_session() as session:
        await session.execute(
            text(
                "UPDATE knowledge_base_chunks SET embedding=CAST(:v AS vector), "
                "embedding_model='m' WHERE document_id=:d"
            ),
            {"v": "[" + ",".join(["0.1"] * 1536) + "]", "d": doc.id},
        )
        await session.execute(
            text(
                "UPDATE knowledge_base_documents SET full_text='whole text', total_chunks=2, "
                "retrieval_mode='full_document' WHERE id=:d"
            ),
            {"d": doc.id},
        )
        await session.commit()


@pytest.mark.asyncio
async def test_a_deleted_document_is_in_no_retrieval_path_and_comes_back_on_restore(
    tenants,
):
    mine, _ = tenants
    doc = await _document(mine)
    await _with_vectors(doc, mine.org.id)
    uuids = [doc.document_uuid]
    assert len(await _search(mine.org.id, uuids)) == 2
    assert len(await db_client.get_full_text_documents(mine.org.id, uuids)) == 1

    await db_client.delete_document(doc.document_uuid, mine.org.id)
    assert await _search(mine.org.id, uuids) == []
    assert await db_client.get_full_text_documents(mine.org.id, uuids) == []
    assert await db_client.get_model_picked_chunks(mine.org.id, uuids) == []
    assert await db_client.get_document_by_uuid(doc.document_uuid, mine.org.id) is None
    assert await db_client.get_documents_for_organization(mine.org.id) == []

    await db_client.restore_document(doc.document_uuid, mine.org.id)
    assert len(await _search(mine.org.id, uuids)) == 2


@pytest.mark.asyncio
async def test_another_organization_gets_nothing_from_any_retrieval_path(tenants):
    mine, other = tenants
    doc = await _document(mine)
    await _with_vectors(doc, mine.org.id)
    uuids = [doc.document_uuid]
    assert await _search(other.org.id, uuids) == []
    assert await db_client.get_full_text_documents(other.org.id, uuids) == []
    assert await db_client.get_model_picked_chunks(other.org.id, uuids) == []
    assert await db_client.get_document_by_uuid(doc.document_uuid, other.org.id) is None


@pytest.mark.asyncio
async def test_a_failed_reprocess_keeps_the_last_working_version_serving(tenants):
    mine, _ = tenants
    doc = await _document(mine, status="failed")
    await _with_vectors(doc, mine.org.id)
    await db_client.claim_document_for_reprocessing(doc.document_uuid, mine.org.id)

    async def download(_key, path):
        with open(path, "w") as f:
            f.write("new content")
        return True

    with (
        patch.object(processing.storage_fs, "adownload_file", download),
        patch.object(
            processing, "process_document", AsyncMock(side_effect=RuntimeError("bad"))
        ),
        pytest.raises(RuntimeError),
    ):
        await processing.process_knowledge_base_document(
            {},
            doc.id,
            f"knowledge_base/{mine.org.id}/x/policy.txt",
            mine.org.id,
            "x",
            128,
            "full_document",
        )
    row = await _row(doc.id)
    # The ingestion status says the update failed; the indexed version is untouched.
    assert row.processing_status == "failed"
    assert row.full_text == "whole text"
    assert await _chunk_count(doc.id) == 2
    assert len(await _search(mine.org.id, [doc.document_uuid])) == 2
    assert routes._has_live_content(row) is True
