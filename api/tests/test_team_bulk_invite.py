"""Bulk invites: each address checked on its own, one failure does not stop the rest."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient

from api.app import app
from api.services.auth import account, depends
from api.services.auth.account import AccountError
from api.services.auth.depends import get_user
from api.services.security import audit

USER = SimpleNamespace(
    id=1, email="owner@example.com", selected_organization_id=2, is_superuser=False
)


async def _post(json):
    app.dependency_overrides[get_user] = lambda: USER
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://t/api/v1"
        ) as c:
            return await c.post("/organizations/team/invites/bulk", json=json)
    finally:
        app.dependency_overrides.pop(get_user, None)


async def test_bulk_invite_reports_each_address(monkeypatch):
    monkeypatch.setattr(depends, "AUTH_PROVIDER", "local")

    async def create_invite(*, organization_id, inviter, email, role):
        if email.startswith("member"):
            raise AccountError(409, "This person is already a member of your team.")
        return SimpleNamespace(
            id=7,
            email=email,
            role=role,
            created_at=None,
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )

    with (
        patch.object(account, "create_invite", create_invite),
        patch.object(audit, "record", AsyncMock()) as record,
    ):
        r = await _post(
            {"emails": ["a@x.com", "member@x.com", "A@x.com"], "role": "front_desk"}
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["email"] for i in body["sent"]] == [
        "a@x.com"
    ]  # the repeat in capitals is one address
    assert body["failed"] == [
        {
            "email": "member@x.com",
            "error": "This person is already a member of your team.",
        }
    ]
    assert record.await_count == 1


async def test_bulk_invite_stops_when_the_inviter_may_not(monkeypatch):
    monkeypatch.setattr(depends, "AUTH_PROVIDER", "local")
    refuse = AsyncMock(
        side_effect=AccountError(403, "Only the team owner or an admin can do this.")
    )
    with patch.object(account, "create_invite", refuse):
        r = await _post({"emails": ["a@x.com", "b@x.com"], "role": "sales"})
    assert r.status_code == 403 and refuse.await_count == 1
    assert (await _post({"emails": ["a@x.com"], "role": "owner"})).status_code == 422
