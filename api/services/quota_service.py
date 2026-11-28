"""Authorization for starting a billable workflow run.

Used by every entry point that starts a call or chat (WebRTC signaling,
telephony, campaigns, public API triggers, embeds). It verifies the workflow,
actor, run and definition belong together, then checks the organization's
prepaid wallet (see ``api.services.billing``).
"""

from dataclasses import dataclass

from loguru import logger

from api.db import db_client
from api.db.models import UserModel
from api.errors.failure import ErrorSource, classify_exception, log_failure
from api.services import organization_status
from api.services.auth.account import verification_required
from api.services.billing import authorize_call
from api.services.configuration.ai_model_configuration import (
    get_organization_ai_model_configuration_v2,
)
from api.services.configuration.managed import (
    MANAGED_UNAVAILABLE_MESSAGE,
    managed_models_available,
)
from api.services.platform import plans

EMAIL_NOT_VERIFIED_MESSAGE = (
    "Verify your email address to start making calls. "
    "Check your inbox for the verification link."
)


@dataclass
class QuotaCheckResult:
    """Result of a quota check."""

    has_quota: bool
    error_message: str = ""
    error_code: str = ""


def _not_found(code: str = "workflow_not_found", message: str = "Workflow not found"):
    return QuotaCheckResult(has_quota=False, error_code=code, error_message=message)


async def _managed_models_missing(organization_id: int) -> bool:
    """True when the organization is on managed models the server can't run."""
    if managed_models_available():
        return False
    configuration = await get_organization_ai_model_configuration_v2(organization_id)
    return configuration is not None and configuration.mode == "managed"


async def authorize_workflow_run_start(
    *,
    workflow_id: int,
    organization_id: int,
    workflow_run_id: int | None = None,
    actor_user: UserModel | None = None,
    definition_id: int | None = None,
) -> QuotaCheckResult:
    """Authorize a workflow run before any billable call/text runtime starts.

    The workflow's organization is the billing subject. Any failure to verify
    fails closed.
    """
    if organization_id is None:
        logger.warning(
            "Workflow start authorization denied: missing organization scope for workflow {}",
            workflow_id,
        )
        return _not_found()

    try:
        workflow = await db_client.get_workflow(
            workflow_id,
            organization_id=organization_id,
        )
        if not workflow:
            logger.warning(
                "Workflow start authorization denied: workflow {} not found for org {}",
                workflow_id,
                organization_id,
            )
            return _not_found()

        if actor_user is not None:
            actor_id = getattr(actor_user, "id", None)
            if actor_id is None or not await db_client.is_user_member_of_organization(
                user_id=actor_id,
                organization_id=organization_id,
            ):
                logger.warning(
                    "Workflow start authorization denied: actor {} is not a member of workflow {} org {}",
                    actor_id,
                    workflow_id,
                    organization_id,
                )
                return _not_found()

        if not await db_client.get_user_by_id(workflow.user_id):
            return _not_found("user_not_found", "User not found")

        if workflow_run_id is not None:
            workflow_run = await db_client.get_workflow_run(
                workflow_run_id, organization_id=organization_id
            )
            if workflow_run is None or workflow_run.workflow_id != workflow.id:
                logger.warning(
                    "Workflow start authorization denied: workflow run {} not found for workflow {} org {}",
                    workflow_run_id,
                    workflow_id,
                    organization_id,
                )
                return _not_found("workflow_run_not_found", "Workflow run not found")
        elif definition_id is not None:
            definition = await db_client.get_workflow_definition(
                workflow.id, definition_id, organization_id
            )
            if definition is None or definition.status not in {"published", "archived"}:
                return _not_found(
                    "workflow_definition_not_found",
                    "Published or archived agent version not found",
                )

        status = await organization_status.get_status(organization_id)
        if status != organization_status.APPROVED:
            logger.warning(
                "Workflow start authorization denied: org {} is {}",
                organization_id,
                status,
            )
            return QuotaCheckResult(
                has_quota=False,
                error_code="organization_not_active",
                error_message=organization_status.blocked_message(status),
            )

        if verification_required() and not (
            await db_client.organization_has_verified_member(organization_id)
        ):
            return QuotaCheckResult(
                has_quota=False,
                error_code="email_not_verified",
                error_message=EMAIL_NOT_VERIFIED_MESSAGE,
            )

        if await _managed_models_missing(organization_id):
            return QuotaCheckResult(
                has_quota=False,
                error_code="managed_models_unavailable",
                error_message=MANAGED_UNAVAILABLE_MESSAGE,
            )

        plan_block = await plans.calls_blocked_reason(organization_id)
        if plan_block:
            return QuotaCheckResult(
                has_quota=False,
                error_code=plan_block[0],
                error_message=plan_block[1],
            )

        authorization = await authorize_call(
            organization_id, exclude_run_id=workflow_run_id
        )
        if not authorization.allowed:
            return QuotaCheckResult(
                has_quota=False,
                error_code="insufficient_credits",
                error_message=authorization.message,
            )
        return QuotaCheckResult(has_quota=True)

    except Exception as e:
        log_failure(
            classify_exception(e, source=ErrorSource.PLATFORM),
            organization_id=organization_id,
            workflow_run_id=workflow_run_id,
            workflow_id=workflow_id,
        )
        return QuotaCheckResult(
            has_quota=False,
            error_code="quota_check_failed",
            error_message="Could not verify your balance. Please try again.",
        )
