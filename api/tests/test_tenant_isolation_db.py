"""Journey E: two organizations on a real database. Every route that takes a record id
must answer "not found" (or nothing) for another organization's id, including the
lists, the reports and the external CRM connection."""

import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from api.app import app
from api.db import db_client
from api.db.crm_models import CrmConnectionModel
from api.services.auth.depends import get_user

pytestmark = pytest.mark.real_permissions


async def _owner(tag):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"iso_u_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"iso_o_{tag}", user.id
    )
    await db_client.add_user_to_organization(user.id, org.id, role="owner")
    await db_client.set_organization_member_role(user.id, org.id, "owner")
    return SimpleNamespace(
        id=user.id, email=None, selected_organization_id=org.id, is_superuser=False
    )


@pytest.fixture
async def two_orgs(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    a, b = await _owner(f"a{tag}"), await _owner(f"b{tag}")
    org = a.selected_organization_id
    definition = {"nodes": [], "edges": []}
    workflow = await db_client.create_workflow("A's agent", definition, a.id, org)
    run = await db_client.create_workflow_run(
        name="A's call",
        workflow_id=workflow.id,
        mode="textchat",
        user_id=a.id,
        initial_context={"caller_number": "+919876500100"},
    )
    credential = await db_client.create_credential(
        org, a.id, f"A key {tag}", "bearer_token", {"token": "a-secret-token"}
    )
    tool = await db_client.create_tool(
        org,
        a.id,
        f"A tool {tag}",
        {"type": "calculator", "schema_version": 1},
        category="calculator",
    )
    document_uuid = str(uuid.uuid4())
    await db_client.create_document(
        organization_id=org,
        created_by=a.id,
        filename="a.txt",
        file_size_bytes=1,
        file_hash=uuid.uuid4().hex,
        mime_type="text/plain",
        custom_metadata={"s3_key": f"knowledge_base/{org}/{document_uuid}/a.txt"},
        document_uuid=document_uuid,
        retrieval_mode="full_document",
    )
    connection = await db_client.crm_create(
        CrmConnectionModel,
        org,
        provider="zoho",
        status="connected",
        mode="hybrid",
        authority={"contact": "ringent"},
        tokens={"access_token": "a-zoho-token"},
    )
    yield SimpleNamespace(
        a=a,
        b=b,
        workflow=workflow.id,
        run=run.id,
        credential=credential.credential_uuid,
        tool=tool.tool_uuid,
        document=document_uuid,
        connection=connection.id,
    )
    # Other suites scan these tables (the encryption migration reads every credential),
    # so nothing made here may outlive the test.
    async with db_client.async_session() as session:
        for statement in (
            "DELETE FROM crm_connections WHERE organization_id = :o",
            "DELETE FROM external_credentials WHERE organization_id = :o",
            "DELETE FROM tools WHERE organization_id = :o",
            "DELETE FROM knowledge_base_documents WHERE organization_id = :o",
        ):
            await session.execute(text(statement), {"o": org})
        await session.commit()


async def _client(user):
    app.dependency_overrides[get_user] = lambda: user
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t/api/v1")


async def test_another_organization_reads_nothing_by_id(two_orgs):
    w = two_orgs
    async with await _client(w.b) as b:
        for path in (
            f"/workflow/fetch/{w.workflow}",
            f"/workflow/{w.workflow}/runs/{w.run}",
            f"/workflow/{w.workflow}/versions",
            f"/credentials/{w.credential}",
            f"/tools/{w.tool}",
            f"/knowledge-base/documents/{w.document}",
            f"/knowledge-base/documents/{w.document}/content",
            f"/crm/connections/{w.connection}/mappings",
        ):
            response = await b.get(path)
            assert response.status_code in (403, 404), (
                path,
                response.status_code,
                response.text[:200],
            )
        # Writes with A's ids are refused too.
        assert (await b.delete(f"/crm/connections/{w.connection}")).status_code == 404
        assert (
            await b.post(f"/crm/connections/{w.connection}/test")
        ).status_code == 404
        assert (await b.delete(f"/credentials/{w.credential}")).status_code == 404
        listed = (await b.get("/workflow/fetch")).text
        assert "A's agent" not in listed
        assert w.document not in (await b.get("/knowledge-base/documents")).text
        assert w.credential not in (await b.get("/credentials/")).text
        connections = (await b.get("/crm/connections")).json()
        assert connections["connections"] == []
        # Secrets never travel, even to their own organization.
    async with await _client(w.a) as a:
        own = await a.get("/crm/connections")
        assert own.json()["connections"] and "a-zoho-token" not in own.text
        cred = await a.get(f"/credentials/{w.credential}")
        assert cred.status_code == 200 and "a-secret-token" not in cred.text
    app.dependency_overrides.pop(get_user, None)
