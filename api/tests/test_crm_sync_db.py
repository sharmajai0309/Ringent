"""External CRM sync with Zoho's API mocked at the HTTP layer, on a real database: the
outbox, links, retries, conflicts, token refresh, disconnect and the OAuth callback. The
mock follows Zoho v8's documented shapes; it is not evidence that a real Zoho org works."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from api.app import app
from api.db import db_client
from api.db.business_context import set_business
from api.db.crm_client import ALL_RECORDS
from api.db.crm_models import CrmConnectionModel, CrmExternalLinkModel, CrmSyncJobModel
from api.routes import crm_connections
from api.services.auth.depends import get_user
from api.services.crm import operations, sync, zoho
from api.services.crm.operations import Actor
from api.utils.auth import create_purpose_token

pytestmark = pytest.mark.real_permissions

ACCESS = "zoho-access-token-value"
REFRESH = "zoho-refresh-token-value"


class FakeZoho:
    """Answers like Zoho v8 and records what it was asked."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.search_result: list[dict] = []
        self.fail_with: int | None = None
        self.modified = "2020-01-01T00:00:00+00:00"
        self.next_id = 5000

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        if self.fail_with:
            return httpx.Response(self.fail_with, json={"code": "LIMIT_REACHED"})
        path = request.url.path
        if path.endswith("/oauth/v2/token"):
            form = parse_qs(request.content.decode())
            if form.get("grant_type") == ["refresh_token"]:
                return httpx.Response(
                    200, json={"access_token": "refreshed-access", "expires_in": 3600}
                )
            return httpx.Response(
                200,
                json={
                    "access_token": ACCESS,
                    "refresh_token": REFRESH,
                    "api_domain": "https://www.zohoapis.in",
                    "expires_in": 3600,
                },
            )
        if path.endswith("/oauth/v2/token/revoke"):
            return httpx.Response(200, json={"status": "success"})
        if path.endswith("/search"):
            return (
                httpx.Response(200, json={"data": self.search_result})
                if self.search_result
                else httpx.Response(204)
            )
        if path.endswith("/upsert"):
            self.next_id += 1
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "status": "success",
                            "action": "insert",
                            "details": {"id": str(self.next_id)},
                        }
                    ]
                },
            )
        if path.endswith("/Notes"):
            return httpx.Response(
                201, json={"data": [{"status": "success", "details": {"id": "9001"}}]}
            )
        if request.method == "PUT":
            return httpx.Response(
                200, json={"data": [{"status": "success", "details": {}}]}
            )
        if request.method == "GET" and "/users" in path:
            return httpx.Response(200, json={"users": [{"id": "1"}]})
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": path.rsplit("/", 1)[-1], "Modified_Time": self.modified}
                    ]
                },
            )
        return httpx.Response(404)


@pytest.fixture
async def setup(setup_test_database, monkeypatch):
    fake = FakeZoho()
    monkeypatch.setattr(zoho, "_transport", lambda: httpx.MockTransport(fake))
    monkeypatch.setattr(sync, "_enqueue", AsyncMock())
    monkeypatch.setenv("ZOHO_CLIENT_ID", "cid")
    monkeypatch.setenv("ZOHO_CLIENT_SECRET", "csecret")
    monkeypatch.setenv(
        "ZOHO_REDIRECT_URI",
        "http://localhost:8000/api/v1/crm/connections/zoho/callback",
    )
    tag = uuid.uuid4().hex[:8]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"crms_u_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"crms_o_{tag}", user.id
    )
    await db_client.add_user_to_organization(user.id, org.id, role="owner")
    await db_client.set_organization_member_role(user.id, org.id, "owner")
    owner = SimpleNamespace(
        id=user.id, email=None, selected_organization_id=org.id, is_superuser=False
    )
    business = await db_client.create_business_workspace(
        org.id, "Sync Business", user_id=user.id
    )
    set_business(business.id)  # the tests act inside this business
    yield SimpleNamespace(fake=fake, org=org.id, owner=owner, business=business.id)
    set_business(None)
    async with db_client.async_session() as session:
        for table in (
            "crm_sync_jobs",
            "crm_external_links",
            "crm_field_mappings",
            "crm_connections",
            "crm_activities",
            "crm_contacts",
            "business_workspace_members",
            "business_workspaces",
        ):
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id = :o"), {"o": org.id}
            )
        await session.execute(
            text("DELETE FROM audit_events WHERE organization_id = :o"), {"o": org.id}
        )
        await session.commit()


