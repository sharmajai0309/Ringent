import json
from datetime import datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from api import constants
from api.db import db_client
from api.db.models import UserModel
from api.services import organization_status, platform_settings
from api.services.account_type import AccountType
from api.services.auth.depends import get_superuser
from api.services.auth.stack_auth import (
    StackAuthSessionError,
    StackAuthUserSearchError,
    stackauth,
)
from api.services.security import audit

router = APIRouter(prefix="/superuser", tags=["superuser"])


class ImpersonateRequest(BaseModel):
    """Request payload for superadmin impersonation.

    ``provider_user_id``, ``user_id``, or ``email`` may be supplied. If more
    than one is provided, ``provider_user_id`` takes precedence, followed by
    ``user_id`` and then ``email``.
    """

    provider_user_id: str | None = None
    user_id: int | None = None
    email: str | None = None


class ImpersonateResponse(BaseModel):
    refresh_token: str
    access_token: str


class SuperuserWorkflowRunResponse(BaseModel):
    id: int
    name: str
    workflow_id: int
    workflow_name: Optional[str]
    user_id: Optional[int]
    organization_id: Optional[int]
    organization_name: Optional[str]
    mode: str
    is_completed: bool
    recording_url: Optional[str]
    transcript_url: Optional[str]
    usage_info: Optional[dict]
    cost_info: Optional[dict]
    initial_context: Optional[dict]
    gathered_context: Optional[dict]
    created_at: datetime
    # What the wallet was charged for the run (major units); null when not charged.
    charged: Optional[float] = None


class SuperuserWorkflowRunsListResponse(BaseModel):
    workflow_runs: List[SuperuserWorkflowRunResponse]
    total_count: int
    page: int
    limit: int
    total_pages: int


@router.post("/impersonate")
async def impersonate(
    request: ImpersonateRequest, user: UserModel = Depends(get_superuser)
) -> ImpersonateResponse:
    """Impersonate a user as a super-admin.
    Internally, Stack Auth requires the **provider user ID** (a UUID-ish string)
    to create an impersonation session.
    """

    provider_user_id = (
        request.provider_user_id.strip() if request.provider_user_id else None
    ) or None
    email = request.email.strip().lower() if request.email else None

    # ------------------------------------------------------------------
    # Fallback: resolve provider_user_id from internal ``user_id`` or email.
    # ------------------------------------------------------------------
    if provider_user_id is None:
        if request.user_id is not None:
            db_user = await db_client.get_user_by_id(request.user_id)

            if db_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"User with ID {request.user_id} not found.",
                )

            provider_user_id = db_user.provider_id
        elif email:
            db_user = await db_client.get_user_by_email(email)

            if db_user is not None:
                provider_user_id = db_user.provider_id
            else:
                try:
                    stack_users = await stackauth.find_users_by_email(email)
                except StackAuthUserSearchError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="Failed to search Stack Auth users.",
                    ) from exc

                if len(stack_users) == 1 and isinstance(stack_users[0].get("id"), str):
                    provider_user_id = stack_users[0]["id"]
                elif len(stack_users) > 1:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Multiple Stack Auth users matched that email.",
                    )
                else:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"User with email {email} not found.",
                    )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "One of 'provider_user_id', 'user_id', or 'email' must be provided."
                ),
            )

    # ------------------------------------------------------------------
    # Call Stack Auth to create the impersonation session
    # ------------------------------------------------------------------
    try:
        session = await stackauth.impersonate(provider_user_id)
    except StackAuthSessionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to create Stack Auth impersonation session.",
        ) from exc

    if (
        not isinstance(session, dict)
        or "refresh_token" not in session
        or "access_token" not in session
    ):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to create Stack Auth impersonation session.",
        )

    return ImpersonateResponse(
        refresh_token=session["refresh_token"],
        access_token=session["access_token"],
    )


