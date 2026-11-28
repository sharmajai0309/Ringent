"""Write Ringent's default plans (api/services/platform/default_plans.py) to the database.

A dry run unless ``--apply`` is given. It only ever creates the plans in that file, never deletes or
deactivates one, and by default never touches a plan that already exists: a plan whose values differ from the
defaults (someone edited it in Platform -> Plans) is reported as skipped. Run again at any time.

    set -a; . api/.env; set +a
    PYTHONPATH=. python scripts/seed_plans.py                          # show what would happen
    PYTHONPATH=. python scripts/seed_plans.py --apply                  # create the missing plans
    PYTHONPATH=. python scripts/seed_plans.py --apply --update-existing   # also overwrite edited plans

The target database is printed first. Applying to a database that is not on this machine, or with
ENVIRONMENT set to staging or production, also needs ``--confirm-db <database name>`` to match.
"""

import argparse
import asyncio
import os
import sys

from sqlalchemy.engine import make_url

from api.db import db_client
from api.services.platform.default_plans import PLANS

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
CAREFUL_ENVIRONMENTS = {"staging", "stage", "production", "prod"}


def target() -> tuple[str, str, str]:
    url = make_url(os.environ["DATABASE_URL"])
    return os.getenv("ENVIRONMENT", "unset"), url.host or "?", url.database or "?"


def differences(existing, wanted: dict) -> dict:
    """{field: (in database, in defaults)} for the fields the defaults set."""
    return {
        key: (getattr(existing, key), value)
        for key, value in wanted.items()
        if key != "code" and getattr(existing, key) != value
    }


async def run(apply: bool, update_existing: bool) -> dict[str, int]:
    counts = {"created": 0, "updated": 0, "skipped": 0, "unchanged": 0}
    for plan in PLANS:
        code = plan["code"]
        existing = await db_client.get_plan_by_code(code)
        values = {k: v for k, v in plan.items() if k != "code"}
        if existing is None:
            if apply:
                await db_client.save_plan(code, **values)
            counts["created"] += 1
            print(f"{code}: {'created' if apply else 'would create'}")
            continue
        diff = differences(existing, plan)
        if not diff:
            counts["unchanged"] += 1
            print(f"{code}: unchanged")
            continue
        changed = ", ".join(f"{k} {old!r} -> {new!r}" for k, (old, new) in diff.items())
        if update_existing:
            if apply:
                await db_client.save_plan(code, **values)
            counts["updated"] += 1
            print(f"{code}: {'updated' if apply else 'would update'} ({changed})")
        else:
            counts["skipped"] += 1
            print(f"{code}: skipped, differs from the defaults ({changed})")
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--apply", action="store_true", help="write; without it nothing changes"
    )
    parser.add_argument(
        "--update-existing", action="store_true", help="overwrite plans that differ"
    )
    parser.add_argument(
        "--confirm-db",
        help="database name, required for a remote or staging/production target",
    )
    args = parser.parse_args()

    environment, host, database = target()
    print(f"Target: ENVIRONMENT={environment} host={host} database={database}")
    careful = host not in LOCAL_HOSTS or environment.lower() in CAREFUL_ENVIRONMENTS
    if args.apply and careful and args.confirm_db != database:
        print(
            f"Refusing to write to a non-local target without --confirm-db {database}",
            file=sys.stderr,
        )
        return 2
    print("Mode:", "APPLY" if args.apply else "dry run (nothing is written)")
    counts = asyncio.run(run(args.apply, args.update_existing))
    print("Result:", ", ".join(f"{n} {k}" for k, n in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
