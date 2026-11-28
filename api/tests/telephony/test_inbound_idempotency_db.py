"""The claim table under real concurrency: separate connections, real commits.

Everything else about idempotency is tested through the app with a rolled-back
test transaction. That cannot show what Postgres does when two connections race
for the same key, so these tests use committed rows on their own connections and
remove them afterwards.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import delete, text
from sqlalchemy.exc import IntegrityError

from api.db import db_client
from api.db.inbound_call_claim_client import InboundClaimLostError
from api.db.models import InboundCallClaimModel, OrganizationModel, UserModel


@pytest.fixture
async def org(setup_test_database):
    """A real, committed organization (and user) for the claim's foreign key.

    Depends on the session fixture that migrates the test database, which these
    tests would otherwise skip because they do not use the rolled-back session.
    """
    tag = uuid.uuid4().hex[:10]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"idem_u_{tag}")
    organization, _ = await db_client.get_or_create_organization_by_provider_id(
        f"idem_o_{tag}", user.id
    )
    yield organization
    async with db_client.async_session() as session:
        await session.execute(
            delete(InboundCallClaimModel).where(
                InboundCallClaimModel.organization_id == organization.id
            )
        )
        await session.commit()
    for model, key in ((OrganizationModel, organization.id), (UserModel, user.id)):
        try:
            async with db_client.async_session() as session:
                await session.execute(delete(model).where(model.id == key))
                await session.commit()
        except Exception:  # noqa: BLE001 - leftover rows are harmless, unique per run
            pass
    # These tests used the shared client's own pool (real connections). Close them
    # while their event loop is alive, instead of leaving them to be garbage
    # collected later with a noisy "Exception terminating connection".
    await db_client.engine.dispose()


def claim(org_id, call_id="CA1", provider="plivo", workflow_id=7, lease=30.0):
    return db_client.claim_inbound_call(
        organization_id=org_id,
        provider=provider,
        external_call_id=call_id,
        workflow_id=workflow_id,
        lease_seconds=lease,
    )


async def backdate(org_id, seconds=3600):
    async with db_client.async_session() as session:
        await session.execute(
            text(
                "UPDATE inbound_call_claims SET updated_at = now() - "
                "make_interval(secs => :s) WHERE organization_id = :o"
            ),
            {"s": seconds, "o": org_id},
        )
        await session.commit()


async def test_twenty_connections_racing_for_one_call_produce_one_owner(org):
    results = await asyncio.gather(*(claim(org.id) for _ in range(20)))

    owners = [c for c, is_owner in results if is_owner]
    assert len(owners) == 1
    assert len({c.id for c, _ in results}) == 1  # everyone sees the same row
    assert all(c.state == "claimed" and c.attempts == 1 for c, _ in results)
    async with db_client.async_session() as session:
        count = (
            await session.execute(
                text(
                    "SELECT count(*) FROM inbound_call_claims WHERE organization_id=:o"
                ),
                {"o": org.id},
            )
        ).scalar_one()
    assert count == 1


async def test_a_sequential_second_delivery_is_not_the_owner(org):
    first, first_owner = await claim(org.id)
    second, second_owner = await claim(org.id)
    assert (first_owner, second_owner) == (True, False)
    assert first.id == second.id


async def test_distinct_calls_providers_and_organizations_never_collide(org):
    other_user, _ = await db_client.get_or_create_user_by_provider_id(
        f"idem_u2_{uuid.uuid4().hex[:8]}"
    )
    other_org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"idem_o2_{uuid.uuid4().hex[:8]}", other_user.id
    )
    try:
        results = await asyncio.gather(
            claim(org.id, "SAME"),
            claim(org.id, "SAME", provider="twilio"),  # same id, other carrier
            claim(other_org.id, "SAME"),  # same id and carrier, other tenant
            claim(org.id, "DIFFERENT"),  # same caller, a second call
        )
        assert [owner for _, owner in results] == [True] * 4
        assert len({c.id for c, _ in results}) == 4
    finally:
        async with db_client.async_session() as session:
            await session.execute(
                delete(InboundCallClaimModel).where(
                    InboundCallClaimModel.organization_id == other_org.id
                )
            )
            await session.commit()


async def test_a_claim_whose_owner_died_is_taken_over_by_exactly_one(org):
    await claim(org.id)  # the owner claims, then "dies": no run, never settled
    await backdate(org.id)

    results = await asyncio.gather(*(claim(org.id, lease=30) for _ in range(12)))

    owners = [c for c, is_owner in results if is_owner]
    assert len(owners) == 1
    assert owners[0].attempts == 2
    assert all(c.attempts == 2 for c, _ in results)


async def test_a_claim_inside_its_lease_cannot_be_taken_over(org):
    await claim(org.id)
    again, owner = await claim(org.id, lease=30)
    assert owner is False and again.attempts == 1


async def test_only_a_claimed_row_can_be_taken_over(org):
    first, _ = await claim(org.id)
    await db_client.settle_inbound_call_claim(first.token, "rejected", "QUOTA_EXCEEDED")
    await backdate(org.id)
    again, owner = await claim(org.id)
    assert owner is False and again.state == "rejected" and again.attempts == 1


async def test_a_stale_owner_cannot_settle_what_a_newer_attempt_owns(org):
    old, _ = await claim(org.id)
    await backdate(org.id)
    new, owner = await claim(org.id)
    assert owner and new.attempts == 2

    assert await db_client.settle_inbound_call_claim(old.token, "failed") is False
    assert (await db_client.get_inbound_call_claim(old.id)).state == "claimed"
    assert await db_client.settle_inbound_call_claim(new.token, "failed") is True


async def test_a_stale_owner_cannot_create_a_run_after_a_takeover(org):
    user, _ = await db_client.get_or_create_user_by_provider_id(
        f"idem_u3_{uuid.uuid4().hex[:8]}"
    )
    workflow = await db_client.create_workflow(
        "w", {"nodes": [], "edges": []}, user.id, org.id
    )
    old, _ = await claim(org.id, workflow_id=workflow.id)
    await backdate(org.id)
    new, owner = await claim(org.id, workflow_id=workflow.id)
    assert owner

    with pytest.raises(InboundClaimLostError):
        await db_client.create_workflow_run(
            "r", workflow.id, "plivo", user.id, inbound_claim=old.token
        )
    async with db_client.async_session() as session:
        runs = (
            await session.execute(
                text("SELECT count(*) FROM workflow_runs WHERE workflow_id=:w"),
                {"w": workflow.id},
            )
        ).scalar_one()
    assert runs == 0  # the refused attempt left no run behind

    run = await db_client.create_workflow_run(
        "r", workflow.id, "plivo", user.id, inbound_claim=new.token
    )
    settled = await db_client.get_inbound_call_claim(new.id)
    assert (settled.state, settled.workflow_run_id) == ("run_created", run.id)
    # and the one claim can never own a second run
    with pytest.raises(InboundClaimLostError):
        await db_client.create_workflow_run(
            "r2", workflow.id, "plivo", user.id, inbound_claim=new.token
        )


async def test_a_database_error_that_is_not_a_duplicate_is_not_swallowed(
    setup_test_database,
):
    try:
        with pytest.raises(IntegrityError):  # no such organization: a foreign-key error
            await claim(2_000_000_000)
    finally:
        await db_client.engine.dispose()