@router.get("/workflow-runs")
async def get_workflow_runs(
    page: int = Query(1, ge=1, description="Page number (starts from 1)"),
    limit: int = Query(50, ge=1, le=100, description="Number of items per page"),
    filters: Optional[str] = Query(None, description="JSON-encoded filter criteria"),
    sort_by: Optional[str] = Query(
        None, description="Field to sort by (e.g., 'duration', 'created_at')"
    ),
    sort_order: Optional[str] = Query(
        "desc", description="Sort order ('asc' or 'desc')"
    ),
    user: UserModel = Depends(get_superuser),
) -> SuperuserWorkflowRunsListResponse:
    """
    Get paginated list of all workflow runs with organization information.
    Requires superuser privileges.

    Filters should be provided as a JSON-encoded array of filter criteria.
    Example: [{"field": "id", "type": "number", "value": {"value": 680}}]
    """
    offset = (page - 1) * limit

    # Parse filters if provided
    filter_criteria = None
    if filters:
        try:
            filter_criteria = json.loads(filters)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid filter format")

    # Validate sort_order
    if sort_order not in ("asc", "desc"):
        sort_order = "desc"

    workflow_runs, total_count = await db_client.get_workflow_runs_for_superadmin(
        limit=limit,
        offset=offset,
        filters=filter_criteria,
        sort_by=sort_by,
        sort_order=sort_order,
    )

    total_pages = (total_count + limit - 1) // limit  # Ceiling division
    charged = await db_client.charged_minor_by_run([run["id"] for run in workflow_runs])

    return SuperuserWorkflowRunsListResponse(
        workflow_runs=[
            SuperuserWorkflowRunResponse(
                **run,
                charged=charged[run["id"]] / 100 if run["id"] in charged else None,
            )
            for run in workflow_runs
        ],
        total_count=total_count,
        page=page,
        limit=limit,
        total_pages=total_pages,
    )


# ---------------------------------------------------------------------------
# Organization approval
# ---------------------------------------------------------------------------

OrganizationStatus = Literal["pending", "approved", "rejected", "suspended"]


class SuperuserOrganizationResponse(BaseModel):
    id: int
    status: OrganizationStatus
    status_reason: Optional[str]
    status_changed_at: Optional[datetime]
    created_at: Optional[datetime]
    owner_email: Optional[str]
    member_count: int
    account_type: AccountType
    account_type_locked: bool
    # From the first-run profile steps; null until filled in.
    company_name: Optional[str] = None
    business_type: Optional[str] = None
    monthly_calls: Optional[str] = None
    source: Optional[str] = None
    owner_phone: Optional[str] = None


class SuperuserOrganizationsListResponse(BaseModel):
    organizations: List[SuperuserOrganizationResponse]
    total_count: int
    page: int
    limit: int
    total_pages: int
    # Counts per status, for the filter tabs.
    status_counts: dict[str, int]
    approval_required: bool


class OrganizationStatusChangeRequest(BaseModel):
    # approved also restores a suspended organization.
    status: Literal["approved", "rejected", "suspended"]
    reason: Optional[str] = Field(default=None, max_length=500)


