#!/usr/bin/env python3
"""Cost completed runs made before costing existed (see api/services/billing/costs.py).

    set -a; . api/.env; set +a
    PYTHONPATH=. python scripts/backfill_run_costs.py            # runs never costed
    PYTHONPATH=. python scripts/backfill_run_costs.py --all      # re-cost every run, e.g. after a rate change

A Plivo call's phone charge is taken from the hangup callback kept in the run's
logs. A run older than its billing tier record is costed by the agent's model
setting as it is now. Safe to run again.
"""

import argparse
import asyncio

from sqlalchemy import text

from api.db import db_client
from api.services.billing.costs import TELEPHONY_COST_KEY, _usd, record_run_cost


def _plivo_cost_usd(logs: dict | None) -> float | None:
    for callback in reversed((logs or {}).get("telephony_status_callbacks") or []):
        try:
            if float(callback.get("TotalCost") or 0) > 0:
                return float(callback["TotalCost"])
        except (TypeError, ValueError):
            continue
    return None


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--all", action="store_true", help="re-cost runs that already have a cost")
    args = parser.parse_args()

    where = "is_completed" if args.all else "is_completed and cost_info->>'billing_tier' is null"
    async with db_client.async_session() as session:
        ids = [r[0] for r in (await session.execute(text(f"select id from workflow_runs where {where} order by id"))).all()]

    done = failed = with_phone = 0
    for run_id in ids:
        run = await db_client.get_workflow_run_by_id(run_id)
        try:
            usd = _plivo_cost_usd(run.logs)
            if usd is not None and TELEPHONY_COST_KEY not in (run.extra or {}):
                run = await db_client.update_workflow_run(run_id, extra={TELEPHONY_COST_KEY: round(_usd(usd), 2)})
                run = await db_client.get_workflow_run_by_id(run_id)
                with_phone += 1
            await record_run_cost(run)
            done += 1
        except Exception as e:  # one bad run must not stop the rest
            failed += 1
            print(f"run {run_id}: {e!r}")
    print(f"costed {done} of {len(ids)} runs ({with_phone} with a Plivo charge), {failed} failed")


if __name__ == "__main__":
    asyncio.run(main())
