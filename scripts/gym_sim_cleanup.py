"""Remove ONE gym-simulation run from the local test database. Dry run by default.

    ENVIRONMENT=test python scripts/gym_sim_cleanup.py gymsim-final                # list what would go
    ENVIRONMENT=test python scripts/gym_sim_cleanup.py gymsim-final --confirm gymsim-final   # delete

What counts as part of the run: organizations (and users) whose provider id starts with ``<run id>-`` exactly.
The run id must look like ``gymsim-<letters/digits>``; nothing is matched by a looser prefix, so a real
customer's organization can never be selected. The delete runs in one transaction: rows are removed table by
table in foreign-key order (retried until nothing more can go), and if anything is left over the whole thing
is rolled back and nothing is deleted."""

import argparse
import asyncio
import os
import re
import sys

from sqlalchemy import text

RUN_ID = re.compile(r"^gymsim-[a-z0-9]+$")


def _guard() -> None:
    url = os.getenv("DATABASE_URL", "")
    if (
        os.getenv("ENVIRONMENT") != "test"
        or "test_db" not in url
        or not any(h in url for h in ("localhost", "127.0.0.1"))
    ):
        sys.exit("Refusing to run: needs ENVIRONMENT=test and the local test_db.")


async def _scope(conn, run_id: str):
    like = f"{run_id}-%"
    orgs = (
        await conn.execute(
            text("SELECT id, provider_id FROM organizations WHERE provider_id LIKE :p"),
            {"p": like},
        )
    ).all()
    users = (
        await conn.execute(
            text("SELECT id, provider_id FROM users WHERE provider_id LIKE :p"),
            {"p": like},
        )
    ).all()
    tables = (
        (
            await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.columns WHERE table_schema='public' AND column_name='organization_id' "
                    "AND table_name <> 'organizations' ORDER BY table_name"
                )
            )
        )
        .scalars()
        .all()
    )
    return orgs, users, tables


async def plan(engine, run_id: str) -> dict:
    async with engine.connect() as conn:
        orgs, users, tables = await _scope(conn, run_id)
        ids = [o.id for o in orgs]
        counts = {}
        for t in tables:
            n = (
                await conn.execute(
                    text(f'SELECT count(*) FROM "{t}" WHERE organization_id = ANY(:i)'),
                    {"i": ids},
                )
            ).scalar_one()
            if n:
                counts[t] = n
        # A run's user who also belongs to an organization outside the run would affect that organization.
        shared = (
            (
                await conn.execute(
                    text(
                        "SELECT DISTINCT user_id FROM organization_users WHERE user_id = ANY(:u) "
                        "AND NOT organization_id = ANY(:i)"
                    ),
                    {"u": [u.id for u in users], "i": ids},
                )
            )
            .scalars()
            .all()
        )
        return {
            "run_id": run_id,
            "organizations": [(o.id, o.provider_id) for o in orgs],
            "users": [(u.id, u.provider_id) for u in users],
            "rows": counts,
            "users_outside_run": list(shared),
        }


async def execute(engine, run_id: str) -> dict:
    async with engine.begin() as conn:
        orgs, users, tables = await _scope(conn, run_id)
        ids, uids = [o.id for o in orgs], [u.id for u in users]
        # Checked before anything is deleted: a run user who also belongs to another organization stops the run.
        shared = (
            await conn.execute(
                text(
                    "SELECT 1 FROM organization_users WHERE user_id = ANY(:u) "
                    "AND NOT organization_id = ANY(:i) LIMIT 1"
                ),
                {"u": uids, "i": ids},
            )
        ).first()
        if shared:
            raise RuntimeError(
                "A user of this run belongs to another organization; nothing was deleted."
            )
        pending = list(tables)
        for _ in range(
            12
        ):  # foreign keys decide the order; a table that is still referenced is retried
            left = []
            for t in pending:
                try:
                    async with conn.begin_nested():
                        await conn.execute(
                            text(f'DELETE FROM "{t}" WHERE organization_id = ANY(:i)'),
                            {"i": ids},
                        )
                except Exception:
                    left.append(t)
            if len(left) == len(pending) or not left:
                pending = left
                break
            pending = left
        if pending:
            raise RuntimeError(
                f"Could not remove rows from {pending}; nothing was deleted."
            )
        try:
            async with conn.begin_nested():
                await conn.execute(
                    text("DELETE FROM organizations WHERE id = ANY(:i)"), {"i": ids}
                )
                await conn.execute(
                    text("DELETE FROM users WHERE id = ANY(:u)"), {"u": uids}
                )
        except Exception as e:
            raise RuntimeError(
                f"Organizations or users are still referenced ({type(e).__name__}); nothing was deleted."
            ) from e
        return {"organizations_removed": len(ids), "users_removed": len(uids)}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id")
    ap.add_argument("--confirm", help="type the run id again to really delete")
    args = ap.parse_args()
    _guard()
    if not RUN_ID.match(args.run_id):
        sys.exit("The run id must look like gymsim-<letters or digits>.")
    from api.db import db_client

    engine = db_client.engine
    report = await plan(engine, args.run_id)
    print(
        f"Run {report['run_id']}: {len(report['organizations'])} organization(s), {len(report['users'])} user(s)"
    )
    for oid, pid in report["organizations"]:
        print(f"  org {oid}  {pid}")
    for table, n in sorted(report["rows"].items()):
        print(f"  {table}: {n} row(s)")
    if report["users_outside_run"]:
        print(
            f"  WARNING: users also in organizations outside this run: {report['users_outside_run']} (not safe to delete)"
        )
    if args.confirm != args.run_id:
        print("\nDRY RUN. Nothing was deleted. To delete: add --confirm " + args.run_id)
        return
    print(await execute(engine, args.run_id))


if __name__ == "__main__":
    asyncio.run(main())
