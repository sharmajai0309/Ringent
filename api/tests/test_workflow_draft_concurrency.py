"""Concurrent draft saves for one workflow must end with exactly one draft."""

import asyncio
import uuid

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.db import db_client
from api.db.models import (
    OrganizationModel,
    UserModel,
    WorkflowDefinitionModel,
    WorkflowModel,
)


@pytest.fixture
async def workflow_id(setup_test_database):
    """A committed workflow, reached through real independent connections."""
    engine = create_async_engine(setup_test_database)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    old_engine, old_session = db_client.engine, db_client.async_session
    db_client.engine, db_client.async_session = engine, factory

    async with factory() as session:
        org = OrganizationModel(provider_id=f"draft-race-{uuid.uuid4().hex}")
        session.add(org)
        await session.flush()
        user = UserModel(
            provider_id=f"draft-race-{uuid.uuid4().hex}",
            selected_organization_id=org.id,
        )
        session.add(user)
        await session.commit()
    workflow = await db_client.create_workflow(
        name="draft-race",
        workflow_definition={"nodes": [], "edges": []},
        user_id=user.id,
        organization_id=org.id,
    )

    yield workflow.id

    async with factory() as session:
        await session.execute(
            update(WorkflowModel)
            .where(WorkflowModel.id == workflow.id)
            .values(released_definition_id=None)
        )
        await session.execute(
            delete(WorkflowDefinitionModel).where(
                WorkflowDefinitionModel.workflow_id == workflow.id
            )
        )
        await session.execute(
            delete(WorkflowModel).where(WorkflowModel.id == workflow.id)
        )
        await session.execute(delete(UserModel).where(UserModel.id == user.id))
        await session.execute(
            delete(OrganizationModel).where(OrganizationModel.id == org.id)
        )
        await session.commit()
    db_client.engine, db_client.async_session = old_engine, old_session
    await engine.dispose()


async def _warm_connections(count: int) -> None:
    # A cold pool hands out one connection while the rest are still being
    # opened, which runs the saves one after another and hides the race.
    async def ping():
        async with db_client.async_session() as session:
            await session.execute(select(1))
            await asyncio.sleep(0.05)

    await asyncio.gather(*(ping() for _ in range(count)))


async def test_concurrent_first_saves_create_one_draft(workflow_id):
    await _warm_connections(8)
    await asyncio.gather(
        *(
            db_client.save_workflow_draft(
                workflow_id, workflow_definition={"nodes": [], "edges": [], "n": n}
            )
            for n in range(8)
        )
    )

    async with db_client.async_session() as session:
        versions = (
            await session.execute(
                select(
                    WorkflowDefinitionModel.status,
                    WorkflowDefinitionModel.version_number,
                ).where(WorkflowDefinitionModel.workflow_id == workflow_id)
            )
        ).all()

    assert sorted(versions) == [("draft", 2), ("published", 1)]
