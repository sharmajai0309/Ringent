"""Writes to outside systems are not repeated by retries, on a real database."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select, text

from api.db import db_client
from api.db.external_operation_client import FAILED, SUCCEEDED, UNCERTAIN
from api.db.models import (
    ExternalOperationModel,
    WorkflowModel,
    WorkflowRunModel,
)
from api.services import external_operations as ops
from api.services.external_operations import OperationNotSent, run_once
from api.services.integrations.whatsapp import completion as whatsapp_completion
from api.services.workflow.tools import calendar as calendar_tool
from api.services.workflow.tools.calendar import CalendarError

pytestmark = pytest.mark.real_operation_log


@pytest.fixture
async def run(setup_test_database):
    tag = uuid.uuid4().hex[:10]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"op_u_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"op_o_{tag}", user.id
    )
    async with db_client.async_session() as session:
        workflow = WorkflowModel(
            name="ops", user_id=user.id, organization_id=org.id, workflow_definition={}
        )
        session.add(workflow)
        await session.flush()
        row = WorkflowRunModel(
            name="r", workflow_id=workflow.id, mode="stasis", initial_context={}
        )
        session.add(row)
        await session.flush()
        run_id, workflow_id = row.id, workflow.id
        await session.commit()
    yield SimpleNamespace(id=run_id, org=org.id, workflow=workflow_id)
    async with db_client.async_session() as session:
        await session.execute(
            text("DELETE FROM external_operations WHERE workflow_run_id=:r"),
            {"r": run_id},
        )
        await session.execute(
            text("DELETE FROM workflow_runs WHERE id=:r"), {"r": run_id}
        )
        await session.execute(
            text("DELETE FROM workflows WHERE id=:w"), {"w": workflow_id}
        )
        await session.commit()


def _call(run, write, *, window=None, kind="calendar_book", identity="slot-1"):
    return run_once(
        organization_id=run.org,
        workflow_run_id=run.id,
        kind=kind,
        identity=identity,
        write=write,
        window_secs=window,
    )


async def _row(run, kind="calendar_book", identity="slot-1"):
    key = ops.operation_key(run.id, kind, identity)
    async with db_client.async_session() as session:
        return (
            await session.execute(
                select(ExternalOperationModel).where(
                    ExternalOperationModel.organization_id == run.org,
                    ExternalOperationModel.operation_key == key,
                )
            )
        ).scalar_one_or_none()


@pytest.mark.asyncio
async def test_a_repeat_gets_the_stored_result_and_sends_nothing(run):
    write = AsyncMock(return_value={"status": "booked", "booking_uid": "b1"})
    assert (await _call(run, write))["booking_uid"] == "b1"
    assert (await _call(run, write))["booking_uid"] == "b1"
    assert write.await_count == 1
    assert (await _row(run)).status == SUCCEEDED


@pytest.mark.asyncio
async def test_the_stored_result_is_encrypted(run):
    secret = f"attendee-{uuid.uuid4().hex}"
    await _call(run, AsyncMock(return_value={"attendee_name": secret}))
    async with db_client.async_session() as session:
        raw = (
            await session.execute(
                text(
                    "SELECT result::text FROM external_operations WHERE workflow_run_id=:r"
                ),
                {"r": run.id},
            )
        ).scalar_one()
    assert secret not in raw and json.loads(raw)["__enc__"] == 2


@pytest.mark.asyncio
async def test_a_different_slot_or_run_is_a_new_request(run):
    write = AsyncMock(return_value={"status": "booked"})
    await _call(run, write, identity="slot-1")
    await _call(run, write, identity="slot-2")
    assert write.await_count == 2


@pytest.mark.asyncio
async def test_concurrent_requests_send_once(run):
    release = asyncio.Event()
    calls = []

    async def write():
        calls.append(1)
        await release.wait()
        return {"status": "booked"}

    tasks = [asyncio.create_task(_call(run, write)) for _ in range(5)]
    await asyncio.sleep(0.2)
    release.set()
    results = await asyncio.gather(*tasks)
    assert calls == [1]
    assert sum(r["status"] == "booked" for r in results) == 1
    assert sum(r["status"] == "uncertain" for r in results) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [httpx.ReadTimeout("slow"), httpx.ReadError("cut"), RuntimeError("?")]
)
async def test_no_answer_is_uncertain_and_is_never_sent_again(run, error):
    write = AsyncMock(side_effect=error)
    first = await _call(run, write)
    assert first["status"] == "uncertain" and "Do not try again" in first["error"]
    assert (await _row(run)).status == UNCERTAIN
    assert (await _call(run, write))["status"] == "uncertain"
    assert write.await_count == 1


@pytest.mark.asyncio
async def test_a_write_cancelled_by_the_deadline_counts_as_uncertain(run):
    started = asyncio.Event()

    async def write():
        started.set()
        await asyncio.sleep(30)

    task = asyncio.create_task(_call(run, write))
    await asyncio.wait_for(started.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=5)
    assert (await _row(run)).status == UNCERTAIN
    never = AsyncMock()
    assert (await _call(run, never))["status"] == "uncertain"
    never.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("no route"),
        OperationNotSent("down"),
    ],
)
async def test_a_write_that_certainly_never_left_may_be_tried_again(run, error):
    write = AsyncMock(side_effect=[error, {"status": "booked"}])
    with pytest.raises(type(error)):
        await _call(run, write)
    assert (await _row(run)).status == FAILED
    assert (await _call(run, write))["status"] == "booked"
    assert write.await_count == 2


@pytest.mark.asyncio
async def test_a_refusal_may_be_tried_again_and_a_5xx_may_not(run):
    refused = CalendarError("slot taken")
    write = AsyncMock(side_effect=[refused, {"status": "booked"}])
    with pytest.raises(CalendarError):
        await _call(run, write, identity="refused")
    assert (await _call(run, write, identity="refused"))["status"] == "booked"

    response = httpx.Response(503, json={})
    with pytest.raises(CalendarError) as caught:
        calendar_tool._json(response, "Booking")
    assert caught.value.definite_failure is False
    down = AsyncMock(side_effect=caught.value)
    assert (await _call(run, down, identity="down"))["status"] == "uncertain"
    assert (await _call(run, down, identity="down"))["status"] == "uncertain"
    assert down.await_count == 1


@pytest.mark.asyncio
async def test_http_tool_results_are_sorted_the_same_way(run):
    timed_out = AsyncMock(return_value={"status": "error", "outcome_unknown": True})
    assert (await _call(run, timed_out, identity="t"))["status"] == "uncertain"
    bad_request = AsyncMock(return_value={"status": "error", "status_code": 400})
    assert (await _call(run, bad_request, identity="b"))["status_code"] == 400
    assert (await _call(run, bad_request, identity="b"))["status_code"] == 400
    assert bad_request.await_count == 2


@pytest.mark.asyncio
async def test_a_worker_that_died_mid_write_leaves_it_uncertain_not_retried(run):
    key = ops.operation_key(run.id, "calendar_book", "slot-1")
    async with db_client.async_session() as session:
        session.add(
            ExternalOperationModel(
                organization_id=run.org,
                workflow_run_id=run.id,
                operation_key=key,
                kind="calendar_book",
                status="started",
                updated_at=datetime.now(UTC) - timedelta(minutes=10),
            )
        )
        await session.commit()
    write = AsyncMock()
    assert (await _call(run, write))["status"] == "uncertain"
    write.assert_not_awaited()
    assert (await _row(run)).status == UNCERTAIN


@pytest.mark.asyncio
async def test_a_write_still_running_elsewhere_is_not_started_again(run):
    key = ops.operation_key(run.id, "calendar_book", "slot-1")
    async with db_client.async_session() as session:
        session.add(
            ExternalOperationModel(
                organization_id=run.org,
                workflow_run_id=run.id,
                operation_key=key,
                kind="calendar_book",
                status="started",
                updated_at=datetime.now(UTC),
            )
        )
        await session.commit()
    write = AsyncMock()
    assert (await _call(run, write))["status"] == "uncertain"
    write.assert_not_awaited()
    assert (await _row(run)).status == "started"


@pytest.mark.asyncio
async def test_after_its_window_the_same_http_write_is_a_new_request(run):
    write = AsyncMock(return_value={"status": "success"})
    await _call(run, write, window=30, kind="http_tool")
    async with db_client.async_session() as session:
        await session.execute(
            text(
                "UPDATE external_operations SET updated_at=:t WHERE workflow_run_id=:r"
            ),
            {"t": datetime.now(UTC) - timedelta(seconds=60), "r": run.id},
        )
        await session.commit()
    await _call(run, write, window=30, kind="http_tool")
    assert write.await_count == 2


@pytest.mark.asyncio
async def test_a_redelivered_job_does_not_message_the_caller_twice(run, monkeypatch):
    send = AsyncMock(return_value={"message_id": "m1"})
    monkeypatch.setattr(whatsapp_completion, "send_template", send)
    monkeypatch.setattr(
        whatsapp_completion,
        "build_call_outcome",
        lambda *a: SimpleNamespace(
            phone_number="+911234567890",
            connected=True,
            disposition=None,
            as_context=lambda: {},
        ),
    )
    monkeypatch.setattr(whatsapp_completion, "disposition_matches", lambda *a: True)
    monkeypatch.setattr(whatsapp_completion, "body_parameters", lambda *a: [])
    node = {
        "id": "n1",
        "data": {
            "name": "Follow up",
            "whatsapp_enabled": True,
            "whatsapp_phone_number_id": "p",
            "whatsapp_access_token": "t",
            "whatsapp_template_name": "hello",
        },
    }
    context = SimpleNamespace(
        workflow_run_id=run.id,
        organization_id=run.org,
        workflow_run=SimpleNamespace(initial_context={}, gathered_context={}),
        public_token=None,
    )
    first = await whatsapp_completion.run_completion([node], context)
    second = await whatsapp_completion.run_completion([node], context)
    assert send.await_count == 1
    assert first == second