async def _connect(org, mode="hybrid", expires_in=timedelta(hours=1)):
    return await db_client.crm_create(
        CrmConnectionModel,
        org,
        provider="zoho",
        status="connected",
        mode=mode,
        authority=sync.default_authority(mode),
        tokens={
            "access_token": ACCESS,
            "refresh_token": REFRESH,
            "expires_at": (datetime.now(UTC) + expires_in).isoformat(),
        },
        api_domain="https://www.zohoapis.in",
        accounts_server="https://accounts.zoho.in",
    )


async def _jobs(org):
    return await db_client.crm_list(
        CrmSyncJobModel, org, order_by=(CrmSyncJobModel.id,)
    )


async def test_a_change_syncs_once_and_links_the_record(setup):
    await _connect(setup.org)
    contact = await operations.create_contact(
        setup.org, Actor("user", setup.owner.id), name="Asha", phone="9876511111"
    )
    [job] = await _jobs(setup.org)
    assert job.status == "pending" and job.operation == "upsert_contact"
    # The same version queued again is the same job.
    await sync.contact_changed(setup.org, contact)
    assert len(await _jobs(setup.org)) == 1

    assert await sync.process_job(job.id) == "succeeded"
    assert await sync.process_job(job.id) == "skipped"
    assert [m for m, p in setup.fake.calls].count("POST") == 1  # one upsert, never two
    links = await db_client.crm_list(CrmExternalLinkModel, setup.org)
    assert [(lnk.local_id, lnk.external_id, lnk.external_module) for lnk in links] == [
        (contact.id, "5001", "Leads")
    ]

    updated = await operations.update_contact(
        setup.org,
        Actor("user", setup.owner.id),
        contact.id,
        ALL_RECORDS,
        {"interest": "Yoga"},
    )
    job2 = (await _jobs(setup.org))[-1]
    assert job2.id != job.id and await sync.process_job(job2.id) == "succeeded"
    assert ("PUT", "/crm/v8/Leads/5001") in setup.fake.calls
    assert updated.interest == "Yoga"

    note = await operations.add_note(
        setup.org, Actor("user", setup.owner.id), contact.id, ALL_RECORDS, "Called back"
    )
    note_job = (await _jobs(setup.org))[-1]
    assert (
        note_job.local_id == note.id
        and await sync.process_job(note_job.id) == "succeeded"
    )
    assert ("POST", "/crm/v8/Leads/5001/Notes") in setup.fake.calls


async def test_an_existing_zoho_record_is_linked_not_duplicated(setup):
    await _connect(setup.org)
    setup.fake.search_result = [{"id": "777", "Last_Name": "Asha"}]
    await operations.create_contact(
        setup.org, Actor("user"), name="Asha", phone="9876511112"
    )
    [job] = await _jobs(setup.org)
    assert await sync.process_job(job.id) == "succeeded"
    assert not any(p.endswith("/upsert") for _, p in setup.fake.calls)
    assert (await _jobs(setup.org))[0].external_id == "777"
    setup.fake.search_result = [{"id": "1"}, {"id": "2"}]
    await operations.create_contact(
        setup.org, Actor("user"), name="Two", phone="9876511113"
    )
    job2 = (await _jobs(setup.org))[-1]
    assert await sync.process_job(job2.id) == "conflict"


async def test_rate_limit_retries_then_fails_visibly(setup):
    await _connect(setup.org)
    await operations.create_contact(
        setup.org, Actor("user"), name="Asha", phone="9876511114"
    )
    [job] = await _jobs(setup.org)
    setup.fake.fail_with = 429
    assert await sync.process_job(job.id) == "pending"
    [job] = await _jobs(setup.org)
    assert job.next_attempt_at > datetime.now(UTC) and "429" in job.last_error
    setup.fake.fail_with = 400
    assert await sync.process_job(job.id) == "failed"
    setup.fake.fail_with = None
    retried = await sync.retry(setup.org, job.id)
    assert retried.status == "pending"
    assert await sync.process_job(job.id) == "succeeded"


async def test_zoho_authoritative_changes_are_not_overwritten(setup):
    await _connect(setup.org, mode="external_only")
    contact = await operations.create_contact(
        setup.org, Actor("user"), name="Asha", phone="9876511115"
    )
    assert await sync.process_job((await _jobs(setup.org))[0].id) == "succeeded"
    setup.fake.modified = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    await operations.update_contact(
        setup.org, Actor("user"), contact.id, ALL_RECORDS, {"interest": "Boxing"}
    )
    job = (await _jobs(setup.org))[-1]
    assert await sync.process_job(job.id) == "conflict"
    assert not any(m == "PUT" for m, _ in setup.fake.calls)
    await sync.retry(setup.org, job.id, "keep_ringent")
    assert await sync.process_job(job.id) == "succeeded"
    assert any(m == "PUT" for m, _ in setup.fake.calls)


