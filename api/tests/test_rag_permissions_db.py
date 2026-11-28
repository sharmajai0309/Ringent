"""Direct API requests meet the same permission rules as the screens: a viewer cannot approve, upload or delete
knowledge documents, an owner of another organization gets "not found", and the owner can approve."""

import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from api.app import app
from api.db import db_client
from api.db.models import AuditEventModel, KnowledgeBaseDocumentModel
from api.services.auth.depends import get_user

pytestmark = pytest.mark.real_permissions


async def _member(tag, org_id, role):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"ragp_u_{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"ragp_u_{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
        platform_role=None,
    )


@pytest.fixture
async def world(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    owner, _ = await db_client.get_or_create_user_by_provider_id(f"ragp_o_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"ragp_org_{tag}", owner.id
    )
    stranger_user, _ = await db_client.get_or_create_user_by_provider_id(
        f"ragp_s_{tag}"
    )
    other, _ = await db_client.get_or_create_organization_by_provider_id(
        f"ragp_other_{tag}", stranger_user.id
    )
    a = SimpleNamespace(
        owner=await _member(f"own{tag}", org.id, "owner"),
        viewer=await _member(f"view{tag}", org.id, "viewer"),
        stranger=await _member(f"str{tag}", other.id, "owner"),
        org=org.id,
    )
    doc_uuid = str(uuid.uuid4())
    doc = await db_client.create_document(
        organization_id=org.id,
        created_by=a.owner.id,
        filename="offers.md",
        file_size_bytes=1,
        file_hash=uuid.uuid4().hex,
        mime_type="text/markdown",
        custom_metadata={},
        document_uuid=doc_uuid,
    )
    await db_client.set_document_security(
        doc.id, org.id, "quarantined", [{"rule": "override_instructions", "count": 1}]
    )
    a.doc = doc_uuid
    yield a
    async with db_client.async_session() as session:
        await session.execute(
            delete(KnowledgeBaseDocumentModel).where(
                KnowledgeBaseDocumentModel.organization_id.in_([org.id, other.id])
            )
        )
        await session.execute(
            delete(AuditEventModel).where(
                AuditEventModel.organization_id.in_([org.id, other.id])
            )
        )
        await session.commit()
    app.dependency_overrides.pop(get_user, None)


def _client(user):
    app.dependency_overrides[get_user] = lambda: user
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t/api/v1")


async def test_only_those_who_manage_knowledge_can_approve_and_only_in_their_organization(
    world,
):
    path = f"/knowledge-base/documents/{world.doc}/approve"
    async with _client(world.viewer) as c:
        assert (await c.post(path)).status_code == 403
        assert (
            await c.delete(f"/knowledge-base/documents/{world.doc}")
        ).status_code == 403
        assert (
            await c.post(
                "/knowledge-base/upload-url",
                json={"filename": "a.md", "mime_type": "text/markdown"},
            )
        ).status_code == 403
        listed = (await c.get("/knowledge-base/documents")).json()
        row = next(d for d in listed["documents"] if d["document_uuid"] == world.doc)
        assert row[
            "security_status"
        ] == "quarantined" and "override_instructions" in str(row["security_flags"])
    async with _client(world.stranger) as c:
        assert (await c.post(path)).status_code == 404
        assert world.doc not in str((await c.get("/knowledge-base/documents")).json())
    async with _client(world.owner) as c:
        response = await c.post(path)
        assert (
            response.status_code == 200
            and response.json()["security_status"] == "approved"
        )
