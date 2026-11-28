from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import String, and_, func, select

from api.db.base_client import BaseDBClient
from api.db.models import WorkflowModel, WorkflowRunModel
from api.enums import WORKFLOW_RUN_MODES_BY_CHANNEL, WorkflowRunChannel


class ReportsClient(BaseDBClient):
    async def has_run_in_channel(self, organization_id: int, channel: str) -> bool:
        """Whether the organization has any run that came in over the channel
        (``telephony``, ``web`` or ``chat``; see ``WORKFLOW_RUN_MODES_BY_CHANNEL``)."""
        async with self.async_session() as session:
            result = await session.execute(
                select(WorkflowRunModel.id)
                .join(WorkflowModel, WorkflowRunModel.workflow_id == WorkflowModel.id)
                .where(
                    WorkflowModel.organization_id == organization_id,
                    WorkflowRunModel.mode.in_(WORKFLOW_RUN_MODES_BY_CHANNEL[channel]),
                )
                .limit(1)
            )
            return result.first() is not None

    async def get_workflow_runs_for_daily_report(
        self,
        organization_id: int,
        start_utc: datetime,
        end_utc: datetime,
        workflow_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Optimized method for daily reports - fetches only required JSON fields.
        Uses PostgreSQL JSON operators to extract only needed fields from JSON columns.

        Args:
            organization_id: The organization ID to filter by
            start_utc: Start datetime in UTC
            end_utc: End datetime in UTC
            workflow_id: Optional workflow ID to filter by

        Returns:
            List of dictionaries with report-specific fields
        """
        async with self.async_session() as session:
            # Select only the specific JSON fields needed for daily reports
            # Using PostgreSQL's JSON operators to extract specific fields
            query = (
                select(
                    WorkflowRunModel.id,
                    WorkflowRunModel.workflow_id,
                    WorkflowRunModel.created_at,
                    # Extract only specific fields from JSON columns
                    # Use TRIM and REPLACE to remove any quotes from JSON values
                    func.coalesce(
                        func.replace(
                            func.replace(
                                func.cast(
                                    WorkflowRunModel.gathered_context[
                                        "mapped_call_disposition"
                                    ],
                                    String,
                                ),
                                '"',
                                "",
                            ),
                            "'",
                            "",
                        ),
                        "UNKNOWN",
                    ).label("disposition"),
                    func.coalesce(
                        func.replace(
                            func.replace(
                                func.cast(
                                    WorkflowRunModel.gathered_context[
                                        "customer_phone_number"
                                    ],
                                    String,
                                ),
                                '"',
                                "",
                            ),
                            "'",
                            "",
                        ),
                        func.replace(
                            func.replace(
                                func.cast(
                                    WorkflowRunModel.initial_context["phone_number"],
                                    String,
                                ),
                                '"',
                                "",
                            ),
                            "'",
                            "",
                        ),
                        "",
                    ).label("phone_number"),
                    func.coalesce(
                        func.replace(
                            func.replace(
                                func.cast(
                                    WorkflowRunModel.usage_info[
                                        "call_duration_seconds"
                                    ],
                                    String,
                                ),
                                '"',
                                "",
                            ),
                            "'",
                            "",
                        ),
                        "0",
                    ).label("call_duration_seconds"),
                    WorkflowModel.name.label("workflow_name"),
                )
                .select_from(WorkflowRunModel)
                .join(WorkflowModel, WorkflowRunModel.workflow_id == WorkflowModel.id)
                .where(
                    and_(
                        WorkflowModel.organization_id == organization_id,
                        WorkflowRunModel.created_at >= start_utc,
                        WorkflowRunModel.created_at <= end_utc,
                    )
                )
            )

            if workflow_id is not None:
                query = query.where(WorkflowRunModel.workflow_id == workflow_id)

            result = await session.execute(query)
            rows = result.all()

            return [
                {
                    "id": row.id,
                    "workflow_id": row.workflow_id,
                    "workflow_name": row.workflow_name,
                    "created_at": row.created_at,
                    "gathered_context": {
                        "mapped_call_disposition": row.disposition,
                        "customer_phone_number": row.phone_number,  # Also provide it here for compatibility
                    },
                    "usage_info": {"call_duration_seconds": row.call_duration_seconds},
                    "initial_context": {"phone_number": row.phone_number},
                }
                for row in rows
            ]

    async def get_business_summary_runs(
        self, organization_id: int, start_utc: datetime, end_utc: datetime
    ) -> List[Dict[str, Any]]:
        """Phone calls in the range with only the few fields the owner dashboard needs.

        Browser tests and text chats are left out: the owner counts real callers.
        """
        gathered = WorkflowRunModel.gathered_context
        async with self.async_session() as session:
            result = await session.execute(
                select(
                    WorkflowRunModel.id,
                    WorkflowRunModel.created_at,
                    WorkflowRunModel.usage_info["call_duration_seconds"].as_string(),
                    gathered["customer_name"].as_string(),
                    gathered["customer_phone_number"].as_string(),
                    gathered["appointment_day"].as_string(),
                    gathered["appointment_time"].as_string(),
                    WorkflowRunModel.initial_context["phone_number"].as_string(),
                    WorkflowRunModel.workflow_id,
                    WorkflowRunModel.annotations["flag"]["flagged_at"].as_string(),
                    WorkflowRunModel.annotations["flag"]["note"].as_string(),
                )
                .join(WorkflowModel, WorkflowRunModel.workflow_id == WorkflowModel.id)
                .where(
                    WorkflowModel.organization_id == organization_id,
                    WorkflowRunModel.created_at >= start_utc,
                    WorkflowRunModel.created_at <= end_utc,
                    WorkflowRunModel.mode.in_(
                        WORKFLOW_RUN_MODES_BY_CHANNEL[
                            WorkflowRunChannel.TELEPHONY.value
                        ]
                    ),
                )
                .order_by(WorkflowRunModel.created_at.desc())
            )
            return [
                {
                    "id": r[0],
                    "created_at": r[1],
                    "duration": r[2],
                    "name": r[3],
                    "phone": r[4] or r[7],
                    "day": r[5],
                    "time": r[6],
                    "workflow_id": r[8],
                    "flagged_at": r[9],
                    "flag_note": r[10],
                }
                for r in result.all()
            ]

    async def get_workflows_for_organization(
        self, organization_id: int
    ) -> List[WorkflowModel]:
        """
        Get all workflows for an organization.

        Args:
            organization_id: The organization ID
        """
        async with self.async_session() as session:
            query = (
                select(WorkflowModel)
                .where(WorkflowModel.organization_id == organization_id)
                .order_by(WorkflowModel.name)
            )

            result = await session.execute(query)
            return result.scalars().all()
