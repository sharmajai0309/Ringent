# ruff: noqa: F401, F811  (fixtures imported from a sibling test module are used by name)
"""How many SQL statements an inbound call costs, and what must not be reused.

The budget below is the measured count after removing reads that repeated what
the same request had just loaded. It is a ceiling: a change that adds a statement
should say why. Counts are taken from SQLAlchemy's cursor event on the engine that
carries the test, so they include everything the dispatcher runs (the signature
check and the Redis slot are replaced by the same fakes as the dispatch tests).
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event

from api.routes import telephony as telephony_routes
from api.services.call_concurrency import CallConcurrencyLimitError
from api.tests.telephony.test_inbound_dispatch_business import fake_edges
from api.tests.telephony.test_inbound_idempotency import (
    a_number,
    claims_for,
    hook,
    quick_waits,
    quota,
    run_of,
    runs_for,
    serialized_db,
    slots,
)

FIRST_DELIVERY_BUDGET = 13
REDELIVERY_BUDGET = 10


@pytest.fixture
def statements(test_engine):
    seen = []

    def before(conn, cursor, statement, parameters, context, executemany):
        seen.append(" ".join(statement.split()))

    event.listen(test_engine.sync_engine, "before_cursor_execute", before)
    yield seen
    event.remove(test_engine.sync_engine, "before_cursor_execute", before)


@pytest.fixture
def workflow_reads(db_session, monkeypatch):
    """Count full workflow reads (each one is three statements)."""
    calls = []
    real = db_session.get_workflow

    async def counting(*args, **kwargs):
        calls.append(kwargs)
        return await real(*args, **kwargs)

    monkeypatch.setattr(db_session, "get_workflow", counting)
    return calls


# --- the budget --------------------------------------------------------------------------------


async def test_a_first_delivery_stays_within_its_statement_budget(
    test_client_factory,
    db_session,
    fake_edges,
    slots,
    quota,
    statements,
    workflow_reads,
):
    user, workflow_id = await a_number(db_session, "qb_first")
    async with test_client_factory(user) as client:
        statements.clear()
        workflow_reads.clear()
        response = await hook(client, call_uuid="qb-1")

    run_of(response)
    assert len(statements) <= FIRST_DELIVERY_BUDGET, "\n".join(statements)
    assert len(workflow_reads) == 1  # the route's read; run creation reuses it


async def test_a_redelivery_stays_within_its_statement_budget(
    test_client_factory, db_session, fake_edges, slots, quota, statements
):
    user, _ = await a_number(db_session, "qb_dup")
    async with test_client_factory(user) as client:
        await hook(client, call_uuid="qb-2")
        statements.clear()
        again = await hook(client, call_uuid="qb-2")

    run_of(again)
    assert len(statements) <= REDELIVERY_BUDGET, "\n".join(statements)
    assert not any("INSERT INTO workflow_runs" in s for s in statements)


async def test_a_redelivery_reads_only_the_runs_state_not_the_whole_run(
    test_client_factory, db_session, fake_edges, slots, quota, statements, monkeypatch
):
    full_reads = AsyncMock(side_effect=AssertionError("duplicate loaded the full run"))
    user, _ = await a_number(db_session, "qb_state")
    async with test_client_factory(user) as client:
        await hook(client, call_uuid="qb-3")
        monkeypatch.setattr(db_session, "get_workflow_run", full_reads)
        statements.clear()
        again = await hook(client, call_uuid="qb-3")

    run_of(again)
    runs = [s for s in statements if "FROM workflow_runs" in s]
    assert len(runs) == 1
    assert "logs" not in runs[0] and "initial_context" not in runs[0]


async def test_the_claim_costs_one_statement_for_a_new_call(
    test_client_factory, db_session, fake_edges, slots, quota, statements
):
    user, _ = await a_number(db_session, "qb_claim")
    async with test_client_factory(user) as client:
        statements.clear()
        await hook(client, call_uuid="qb-4")
    claim_statements = [s for s in statements if "inbound_call_claims" in s]
    # one to take it, one to attach the run in the same transaction that creates it
    assert [s.split()[0] for s in claim_statements] == ["INSERT", "UPDATE"]


# --- what is not reused --------------------------------------------------------------------------


async def test_a_workflow_from_another_organization_is_never_reused(
    db_session, monkeypatch
):
    mine = await a_number(db_session, "qb_mine")
    their_user, their_workflow_id = await a_number(db_session, "qb_theirs")
    loaded_for_them = await db_session.get_workflow(
        their_workflow_id, organization_id=their_user.selected_organization_id
    )
    reads = []
    real = db_session.get_workflow

    async def counting(*args, **kwargs):
        reads.append(kwargs)
        return await real(*args, **kwargs)

    monkeypatch.setattr(db_session, "get_workflow", counting)
    my_org = mine[0].selected_organization_id
    normalized = SimpleNamespace(
        call_id="x1",
        from_number="+1",
        to_number="+2",
        account_id="a",
        from_country=None,
        to_country=None,
        raw_data={},
        sip_call_id=None,
        sip_headers={},
    )

    # Their workflow object offered for my organization: refused, read again with MY scope.
    with pytest.raises(Exception) as caught:
        await telephony_routes._create_inbound_workflow_run(
            their_workflow_id,
            mine[0].id,
            my_org,
            "plivo",
            normalized,
            telephony_configuration_id=1,
            workflow=loaded_for_them,
        )
    assert reads == [{"organization_id": my_org}]
    assert "not found" in str(caught.value).lower()


async def test_a_workflow_for_a_different_id_is_not_reused(db_session, monkeypatch):
    user, workflow_id = await a_number(db_session, "qb_id")
    other = await _second_agent(db_session, user)
    wrong_one = await db_session.get_workflow(
        other, organization_id=user.selected_organization_id
    )
    reads = []
    real = db_session.get_workflow

    async def counting(*args, **kwargs):
        reads.append(args)
        return await real(*args, **kwargs)

    monkeypatch.setattr(db_session, "get_workflow", counting)
    normalized = SimpleNamespace(
        call_id="x2",
        from_number="+1",
        to_number="+2",
        account_id="a",
        from_country=None,
        to_country=None,
        raw_data={},
        sip_call_id=None,
        sip_headers={},
    )
    run_id = await telephony_routes._create_inbound_workflow_run(
        workflow_id,
        user.id,
        user.selected_organization_id,
        "plivo",
        normalized,
        telephony_configuration_id=1,
        workflow=wrong_one,
    )
    run = await db_session.get_workflow_run(
        run_id, organization_id=user.selected_organization_id
    )
    assert run.workflow_id == workflow_id  # the run belongs to the one asked for
    assert len(reads) == 1


async def _second_agent(db_session, user):
    from api.tests.telephony.test_inbound_dispatch_business import _agent

    return await _agent(db_session, user, name="Second Salon")


async def test_independent_calls_never_share_a_loaded_workflow(
    test_client_factory, db_session, fake_edges, slots, quota, workflow_reads
):
    user, workflow_id = await a_number(db_session, "qb_indep")
    async with test_client_factory(user) as client:
        workflow_reads.clear()
        await hook(client, call_uuid="ind-1")
        await hook(client, call_uuid="ind-2")
    # one read per call: nothing carried over from the first call to the second
    assert len(workflow_reads) == 2


async def test_a_workflow_edited_between_two_calls_is_seen_by_the_second(
    test_client_factory, db_session, fake_edges, slots, quota
):
    user, workflow_id = await a_number(db_session, "qb_edit")
    async with test_client_factory(user) as client:
        one = run_of(await hook(client, call_uuid="ed-1"))
        await db_session.update_workflow_status(
            workflow_id, "archived", user.selected_organization_id
        )
        two = await hook(client, call_uuid="ed-2")
    assert one and "STREAM" not in two.text  # the archived agent no longer answers


# --- concurrency stays independent ------------------------------------------------------------------


async def test_concurrent_legitimate_calls_each_get_their_own_run_and_slot(
    test_client_factory, serialized_db, fake_edges, slots, quota
):
    user, workflow_id = await a_number(serialized_db, "qb_conc")
    async with test_client_factory(user) as client:
        responses = await asyncio.gather(
            *(hook(client, call_uuid=f"conc-{i}") for i in range(12))
        )
    assert len({run_of(r) for r in responses}) == 12
    assert slots.acquired == 12 and quota.calls == 12
    assert await runs_for(serialized_db, workflow_id) == 12
    assert await claims_for(serialized_db, workflow_id) == 12


# --- failure at each boundary ----------------------------------------------------------------------------


async def test_a_database_error_taking_the_claim_allocates_nothing(
    test_client_factory, db_session, fake_edges, slots, quota, monkeypatch
):
    user, workflow_id = await a_number(db_session, "qb_claim_err")

    async def broken(**kwargs):
        raise ConnectionError("database went away")

    monkeypatch.setattr(db_session, "claim_inbound_call", broken)
    async with test_client_factory(user) as client:
        response = await hook(client, call_uuid="err-1")

    assert "STREAM" not in response.text
    assert slots.acquired == 0 and quota.calls == 0
    assert await runs_for(db_session, workflow_id) == 0


async def test_a_database_error_creating_the_run_returns_the_slot_and_fails_the_claim(
    test_client_factory, db_session, fake_edges, slots, quota, monkeypatch
):
    user, workflow_id = await a_number(db_session, "qb_run_err")

    async def broken(*args, **kwargs):
        raise ConnectionError("database went away")

    monkeypatch.setattr(db_session, "create_workflow_run", broken)
    async with test_client_factory(user) as client:
        response = await hook(client, call_uuid="err-2")

    assert "STREAM" not in response.text
    assert slots.acquired == 1 and slots.released == 1  # nothing stays held
    assert quota.calls == 0
    failed = await _count(
        db_session,
        "SELECT count(*) FROM inbound_call_claims WHERE state='failed' AND workflow_id=:w",
        w=workflow_id,
    )
    assert failed == 1


async def _count(db, sql, **params):
    from sqlalchemy import text

    async with db.async_session() as session:
        return (await session.execute(text(sql), params)).scalar_one()


async def test_cancelling_a_request_mid_setup_leaves_its_claim_recoverable(
    test_client_factory, db_session, fake_edges, slots, quota
):
    slots.hold = asyncio.Event()  # parked inside the slot call, after the claim
    user, workflow_id = await a_number(db_session, "qb_cancel")
    async with test_client_factory(user) as client:
        task = asyncio.create_task(hook(client, call_uuid="cancel-1"))
        while slots.acquired < 1:
            await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    state = await _count(
        db_session,
        "SELECT count(*) FROM inbound_call_claims WHERE state='claimed' AND workflow_id=:w",
        w=workflow_id,
    )
    assert state == 1  # still `claimed`: the lease hands it to the next delivery
    assert await runs_for(db_session, workflow_id) == 0


async def test_a_runs_state_is_only_visible_to_its_own_organization(db_session):
    user, workflow_id = await a_number(db_session, "qb_state_org")
    run = await db_session.create_workflow_run("r", workflow_id, "plivo", user.id)
    other_user, _ = await a_number(db_session, "qb_state_org_other")

    own = await db_session.get_workflow_run_state(run.id, user.selected_organization_id)
    other = await db_session.get_workflow_run_state(
        run.id, other_user.selected_organization_id
    )
    assert own == "initialized"
    assert other is None
