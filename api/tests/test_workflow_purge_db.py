"""Deleted agents are removed for good after the retention period, on a real database.

Committed rows on the shared client's own connections, removed afterwards (the same way as the
inbound-claim tests), because the point is what Postgres does with the foreign keys.
"""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select, text

from api import constants
from api.db import db_client
from api.db.models import (
    CampaignModel,
    OrganizationModel,
    UserModel,
    WorkflowDefinitionModel,
    WorkflowModel,
    WorkflowRunModel,
)
from api.services.workflow import purge

DEFINITION = {"nodes": [], "edges": []}


@pytest.fixture
async def tenant(setup_test_database):
    tag = uuid.uuid4().hex[:10]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"purge_u_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"purge_o_{tag}", user.id
    )
    created: list[int] = []
    yield SimpleTenant(user, org, created)
    async with db_client.async_session() as session:
        if created:
            await session.execute(
                text(
                    "UPDATE workflows SET released_definition_id = NULL WHERE id = ANY(:ids)"
                ),
                {"ids": created},
            )
            await session.execute(
                delete(CampaignModel).where(CampaignModel.workflow_id.in_(created))
            )
            await session.execute(
                delete(WorkflowRunModel).where(
                    WorkflowRunModel.workflow_id.in_(created)
                )
            )
            await session.execute(
                delete(WorkflowDefinitionModel).where(
                    WorkflowDefinitionModel.workflow_id.in_(created)
                )
            )
            await session.execute(
                delete(WorkflowModel).where(WorkflowModel.id.in_(created))
            )
        await session.commit()
    for model, key in ((OrganizationModel, org.id), (UserModel, user.id)):
        try:
            async with db_client.async_session() as session:
                await session.execute(delete(model).where(model.id == key))
                await session.commit()
        except Exception:  # noqa: BLE001 - leftovers are unique per run
            pass
    await db_client.engine.dispose()


class SimpleTenant:
    def __init__(self, user, org, created):
        self.user, self.org, self.created = user, org, created

    async def agent(self, name="Agent", days_ago=None, runs=2):
        workflow = await db_client.create_workflow(
            name, DEFINITION, self.user.id, self.org.id
        )
        self.created.append(workflow.id)
        for i in range(runs):
            run = await db_client.create_workflow_run(
                f"run-{i}",
                workflow.id,
                "twilio",
                self.user.id,
                organization_id=self.org.id,
            )
            async with db_client.async_session() as session:
                await session.execute(
                    text(
                        "UPDATE workflow_runs SET recording_url = :r, transcript_url = :t WHERE id = :i"
                    ),
                    {"r": f"rec/{run.id}.wav", "t": f"txt/{run.id}.json", "i": run.id},
                )
                await session.commit()
        if days_ago is not None:
            await db_client.update_workflow_status(workflow.id, "archived", self.org.id)
            async with db_client.async_session() as session:
                await session.execute(
                    text(
                        "UPDATE workflows SET archived_at = now() - make_interval(days => :d) WHERE id = :i"
                    ),
                    {"d": days_ago, "i": workflow.id},
                )
                await session.commit()
        return workflow


async def exists(workflow_id):
    async with db_client.async_session() as session:
        return (
            await session.execute(
                select(WorkflowModel.id).where(WorkflowModel.id == workflow_id)
            )
        ).scalar() is not None


async def run_count(workflow_id):
    async with db_client.async_session() as session:
        return (
            await session.execute(
                text("SELECT count(*) FROM workflow_runs WHERE workflow_id = :i"),
                {"i": workflow_id},
            )
        ).scalar()


@pytest.fixture
def storage():
    deleted = []

    class Fs:
        async def adelete_file(self, key):
            deleted.append(key)
            return True

    with patch.object(purge, "get_storage_for_backend", lambda backend: Fs()):
        yield deleted


async def test_status_changes_set_and_clear_the_deletion_date(tenant):
    agent = await tenant.agent()
    assert agent.archived_at is None
    archived = await db_client.update_workflow_status(
        agent.id, "archived", tenant.org.id
    )
    first = archived.archived_at
    assert first is not None
    again = await db_client.update_workflow_status(agent.id, "archived", tenant.org.id)
    assert again.archived_at == first  # deleting twice does not restart the clock
    restored = await db_client.update_workflow_status(agent.id, "active", tenant.org.id)
    assert restored.archived_at is None


