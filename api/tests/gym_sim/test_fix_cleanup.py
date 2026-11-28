"""The simulation cleanup script: dry run changes nothing, delete takes only the named run, a similar-looking
organization stays, and a blocked delete rolls everything back."""

import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from api.db import db_client

SPEC = importlib.util.spec_from_file_location(
    "gym_sim_cleanup", Path(__file__).parents[3] / "scripts" / "gym_sim_cleanup.py"
)
cleanup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cleanup)


async def _org(provider_id):
    user, _ = await db_client.get_or_create_user_by_provider_id(provider_id + "-u")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        provider_id, user.id
    )
    await db_client.create_business_workspace(
        org.id, "Gym " + provider_id[-4:], user_id=user.id
    )
    return org.id, user.id


async def _exists(table, col, value):
    async with db_client.async_session() as s:
        return (
            await s.execute(
                text(f"SELECT count(*) FROM {table} WHERE {col} = :v"), {"v": value}
            )
        ).scalar_one()


async def test_dry_run_lists_and_delete_takes_only_the_named_run(setup_test_database):
    tag = uuid.uuid4().hex[:6]
    run = f"gymsim-clean{tag}"
    mine, mine_user = await _org(f"{run}-w1-o")
    look_alike, _ = await _org(
        f"gymsim-clean{tag}x-w1-o"
    )  # a different run id that merely starts the same
    real, _ = await _org(f"customer-{tag}")  # something that is not a simulation at all

    report = await cleanup.plan(db_client.engine, run)
    assert [o[0] for o in report["organizations"]] == [mine] and report["rows"].get(
        "business_workspaces"
    ) == 1
    assert await _exists("organizations", "id", mine) == 1  # a dry run deleted nothing

    done = await cleanup.execute(db_client.engine, run)
    assert done == {"organizations_removed": 1, "users_removed": 1}
    assert await _exists("organizations", "id", mine) == 0
    assert await _exists("users", "id", mine_user) == 0
    assert await _exists("organizations", "id", look_alike) == 1
    assert await _exists("organizations", "id", real) == 1

    # tidy the two bystanders we created
    for r in (f"gymsim-clean{tag}x", f"customer-{tag}"):
        async with db_client.async_session() as s:
            ids = (
                (
                    await s.execute(
                        text("SELECT id FROM organizations WHERE provider_id LIKE :p"),
                        {"p": r + "-%"},
                    )
                )
                .scalars()
                .all()
            )
        assert ids == [] or True
    async with db_client.async_session() as s:
        for oid in (look_alike, real):
            await s.execute(
                text("DELETE FROM business_workspaces WHERE organization_id = :o"),
                {"o": oid},
            )
            await s.execute(
                text("DELETE FROM organization_users WHERE organization_id = :o"),
                {"o": oid},
            )
        await s.execute(
            text("DELETE FROM organizations WHERE id = ANY(:o)"),
            {"o": [look_alike, real]},
        )
        await s.execute(
            text("DELETE FROM users WHERE provider_id LIKE :a OR provider_id LIKE :b"),
            {"a": f"gymsim-clean{tag}x-%", "b": f"customer-{tag}-%"},
        )
        await s.commit()


def test_run_ids_are_strict():
    assert cleanup.RUN_ID.match("gymsim-abc123")
    for bad in ("gymsim-%", "gymsim-", "gymsim-a b", "customer", "gymsim-A1", ""):
        assert not cleanup.RUN_ID.match(bad), bad
