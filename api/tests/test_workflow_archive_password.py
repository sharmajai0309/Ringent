"""Deleting (archiving) an agent asks for the account password; restoring does not."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.routes import workflow as routes
from api.utils.auth import hash_password


class _Db:
    def __init__(self):
        self.calls = []
        self.numbers = []

    async def list_active_addresses_for_inbound_workflow(
        self, workflow_id, organization_id
    ):
        return self.numbers

    async def update_workflow_status(self, workflow_id, status, organization_id):
        self.calls.append(status)
        raise ValueError("stop here")  # past the password check is all these tests need


@pytest.fixture
def db(monkeypatch):
    fake = _Db()
    monkeypatch.setattr(routes, "db_client", fake)

    async def _no_limit(_request):
        return None

    monkeypatch.setattr(routes.rate_limit, "per_ip", lambda _limit: _no_limit)
    return fake


def _user(password="right-pass-1"):
    return SimpleNamespace(
        password_hash=hash_password(password) if password else None,
        selected_organization_id=1,
    )


async def _call(status, password, user):
    request = routes.UpdateWorkflowStatusRequest(status=status, password=password)
    return await routes.update_workflow_status(7, request, SimpleNamespace(), user)


@pytest.mark.asyncio
@pytest.mark.parametrize("given", [None, "", "wrong-pass"])
async def test_archive_without_the_right_password_is_refused(db, given):
    with pytest.raises(HTTPException) as e:
        await _call("archived", given, _user())
    assert e.value.status_code == 403
    assert db.calls == []


@pytest.mark.asyncio
async def test_archive_with_the_right_password_goes_through(db):
    with pytest.raises(HTTPException) as e:  # the fake db then stops with a 404
        await _call("archived", "right-pass-1", _user())
    assert e.value.status_code == 404
    assert db.calls == ["archived"]


async def _bulk(ids, password, user):
    request = routes.BulkArchiveWorkflowsRequest(workflow_ids=ids, password=password)
    return await routes.bulk_archive_workflows(request, SimpleNamespace(), user)


@pytest.mark.asyncio
@pytest.mark.parametrize("given", [None, "", "wrong-pass"])
async def test_bulk_delete_without_the_right_password_deletes_nothing(db, given):
    with pytest.raises(HTTPException) as e:
        await _bulk([7, 8], given, _user())
    assert e.value.status_code == 403
    assert db.calls == []


@pytest.mark.asyncio
async def test_bulk_delete_checks_the_password_once_and_reports_each_agent(monkeypatch):
    archived, checks = [], []

    class Db:
        async def list_active_addresses_for_inbound_workflow(
            self, workflow_id, organization_id
        ):
            assert organization_id == 1
            return ["+911234"] if workflow_id == 8 else []

        async def update_workflow_status(self, workflow_id, status, organization_id):
            assert (status, organization_id) == ("archived", 1)
            if workflow_id == 9:
                raise ValueError("another organization's agent")
            archived.append(workflow_id)

    async def limit(_request):
        checks.append(1)

    monkeypatch.setattr(routes, "db_client", Db())
    monkeypatch.setattr(routes.rate_limit, "per_ip", lambda _limit: limit)

    result = await _bulk([7, 8, 9, 7, 10], "right-pass-1", _user())

    assert len(checks) == 1
    assert archived == [7, 10]
    assert result.archived == [7, 10]
    assert [s.id for s in result.skipped] == [8, 9]
    assert "+911234" in result.skipped[0].reason


@pytest.mark.asyncio
async def test_restore_needs_no_password(db):
    with pytest.raises(HTTPException) as e:
        await _call("active", None, _user())
    assert e.value.status_code == 404
    assert db.calls == ["active"]


@pytest.mark.asyncio
async def test_account_without_a_password_is_not_asked(db):
    with pytest.raises(HTTPException) as e:
        await _call("archived", None, _user(password=None))
    assert e.value.status_code == 404
    assert db.calls == ["archived"]


@pytest.mark.asyncio
async def test_an_agent_that_answers_a_number_cannot_be_archived(db):
    db.numbers = ["+911234567890"]
    with pytest.raises(HTTPException) as e:
        await _call("archived", "right-pass-1", _user())
    assert e.value.status_code == 409
    assert "+911234567890" in e.value.detail
    assert db.calls == []


@pytest.mark.asyncio
async def test_an_agent_with_a_number_can_still_be_restored(db):
    db.numbers = ["+911234567890"]
    with pytest.raises(HTTPException):
        await _call("active", None, _user())
    assert db.calls == ["active"]
