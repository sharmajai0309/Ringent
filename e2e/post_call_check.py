"""Run the real post-call pipeline on a finished phone call.

Website-widget calls carry no trusted phone number, so CRM Sync, WhatsApp
Follow-up and the automatic do-not-call opt-out never fire for them. This
creates a run shaped like a finished outbound phone call (in the database the
API uses), then runs the same completion job the ARQ worker runs after a call.

Usage (repo root, api env loaded):
    python -m e2e.post_call_check --workflow-id 3 --user-id 2 --org-id 2 --phone +919811112222
"""

import argparse
import asyncio
import json

from loguru import logger

from api.db import db_client
from api.enums import CallType
from api.services.workflow.run_creation import prepare_workflow_run_inputs
from api.tasks.workflow_completion import process_workflow_completion


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workflow-id", type=int, required=True)
    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--org-id", type=int, required=True)
    parser.add_argument("--phone", required=True)
    args = parser.parse_args()

    # Pin the published version, as every real call does.
    workflow = await db_client.get_workflow(args.workflow_id, organization_id=args.org_id)
    run_inputs = await prepare_workflow_run_inputs(db_client, workflow)
    run = await db_client.create_workflow_run(
        name="E2E finished phone call",
        workflow_id=args.workflow_id,
        mode="twilio",
        user_id=args.user_id,
        call_type=CallType.OUTBOUND,
        initial_context={
            "provider": "twilio",
            "direction": "outbound",
            "caller_number": "+911140000000",
            "called_number": args.phone,
        },
        organization_id=args.org_id,
        definition_id=run_inputs.definition_id,
    )
    await db_client.update_workflow_run(
        run.id,
        is_completed=True,
        state="completed",
        usage_info={"call_duration_seconds": 64},
        gathered_context={
            "call_disposition": "do_not_call",
            "customer_name": "Ravi Kumar",
            "appointment_time": "Friday 5 PM",
        },
    )

    await process_workflow_completion(None, run.id)

    finished, _ = await db_client.get_workflow_run_with_context(run.id)
    print(json.dumps({"run_id": run.id, "annotations": finished.annotations}, default=str))


if __name__ == "__main__":
    import sys

    logger.remove()
    logger.add(sys.stderr, level="INFO")
    asyncio.run(main())