async def test_expired_token_is_refreshed_and_stored_encrypted(setup):
    connection = await _connect(setup.org, expires_in=timedelta(seconds=-5))
    await operations.create_contact(
        setup.org, Actor("user"), name="Asha", phone="9876511116"
    )
    assert await sync.process_job((await _jobs(setup.org))[0].id) == "succeeded"
    saved = await db_client.crm_get(CrmConnectionModel, setup.org, connection.id)
    assert (
        saved.tokens["access_token"] == "refreshed-access"
        and saved.tokens["refresh_token"] == REFRESH
    )
    async with db_client.async_session() as session:
        raw = (
            await session.execute(
                text("SELECT tokens::text FROM crm_connections WHERE id = :i"),
                {"i": connection.id},
            )
        ).scalar_one()
    assert "refreshed-access" not in raw and REFRESH not in raw


async def test_disconnect_keeps_ringent_data_and_cancels_the_queue(setup):
    connection = await _connect(setup.org)
    contact = await operations.create_contact(
        setup.org, Actor("user"), name="Asha", phone="9876511117"
    )
    await sync.disconnect(setup.org, connection.id)
    assert ("POST", "/oauth/v2/token/revoke") in setup.fake.calls
    saved = await db_client.crm_get(CrmConnectionModel, setup.org, connection.id)
    assert saved.tokens is None and saved.status == "disconnected"
    assert [j.status for j in await _jobs(setup.org)] == ["cancelled"]
    assert await db_client.get_crm_contact(setup.org, contact.id) is not None


async def test_oauth_callback_and_redaction(setup):
    app.dependency_overrides[get_user] = lambda: setup.owner
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://t/api/v1"
        ) as c:
            r = await c.post("/crm/connections/zoho/authorize", json={"mode": "hybrid"})
            assert r.status_code == 200
            url = urlsplit(r.json()["url"])
            assert (
                url.hostname == "accounts.zoho.in" and "csecret" not in r.json()["url"]
            )
            state = parse_qs(url.query)["state"][0]
            evil = await c.post(
                "/crm/connections/zoho/authorize",
                json={"accounts_server": "https://evil.example"},
            )
            assert evil.status_code == 400

            bad = await c.get(
                "/crm/connections/zoho/callback",
                params={"state": "forged", "code": "x"},
            )
            assert bad.status_code == 302 and "crm_error" in bad.headers["location"]
            ssrf = await c.get(
                "/crm/connections/zoho/callback",
                params={
                    "state": state,
                    "code": "x",
                    "accounts-server": "https://169.254.169.254",
                },
            )
            assert "crm_error" in ssrf.headers["location"]
            assert not any("169.254" in p for _, p in setup.fake.calls)

            ok = await c.get(
                "/crm/connections/zoho/callback",
                params={
                    "state": state,
                    "code": "grant",
                    "accounts-server": "https://accounts.zoho.in",
                },
            )
            assert "crm_connected=zoho" in ok.headers["location"], ok.headers[
                "location"
            ]
            listed = await c.get("/crm/connections")
            body = json.dumps(listed.json())
            assert listed.json()["connections"][0]["status"] == "connected"
            assert ACCESS not in body and REFRESH not in body and "tokens" not in body

            # A state minted for another organization's member does nothing here.
            other = create_purpose_token(
                crm_connections.OAUTH_PURPOSE,
                timedelta(minutes=5),
                org=999999,
                uid=setup.owner.id,
            )
            r = await c.get(
                "/crm/connections/zoho/callback",
                params={"state": other, "code": "grant"},
            )
            assert "crm_error" in r.headers["location"]
    finally:
        app.dependency_overrides.pop(get_user, None)


async def test_zoho_hosts_are_checked():
    assert (
        zoho.accounts_origin("https://accounts.zoho.eu") == "https://accounts.zoho.eu"
    )
    assert zoho.api_origin("www.zohoapis.com.au") == "https://www.zohoapis.com.au"
    for bad in (
        "https://accounts.zoho.in.evil.com",
        "http://accounts.zoho.in",
        "https://accounts.zoho.in:8443",
        "https://zohoapis.in@evil.com",
    ):
        with pytest.raises(zoho.ZohoError):
            zoho.accounts_origin(bad) if "accounts" in bad else zoho.api_origin(bad)
