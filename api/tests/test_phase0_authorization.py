"""Who may do what with documents, on the real routes, and what an audit entry holds."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from api import constants
from api.app import app
from api.db import db_client
from api.routes import credentials as credential_routes
from api.routes import tool as tool_routes
from api.services.auth.depends import get_user
from api.services.auth.permissions import ROLES
from api.services.security import audit

DOC = "/api/v1/knowledge-base/documents/d-1"
EDITORS = {"owner", "admin", "developer", "manager"}
# Business roles read the knowledge they answer customers from (knowledge.read).
READERS = EDITORS | {"sales", "front_desk", "staff", "trainer"}

pytestmark = pytest.mark.real_permissions


@pytest.fixture
def as_role(monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)

    def become(role, provider="local"):
        monkeypatch.setattr(constants, "AUTH_PROVIDER", provider)
        monkeypatch.setattr(
            db_client, "get_organization_member_role", AsyncMock(return_value=role)
        )
        app.dependency_overrides[get_user] = lambda: SimpleNamespace(
            id=1,
            provider_id="p",
            email="a@example.com",
            selected_organization_id=2,
            is_superuser=False,
        )
        return client

    yield become
    app.dependency_overrides.pop(get_user, None)
    # Connections opened on the test client's own event loop must not reach the next test.
    db_client.engine.sync_engine.dispose(close=False)


CASES = [
    ("get", f"{DOC}/content", READERS),
    ("post", "/api/v1/knowledge-base/search", READERS | {"supervisor"}),
    ("delete", DOC, EDITORS),
    ("post", f"{DOC}/reprocess", EDITORS),
    ("post", f"{DOC}/restore", EDITORS),
    ("get", "/api/v1/knowledge-base/deleted", EDITORS),
    ("get", "/api/v1/knowledge-base/documents", set(ROLES)),
]


@pytest.mark.parametrize("provider", ["local", "stack"])
@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(("method", "url", "allowed"), CASES)
def test_document_routes_by_role_on_every_provider(
    as_role, provider, role, method, url, allowed
):
    client = as_role(role, provider)
    body = {"json": {"query": "x"}} if url.endswith("/search") else {}
    response = client.request(method, url, **body)
    assert (response.status_code != 403) == (role in allowed), response.text


@pytest.mark.parametrize("provider", ["local", "stack"])
def test_a_viewer_is_not_an_owner_on_any_provider(as_role, provider):
    client = as_role("viewer", provider)
    assert client.get("/api/v1/billing/ledger").status_code in (403, 404)
    assert client.post("/api/v1/credentials/", json={}).status_code == 403


@pytest.mark.parametrize("provider", ["local", "stack"])
def test_someone_with_no_membership_gets_nothing(as_role, provider):
    client = as_role(None, provider)
    assert client.get("/api/v1/knowledge-base/documents").status_code == 403


SECRET = "sk-live-very-secret"


@pytest.mark.asyncio
async def test_credential_changes_are_audited_without_the_secret():
    user = SimpleNamespace(id=1, selected_organization_id=2, email="a@example.com")
    credential = SimpleNamespace(
        credential_uuid="c-1",
        name="crm key",
        description=None,
        credential_type="bearer_token",
        created_at=None,
        updated_at=None,
    )
    record = AsyncMock()
    with (
        patch.object(audit, "record", record),
        patch.object(
            db_client, "create_credential", AsyncMock(return_value=credential)
        ),
        patch.object(
            db_client, "update_credential", AsyncMock(return_value=credential)
        ),
        patch.object(db_client, "delete_credential", AsyncMock(return_value=True)),
        patch.object(credential_routes, "build_credential_response", lambda c: c),
    ):
        await credential_routes.create_credential(
            credential_routes.CreateCredentialRequest(
                name="crm key",
                credential_type="bearer_token",
                credential_data={"token": SECRET},
            ),
            user,
        )
        await credential_routes.update_credential(
            "c-1",
            credential_routes.UpdateCredentialRequest(
                credential_data={"token": SECRET}
            ),
            user,
        )
        await credential_routes.delete_credential("c-1", user)
    assert [c.args[0] for c in record.await_args_list] == [
        audit.CREDENTIAL_CREATED,
        audit.CREDENTIAL_UPDATED,
        audit.CREDENTIAL_DELETED,
    ]
    assert SECRET not in str(record.await_args_list)
    assert all(c.kwargs["user"] is user for c in record.await_args_list)


@pytest.mark.asyncio
async def test_tool_archive_and_restore_are_audited():
    user = SimpleNamespace(id=1, selected_organization_id=2)
    record = AsyncMock()
    with (
        patch.object(audit, "record", record),
        patch.object(db_client, "archive_tool", AsyncMock(return_value=True)),
        patch.object(
            db_client,
            "unarchive_tool",
            AsyncMock(return_value=SimpleNamespace(name="t", tool_uuid="t-1")),
        ),
        patch.object(tool_routes, "build_tool_response", lambda t: t),
    ):
        await tool_routes.delete_tool("t-1", user)
        await tool_routes.unarchive_tool("t-1", user)
    assert [c.args[0] for c in record.await_args_list] == [
        audit.TOOL_ARCHIVED,
        audit.TOOL_RESTORED,
    ]


@pytest.fixture
def audit_log():
    record = AsyncMock()
    with patch.object(audit, "record", record):
        yield record


def _outcomes(record):
    return [
        (c.args[0], c.kwargs["outcome"], c.kwargs["details"]["status"])
        for c in record.await_args_list
    ]


def test_a_write_the_role_forbids_is_recorded_as_rejected(as_role, audit_log):
    client = as_role("viewer")
    assert client.delete("/api/v1/credentials/c-1").status_code == 403
    assert _outcomes(audit_log) == [("credential.change_not_applied", "rejected", 403)]


def test_a_missing_resource_is_recorded_as_rejected(as_role, audit_log):
    client = as_role("owner")
    with patch.object(db_client, "delete_credential", AsyncMock(return_value=False)):
        assert client.delete("/api/v1/credentials/c-1").status_code == 404
    assert _outcomes(audit_log) == [("credential.change_not_applied", "rejected", 404)]


def test_a_crash_is_recorded_as_failed_and_success_only_by_the_handler(
    as_role, audit_log
):
    client = as_role("owner")
    with patch.object(
        db_client, "delete_credential", AsyncMock(side_effect=RuntimeError)
    ):
        assert client.delete("/api/v1/credentials/c-1").status_code == 500
    assert _outcomes(audit_log) == [("credential.change_not_applied", "failed", 500)]

    audit_log.reset_mock()
    with patch.object(db_client, "delete_credential", AsyncMock(return_value=True)):
        assert client.delete("/api/v1/credentials/c-1").status_code == 200
    assert [c.args[0] for c in audit_log.await_args_list] == [audit.CREDENTIAL_DELETED]


def test_a_settings_write_says_what_happened_after_it_happened(as_role, audit_log):
    client = as_role("viewer")
    assert (
        client.post("/api/v1/organizations/telephony-configs", json={}).status_code
        == 403
    )
    action, outcome, status = _outcomes(audit_log)[0]
    assert (outcome, status) == ("rejected", 403)

    audit_log.reset_mock()
    client = as_role("owner")
    response = client.post(
        "/api/v1/organizations/telephony-configs",
        json={
            "name": "x",
            "provider": "not-a-provider",
            "credentials": {"secret": SECRET},
        },
    )
    assert response.status_code >= 400
    logged = _outcomes(audit_log)
    assert logged and logged[0][1] == (
        "failed" if response.status_code >= 500 else "rejected"
    )
    assert SECRET not in str(audit_log.await_args_list)


def test_reads_are_not_audited(as_role, audit_log):
    client = as_role("viewer")
    client.get("/api/v1/credentials/")
    assert audit_log.await_args_list == []