async def test_an_agent_past_the_window_is_removed_with_its_runs_and_files(
    tenant, storage
):
    agent = await tenant.agent(
        days_ago=constants.DELETED_AGENT_RETENTION_DAYS + 1, runs=2
    )
    removed = await purge.purge_expired_workflows()
    assert removed >= 1
    assert not await exists(agent.id)
    assert await run_count(agent.id) == 0
    assert len([k for k in storage if k.startswith(("rec/", "txt/"))]) >= 4


async def test_an_agent_inside_the_window_is_kept(tenant, storage):
    agent = await tenant.agent(days_ago=constants.DELETED_AGENT_RETENTION_DAYS - 2)
    await purge.purge_expired_workflows()
    assert await exists(agent.id)
    assert await run_count(agent.id) == 2
    assert storage == []


async def test_an_active_agent_is_never_removed_whatever_its_age(tenant, storage):
    agent = await tenant.agent(runs=1)
    await purge.purge_expired_workflows(now=datetime.now(UTC) + timedelta(days=3650))
    assert await exists(agent.id)


async def test_a_restored_agent_is_kept_even_if_it_was_listed_as_expired(
    tenant, storage
):
    agent = await tenant.agent(days_ago=constants.DELETED_AGENT_RETENTION_DAYS + 5)
    cutoff = datetime.now(UTC) - timedelta(days=constants.DELETED_AGENT_RETENTION_DAYS)
    ids = await db_client.list_expired_archived_workflow_ids(cutoff, 500)
    assert agent.id in ids
    await db_client.update_workflow_status(
        agent.id, "active", tenant.org.id
    )  # restored meanwhile
    assert await db_client.purge_workflow(agent.id, cutoff) is None
    assert await exists(agent.id)
    assert await run_count(agent.id) == 2


async def test_an_agent_used_by_a_campaign_is_skipped_not_removed(tenant, storage):
    agent = await tenant.agent(days_ago=constants.DELETED_AGENT_RETENTION_DAYS + 1)
    async with db_client.async_session() as session:
        session.add(
            CampaignModel(
                name="c",
                organization_id=tenant.org.id,
                workflow_id=agent.id,
                created_by=tenant.user.id,
                source_type="csv",
                source_id="x.csv",
            )
        )
        await session.commit()
    await purge.purge_expired_workflows()
    assert await exists(agent.id)
    assert await run_count(agent.id) == 2
    assert storage == []


async def test_other_organizations_agents_are_untouched(tenant, storage):
    expired = await tenant.agent(
        days_ago=constants.DELETED_AGENT_RETENTION_DAYS + 1, runs=1
    )
    other_user, _ = await db_client.get_or_create_user_by_provider_id(
        f"purge_x_{uuid.uuid4().hex[:8]}"
    )
    other_org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"purge_xo_{uuid.uuid4().hex[:8]}", other_user.id
    )
    keep = await db_client.create_workflow(
        "Keep", DEFINITION, other_user.id, other_org.id
    )
    tenant.created.append(keep.id)
    await purge.purge_expired_workflows()
    assert not await exists(expired.id)
    assert await exists(keep.id)


async def test_a_failure_removes_nothing_and_does_not_stop_the_other_agents(
    tenant, storage
):
    bad = await tenant.agent(
        days_ago=constants.DELETED_AGENT_RETENTION_DAYS + 1, runs=1
    )
    good = await tenant.agent(
        days_ago=constants.DELETED_AGENT_RETENTION_DAYS + 1, runs=1
    )
    real = db_client.purge_workflow

    async def flaky(workflow_id, cutoff):
        if workflow_id == bad.id:
            raise RuntimeError("database hiccup")
        return await real(workflow_id, cutoff)

    with patch.object(db_client, "purge_workflow", AsyncMock(side_effect=flaky)):
        await purge.purge_expired_workflows()
    assert await exists(bad.id) and await run_count(bad.id) == 1
    assert not await exists(good.id)


async def test_a_file_that_cannot_be_deleted_does_not_undo_the_removal(tenant):
    agent = await tenant.agent(
        days_ago=constants.DELETED_AGENT_RETENTION_DAYS + 1, runs=1
    )

    class Broken:
        async def adelete_file(self, key):
            raise OSError("storage down")

    with patch.object(purge, "get_storage_for_backend", lambda backend: Broken()):
        await purge.purge_expired_workflows()
    assert not await exists(agent.id)