@router.get("/organizations", response_model=SuperuserOrganizationsListResponse)
async def list_organizations(
    status_filter: Optional[OrganizationStatus] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    _: UserModel = Depends(get_superuser),
) -> SuperuserOrganizationsListResponse:
    """Organizations newest first, for approving, rejecting and suspending."""
    rows, total = await db_client.list_organizations_for_review(
        status=status_filter, offset=(page - 1) * limit, limit=limit
    )
    counts = await db_client.count_organizations_by_status()
    status_counts = {
        value: counts.get(value, 0) for value in organization_status.STATUSES
    }
    return SuperuserOrganizationsListResponse(
        organizations=[SuperuserOrganizationResponse(**row) for row in rows],
        total_count=total,
        page=page,
        limit=limit,
        total_pages=max(1, (total + limit - 1) // limit),
        status_counts=status_counts,
        approval_required=constants.REQUIRE_ORGANIZATION_APPROVAL,
    )


@router.post(
    "/organizations/{organization_id}/status",
    response_model=SuperuserOrganizationResponse,
)
async def change_organization_status(
    organization_id: int,
    request: OrganizationStatusChangeRequest,
    http_request: Request,
    user: UserModel = Depends(get_superuser),
) -> SuperuserOrganizationResponse:
    """Approve, reject, suspend or restore an organization.

    Suspending blocks every member at the API and stops new calls until a
    superuser restores (approves) it.
    """
    try:
        change = await organization_status.change_status(
            organization_id,
            request.status,
            actor_user_id=user.id,
            reason=request.reason,
        )
    except organization_status.StatusChangeError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)

    await audit.record(
        audit.ORGANIZATION_STATUS_CHANGED,
        user=user,
        organization_id=organization_id,
        target=f"organization:{organization_id}",
        details={
            "from": change.previous,
            "to": change.status,
            "reason": (request.reason or "").strip() or None,
        },
        request=http_request,
    )
    await organization_status.notify_owners(change, request.reason)

    rows, _ = await db_client.list_organizations_for_review(
        status=None, offset=0, limit=1, organization_id=organization_id
    )
    return SuperuserOrganizationResponse(**rows[0])


class OrganizationAccountTypeRequest(BaseModel):
    # Either or both; whatever is left out stays as it is.
    account_type: Optional[AccountType] = None
    # True stops the customer from switching the type in Settings.
    locked: Optional[bool] = None


@router.post(
    "/organizations/{organization_id}/account-type",
    response_model=SuperuserOrganizationResponse,
)
async def change_organization_account_type(
    organization_id: int,
    request: OrganizationAccountTypeRequest,
    http_request: Request,
    user: UserModel = Depends(get_superuser),
) -> SuperuserOrganizationResponse:
    """Set an organization's account type and/or lock it against self-service changes."""
    organization = await db_client.get_organization_by_id(organization_id)
    if organization is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    await db_client.set_organization_account_type(
        organization_id, account_type=request.account_type, locked=request.locked
    )
    await audit.record(
        audit.ACCOUNT_TYPE_SET_BY_PLATFORM,
        user=user,
        organization_id=organization_id,
        target=f"organization:{organization_id}",
        details={
            "from": organization.account_type,
            "to": request.account_type or organization.account_type,
            "locked": organization.account_type_locked
            if request.locked is None
            else request.locked,
        },
        request=http_request,
    )
    rows, _ = await db_client.list_organizations_for_review(
        status=None, offset=0, limit=1, organization_id=organization_id
    )
    return SuperuserOrganizationResponse(**rows[0])


# ---------------------------------------------------------------------------
# Platform settings
# ---------------------------------------------------------------------------


class PlatformSettings(BaseModel):
    # Paise a new business account starts with (0 = no trial credit).
    business_trial_credit_minor: int = Field(
        ge=0, le=platform_settings.MAX_TRIAL_CREDIT_MINOR
    )


@router.get("/platform-settings", response_model=PlatformSettings)
async def get_platform_settings(
    _: UserModel = Depends(get_superuser),
) -> PlatformSettings:
    return PlatformSettings(
        business_trial_credit_minor=await platform_settings.get_business_trial_credit_minor()
    )


@router.put("/platform-settings", response_model=PlatformSettings)
async def save_platform_settings(
    request: PlatformSettings,
    http_request: Request,
    user: UserModel = Depends(get_superuser),
) -> PlatformSettings:
    """Set what new business accounts start with. Does not touch existing accounts."""
    previous = await platform_settings.get_business_trial_credit_minor()
    await platform_settings.set_business_trial_credit_minor(
        request.business_trial_credit_minor, updated_by=user.id
    )
    await audit.record(
        audit.PLATFORM_SETTINGS_CHANGED,
        user=user,
        details={
            "setting": platform_settings.BUSINESS_TRIAL_CREDIT_KEY,
            "from": previous,
            "to": request.business_trial_credit_minor,
        },
        request=http_request,
    )
    return request


