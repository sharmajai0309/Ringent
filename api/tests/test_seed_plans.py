"""scripts/seed_plans.py: a dry run by default, creates only what is missing, never overwrites an edited plan
unless asked, and refuses to write to a non-local target without the database name being confirmed."""

import importlib.util
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from api.db import db_client

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_plans.py"


@pytest.fixture
def seed():
    spec = importlib.util.spec_from_file_location("seed_plans_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
async def tagged(seed, monkeypatch, setup_test_database):
    """Two plans under codes of their own, so the real plan codes in the test database are never touched."""
    tag = uuid.uuid4().hex[:8]
    plans = [
        {
            "code": f"s{tag}a",
            "name": "A",
            "price_minor": 100,
            "limits": {"included_minutes": 1},
            "sort_order": 1,
        },
        {
            "code": f"s{tag}b",
            "name": "B",
            "price_minor": 200,
            "limits": {"included_minutes": 2},
            "sort_order": 2,
        },
    ]
    monkeypatch.setattr(seed, "PLANS", plans)
    yield SimpleNamespace(plans=plans, codes=[p["code"] for p in plans])
    async with db_client.async_session() as session:
        await session.execute(
            text("DELETE FROM billing_plans WHERE code = ANY(:c)"),
            {"c": [p["code"] for p in plans]},
        )
        await session.commit()


async def _in_db(codes):
    return {c: await db_client.get_plan_by_code(c) for c in codes}


async def test_a_dry_run_writes_nothing(seed, tagged):
    counts = await seed.run(apply=False, update_existing=False)
    assert counts == {"created": 2, "updated": 0, "skipped": 0, "unchanged": 0}
    assert all(p is None for p in (await _in_db(tagged.codes)).values())


async def test_apply_creates_once_and_running_again_changes_nothing(seed, tagged):
    assert (await seed.run(apply=True, update_existing=False))["created"] == 2
    again = await seed.run(apply=True, update_existing=False)
    assert again == {"created": 0, "updated": 0, "skipped": 0, "unchanged": 2}
    async with db_client.async_session() as session:  # no duplicates
        n = (
            await session.execute(
                text("SELECT count(*) FROM billing_plans WHERE code = ANY(:c)"),
                {"c": tagged.codes},
            )
        ).scalar_one()
    assert n == 2


async def test_a_plan_edited_since_is_skipped_and_only_overwritten_when_asked(
    seed, tagged
):
    await seed.run(apply=True, update_existing=False)
    edited = tagged.codes[0]
    await db_client.save_plan(
        edited, price_minor=999, limits={"included_minutes": 50}
    )  # a customer-facing edit

    skipped = await seed.run(apply=True, update_existing=False)
    assert skipped == {"created": 0, "updated": 0, "skipped": 1, "unchanged": 1}
    assert (await db_client.get_plan_by_code(edited)).price_minor == 999  # left alone

    preview = await seed.run(apply=False, update_existing=True)
    assert (
        preview["updated"] == 1
        and (await db_client.get_plan_by_code(edited)).price_minor == 999
    )

    updated = await seed.run(apply=True, update_existing=True)
    assert updated == {"created": 0, "updated": 1, "skipped": 0, "unchanged": 1}
    assert (await db_client.get_plan_by_code(edited)).price_minor == 100


def test_a_non_local_target_needs_the_database_name_confirmed(
    seed, monkeypatch, capsys
):
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://u:p@db.example.com:5432/ringent_prod"
    )
    monkeypatch.setenv("ENVIRONMENT", "production")
    ran = []
    monkeypatch.setattr(
        seed.asyncio,
        "run",
        lambda coro: (coro.close(), ran.append(1), {"created": 0})[2],
    )

    monkeypatch.setattr(sys, "argv", ["seed_plans.py", "--apply"])
    assert seed.main() == 2 and not ran
    assert (
        "ringent_prod" in capsys.readouterr().out
    )  # the target is always printed first

    monkeypatch.setattr(
        sys, "argv", ["seed_plans.py", "--apply", "--confirm-db", "wrong_name"]
    )
    assert seed.main() == 2 and not ran

    monkeypatch.setattr(
        sys, "argv", ["seed_plans.py"]
    )  # a dry run needs no confirmation
    assert seed.main() == 0 and ran

    ran.clear()
    monkeypatch.setattr(
        sys, "argv", ["seed_plans.py", "--apply", "--confirm-db", "ringent_prod"]
    )
    assert seed.main() == 0 and ran


def test_a_local_database_needs_no_confirmation_unless_the_environment_is_staging_or_production(
    seed, monkeypatch
):
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/postgres"
    )
    monkeypatch.setattr(
        seed.asyncio, "run", lambda coro: (coro.close(), {"created": 0})[1]
    )
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setattr(sys, "argv", ["seed_plans.py", "--apply"])
    assert seed.main() == 0
    monkeypatch.setenv("ENVIRONMENT", "staging")
    assert seed.main() == 2
