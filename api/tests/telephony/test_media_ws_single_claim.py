"""A telephony run accepts one media connection, and forged status is refused."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.app import app
from api.enums import WorkflowRunState
from api.routes.telephony import _handle_telephony_websocket


async def _make_run(db_session, slug: str):
    user, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", user.id
    )
    workflow = await db_session.create_workflow(
        name=slug,
        workflow_definition={"nodes": [], "edges": []},
        user_id=user.id,
        organization_id=org.id,
    )
    return await db_session.create_workflow_run(
        name=slug,
        workflow_id=workflow.id,
        mode="twilio",
        user_id=user.id,
        organization_id=org.id,
    )


async def test_initialized_run_can_be_claimed_only_once(db_session):
    run = await _make_run(db_session, "ws_claim")

    assert await db_session.claim_initialized_workflow_run(run.id) is True
    assert await db_session.claim_initialized_workflow_run(run.id) is False

    refreshed = await db_session.get_workflow_run_by_id(run.id)
    assert refreshed.state == WorkflowRunState.RUNNING.value


def test_no_status_route_is_keyed_on_a_bare_cloudonix_run_id():
    # Cloudonix does not sign callbacks, so a route keyed only on the
    # sequential run id would let anyone mark any organization's run complete.
    paths = {route.path for route in app.routes}

    assert "/api/v1/telephony/cloudonix/cdr" in paths
    assert not any("cloudonix/status-callback" in path for path in paths)


@pytest.mark.parametrize("claimed", [True, False])
async def test_media_socket_runs_only_when_it_wins_the_claim(claimed):
    websocket = AsyncMock()
    workflow_run = SimpleNamespace(
        id=501,
        workflow_id=33,
        mode="twilio",
        state=WorkflowRunState.INITIALIZED.value,
        initial_context={"provider": "twilio"},
        gathered_context={},
    )
    workflow = SimpleNamespace(id=33, organization_id=11, user_id=99)
    provider = SimpleNamespace(PROVIDER_NAME="twilio", handle_websocket=AsyncMock())

    with (
        patch("api.routes.telephony.db_client") as mock_db,
        patch(
            "api.routes.telephony.get_telephony_provider_for_run",
            new=AsyncMock(return_value=provider),
        ),
    ):
        mock_db.get_workflow_run = AsyncMock(return_value=workflow_run)
        mock_db.get_workflow = AsyncMock(return_value=workflow)
        mock_db.claim_initialized_workflow_run = AsyncMock(return_value=claimed)

        await _handle_telephony_websocket(websocket, 33, 11, 501)

    mock_db.claim_initialized_workflow_run.assert_awaited_once_with(501)
    assert provider.handle_websocket.await_count == (1 if claimed else 0)
    if not claimed:
        websocket.close.assert_awaited_once_with(
            code=4409, reason="Workflow run not available for connection"
        )
