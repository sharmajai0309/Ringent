"""The pipeline entry reuses the workflow the call's socket handler just read.

Only the first lines of ``_run_pipeline_impl`` are exercised: the run is a stub
whose ``definition`` stops setup right after the workflow decision, which is the
next thing the function touches.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.services.pipecat import run_pipeline as run_pipeline_module


class StopSetup(Exception):
    pass


class RunStub(SimpleNamespace):
    @property
    def definition(self):
        raise StopSetup


def run_stub(workflow_id=5):
    return RunStub(
        workflow_id=workflow_id,
        is_completed=False,
        initial_context={},
        call_type="inbound",
    )


async def enter(workflow, *, organization_id=7, workflow_id=5, db_workflow=None):
    fake_db = SimpleNamespace(get_workflow=AsyncMock(return_value=db_workflow))
    with patch.object(run_pipeline_module, "db_client", fake_db):
        with patch.object(
            run_pipeline_module, "register_worker_active_call", create=True
        ):
            with pytest.raises(StopSetup):
                await run_pipeline_module._run_pipeline_impl(
                    transport=object(),
                    workflow_id=workflow_id,
                    workflow_run_id=99,
                    user_id=1,
                    workflow_run=run_stub(workflow_id),
                    organization_id=organization_id,
                    workflow=workflow,
                )
    return fake_db


async def test_a_workflow_for_this_organization_is_used_without_another_read():
    mine = SimpleNamespace(id=5, organization_id=7)
    db = await enter(mine)
    db.get_workflow.assert_not_awaited()


async def test_without_a_workflow_it_is_read_with_the_organization_scope():
    db = await enter(None, db_workflow=SimpleNamespace(id=5, organization_id=7))
    db.get_workflow.assert_awaited_once_with(5, organization_id=7)


async def test_another_organizations_workflow_is_discarded_and_read_again():
    theirs = SimpleNamespace(id=5, organization_id=8)
    db = await enter(theirs, db_workflow=SimpleNamespace(id=5, organization_id=7))
    db.get_workflow.assert_awaited_once_with(5, organization_id=7)


async def test_a_workflow_with_a_different_id_is_discarded_and_read_again():
    other = SimpleNamespace(id=6, organization_id=7)
    db = await enter(other, db_workflow=SimpleNamespace(id=5, organization_id=7))
    db.get_workflow.assert_awaited_once_with(5, organization_id=7)


async def test_without_an_organization_the_scoped_read_is_always_made():
    # the browser-call path scopes by user, so nothing is reused there
    mine = SimpleNamespace(id=5, organization_id=7)
    db = await enter(
        mine, organization_id=None, db_workflow=SimpleNamespace(id=5, organization_id=7)
    )
    db.get_workflow.assert_awaited_once_with(5, user_id=1)


async def test_a_missing_workflow_is_still_a_404():
    from fastapi import HTTPException

    fake_db = SimpleNamespace(get_workflow=AsyncMock(return_value=None))
    with patch.object(run_pipeline_module, "db_client", fake_db):
        with pytest.raises(HTTPException) as caught:
            await run_pipeline_module._run_pipeline_impl(
                transport=object(),
                workflow_id=5,
                workflow_run_id=99,
                user_id=1,
                workflow_run=run_stub(),
                organization_id=7,
            )
    assert caught.value.status_code == 404