# ---------------------------------------------------------------------------
# What customers cost Ringent and what they were charged
# ---------------------------------------------------------------------------


class CostTotals(BaseModel):
    """Money in the wallet currency's major unit (rupees)."""

    runs: int = 0
    text_chats: int = 0
    call_minutes: float = 0
    charged: float = 0
    our_cost: float = 0
    margin: float = 0
    our_llm: float = 0
    our_stt: float = 0
    our_tts: float = 0
    # The phone provider's charge; paid by the number's owner, so not in our_cost.
    telephony: float = 0
    managed_runs: int = 0
    # Runs whose model has no rate yet, and runs not costed yet (run the backfill).
    unpriced_runs: int = 0
    uncosted_runs: int = 0


class CostUserRow(CostTotals):
    user_id: Optional[int] = None
    email: Optional[str] = None


class CostOrganizationRow(CostTotals):
    organization_id: int
    name: Optional[str] = None
    balance: float = 0
    users: List[CostUserRow] = Field(default_factory=list)


class CostReportResponse(BaseModel):
    month: str
    currency: str
    usd_inr: float
    # What is left on the platform's DeepSeek account; null when it cannot be read.
    deepseek_balance_usd: Optional[float] = None
    platform: CostTotals
    organizations: List[CostOrganizationRow]


_SUM_FIELDS = ("runs", "text_chats", "managed_runs", "unpriced_runs", "uncosted_runs")
_MONEY_FIELDS = {
    "our_llm": "our_llm",
    "our_stt": "our_stt",
    "our_tts": "our_tts",
    "our_cost": "our_total",
    "telephony": "telephony",
    "charged": "charged",
}


def _add(totals: CostTotals, row: dict) -> None:
    for field in _SUM_FIELDS:
        setattr(totals, field, getattr(totals, field) + int(row[field] or 0))
    totals.call_minutes = round(
        totals.call_minutes + float(row["call_seconds"] or 0) / 60, 2
    )
    for field, column in _MONEY_FIELDS.items():
        setattr(
            totals,
            field,
            round(getattr(totals, field) + float(row[column] or 0) / 100, 2),
        )
    totals.margin = round(totals.charged - totals.our_cost, 2)


@router.get("/costs", response_model=CostReportResponse)
async def get_cost_report(
    month: Optional[str] = Query(
        None,
        pattern=r"^\d{4}-\d{2}$",
        description="YYYY-MM in UTC; defaults to this month",
    ),
    _: UserModel = Depends(get_superuser),
) -> CostReportResponse:
    """Per customer and agent owner: what their runs cost Ringent, by type, and what was charged."""
    from datetime import UTC

    from api.services.billing import config as billing_config
    from api.services.billing.costs import USD_INR
    from api.services.configuration.llm_fallback import deepseek_balance

    start = (
        datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
        if month
        else datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    )
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    rows = await db_client.cost_report(start_at=start, end_at=end)

    platform = CostTotals()
    organizations: dict[int, CostOrganizationRow] = {}
    for row in rows:
        org = organizations.setdefault(
            row["organization_id"],
            CostOrganizationRow(
                organization_id=row["organization_id"],
                name=row["organization_name"],
                balance=round(int(row["balance_minor"] or 0) / 100, 2),
            ),
        )
        user_row = CostUserRow(user_id=row["user_id"], email=row["email"])
        for totals in (platform, org, user_row):
            _add(totals, row)
        org.users.append(user_row)

    balance = await deepseek_balance()
    return CostReportResponse(
        deepseek_balance_usd=balance.usd if balance else None,
        month=start.strftime("%Y-%m"),
        currency=billing_config.BILLING_CURRENCY,
        usd_inr=USD_INR,
        platform=platform,
        organizations=sorted(
            organizations.values(), key=lambda o: o.our_cost, reverse=True
        ),
    )
