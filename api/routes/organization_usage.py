import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from loguru import logger
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user, get_user_with_selected_organization
from api.services.auth.permissions import P, has_permission
from api.services.billing import (
    BILLING_TIER_BYOK,
    BILLING_TIER_MANAGED,
    BillingError,
    confirm_checkout_payment,
    create_topup_order,
    get_or_create_wallet,
    price_per_minute_for_tier,
)
from api.services.billing import config as billing_config
from api.services.call_concurrency import call_concurrency
from api.services.configuration.ai_model_configuration import (
    get_resolved_ai_model_configuration,
)
from api.services.reports import generate_usage_runs_report_csv
from api.utils.artifacts import artifact_url
from api.utils.recording_artifacts import has_recording_track

router = APIRouter(prefix="/organizations")


class OrganizationConcurrentCallsResponse(BaseModel):
    organization_id: int
    active_calls: int = Field(
        ge=0,
        description=(
            "Occupied concurrent call slots across all workers, including "
            "dialing/ringing reservations. Excludes expired slots."
        ),
    )


@router.get(
    "/concurrent-calls",
    response_model=OrganizationConcurrentCallsResponse,
    responses={
        401: {"description": "Missing or invalid credentials"},
        503: {"description": "The current call count is unavailable"},
    },
)
async def get_organization_concurrent_calls(
    response: Response,
    user: Annotated[UserModel, Depends(get_user_with_selected_organization)],
) -> OrganizationConcurrentCallsResponse:
    """Get your organization's current concurrent call count across all workers.

    Authenticate with X-API-Key; the key determines the organization. Session
    authentication also works for the user's selected organization. Counts
    occupied call slots, including dialing/ringing calls before media starts,
    using the concurrency limiter's stale-slot expiry. This is a snapshot,
    not a reservation of capacity for a future call.
    """
    organization_id = user.selected_organization_id
    try:
        async with asyncio.timeout(5):
            active_calls = await call_concurrency.get_org_active_calls(organization_id)
    except (RedisError, OSError):
        logger.exception(
            "Organization call count unavailable for org {}", organization_id
        )
        raise HTTPException(
            status_code=503,
            detail="Concurrent call count unavailable",
            headers={"Cache-Control": "no-store"},
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return OrganizationConcurrentCallsResponse(
        organization_id=organization_id, active_calls=active_calls
    )


class CurrentUsageResponse(BaseModel):
    period_start: str
    period_end: str
    used_tokens: float
    total_duration_seconds: int
    used_amount_usd: Optional[float] = None
    currency: Optional[str] = None
    price_per_second_usd: Optional[float] = None


class BillingAccountResponse(BaseModel):
    organization_id: int
    balance_credits: float
    currency: str


class BillingLedgerEntryResponse(BaseModel):
    id: int
    entry_type: str
    origin: Optional[str] = None
    credits_delta: float
    balance_after: float
    amount_minor: Optional[int] = None
    amount_currency: Optional[str] = None
    workflow_run_id: Optional[int] = None
    workflow_id: Optional[int] = None
    billable_quantity: Optional[float] = None
    quantity_unit: Optional[str] = None
    description: Optional[str] = None
    created_at: str


class SpendLine(BaseModel):
    """This month's charges for one kind of usage."""

    kind: str
    label: str
    amount: float
    minutes: float
    count: int


_SPEND_LABELS = {
    ("call", BILLING_TIER_MANAGED): "Calls on Ringent AI",
    ("call", BILLING_TIER_BYOK): "Calls on your own AI keys",
}


class TopupBonusTier(BaseModel):
    amount: float
    bonus_percent: int


class BillingCreditsResponse(BaseModel):
    """Wallet balance and ledger. 1 credit = 1 unit of ``currency``."""

    # Charges since the 1st of this month (in the requested timezone), by kind.
    month_spend: List[SpendLine] = Field(default_factory=list)
    total_credits_used: float = 0.0
    remaining_credits: float = 0.0
    total_quota: float = 0.0
    billing_enabled: bool = False
    payments_enabled: bool = False
    price_per_minute: float = 0.0
    # True when the organization's calls run on Ringent-managed models, so
    # price_per_minute is the all-inclusive managed rate.
    managed_models: bool = False
    min_topup: float = 0.0
    # Bonus credit on a top-up: a payment of at least ``amount`` gets ``bonus_percent`` more credit.
    topup_bonus_tiers: List[TopupBonusTier] = Field(default_factory=list)
    account: Optional[BillingAccountResponse] = None
    ledger_entries: List[BillingLedgerEntryResponse] = Field(default_factory=list)
    total_count: int = 0
    page: int = 1
    limit: int = 50
    total_pages: int = 0


class CreateTopUpOrderRequest(BaseModel):
    amount: float = Field(gt=0, description="Top-up amount in major currency units")


class TopUpOrderResponse(BaseModel):
    order_id: str
    amount_minor: int
    currency: str
    key_id: str


class ConfirmTopUpRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class WorkflowRunUsageResponse(BaseModel):
    id: int
    workflow_id: int
    workflow_name: Optional[str]
    name: str
    created_at: str
    token_usage: float
    call_duration_seconds: int
    recording_url: Optional[str] = None
    transcript_url: Optional[str] = None
    user_recording_url: Optional[str] = None
    bot_recording_url: Optional[str] = None
    recording_public_url: Optional[str] = None
    transcript_public_url: Optional[str] = None
    user_recording_public_url: Optional[str] = None
    bot_recording_public_url: Optional[str] = None
    public_access_token: Optional[str] = None
    phone_number: Optional[str] = Field(
        default=None,
        deprecated=True,
        description="Deprecated. Use caller_number and called_number instead.",
    )
    caller_number: Optional[str] = None
    called_number: Optional[str] = None
    call_type: Optional[str] = None
    mode: Optional[str] = None
    disposition: Optional[str] = None
    initial_context: Optional[Dict[str, Any]] = None
    gathered_context: Optional[Dict[str, Any]] = None
    # New USD field
    charge_usd: Optional[float] = None
    # What the wallet was charged for this run, in the wallet's currency; null when not charged.
    charged: Optional[float] = None


class UsageHistoryResponse(BaseModel):
    runs: List[WorkflowRunUsageResponse]
    total_tokens: float
    total_duration_seconds: int
    total_count: int
    page: int
    limit: int
    total_pages: int


class DailyUsageItem(BaseModel):
    date: str
    minutes: float
    cost_usd: Optional[float] = None
    tokens: float
    call_count: int


class DailyUsageBreakdownResponse(BaseModel):
    breakdown: List[DailyUsageItem]
    total_minutes: float
    total_cost_usd: Optional[float] = None
    total_tokens: float
    currency: Optional[str] = None


@router.get("/usage/current-period", response_model=CurrentUsageResponse)
async def get_current_period_usage(user: UserModel = Depends(get_user)):
    """Get current reporting-period usage for the user's organization."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")

    try:
        usage = await db_client.get_current_usage(user.selected_organization_id)
        return usage
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


_LEDGER_ENTRY_TYPES = {
    "credit": ["purchase", "grant", "refund", "adjustment"],
    "purchase": ["purchase"],
    "debit": ["debit"],
    "grant": ["grant"],
    "additional_credit": ["adjustment", "refund"],
}


def _to_major(amount_minor: int | None) -> float:
    return round((amount_minor or 0) / 100, 2)


@router.get("/billing/credits", response_model=BillingCreditsResponse)
async def get_billing_credits(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    user: UserModel = Depends(get_user_with_selected_organization),
    entry_type: Annotated[
        Literal["credit", "purchase", "debit", "grant", "additional_credit"] | None,
        Query(
            description="Entry type; credit includes purchases, grants, and additional credits"
        ),
    ] = None,
    start_date: Annotated[
        date | None, Query(description="Inclusive calendar date in timezone")
    ] = None,
    end_date: Annotated[
        date | None, Query(description="Inclusive calendar date in timezone")
    ] = None,
    timezone: Annotated[
        str, Query(description="IANA timezone for the selected calendar dates")
    ] = "UTC",
):
    """Return the organization's wallet balance and paginated ledger."""
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=422, detail="start_date must not follow end_date"
        )
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        # Some browsers report deprecated IANA aliases (e.g. "Asia/Calcutta").
        logger.warning(
            f"Unresolvable billing timezone {timezone!r}; falling back to UTC"
        )
        zone = UTC
    try:
        start_at = (
            datetime.combine(start_date, time.min, zone).astimezone(UTC)
            if start_date is not None
            else None
        )
        end_at = (
            datetime.combine(end_date + timedelta(days=1), time.min, zone).astimezone(
                UTC
            )
            if end_date is not None
            else None
        )
    except (ValueError, OverflowError):
        raise HTTPException(
            status_code=422, detail="Invalid billing date range"
        ) from None

    organization_id = user.selected_organization_id
    wallet = await get_or_create_wallet(organization_id)
    ledger = await db_client.list_ledger_entries(
        organization_id=organization_id,
        page=page,
        limit=limit,
        entry_types=_LEDGER_ENTRY_TYPES.get(entry_type) if entry_type else None,
        start_at=start_at,
        end_at=end_at,
    )

    workflow_ids_by_run_id: dict[int, int] = {}
    for run_id in {e.workflow_run_id for e in ledger.entries if e.workflow_run_id}:
        workflow_run = await db_client.get_workflow_run(
            run_id, organization_id=organization_id
        )
        if workflow_run is not None:
            workflow_ids_by_run_id[run_id] = workflow_run.workflow_id

    balance = _to_major(wallet.balance_minor)
    used = _to_major(ledger.total_debits_minor)
    managed_models = (
        await get_resolved_ai_model_configuration(organization_id=organization_id)
    ).effective.is_managed
    tier = BILLING_TIER_MANAGED if managed_models else BILLING_TIER_BYOK
    return BillingCreditsResponse(
        total_credits_used=used,
        remaining_credits=balance,
        total_quota=round(balance + used, 2),
        billing_enabled=billing_config.BILLING_ENABLED,
        payments_enabled=billing_config.razorpay_configured(),
        price_per_minute=_to_major(price_per_minute_for_tier(tier)),
        managed_models=managed_models,
        min_topup=_to_major(billing_config.BILLING_MIN_TOPUP_MINOR),
        topup_bonus_tiers=[
            TopupBonusTier(amount=_to_major(amount), bonus_percent=percent)
            for amount, percent in billing_config.BILLING_TOPUP_BONUS_TIERS
        ],
        account=BillingAccountResponse(
            organization_id=organization_id,
            balance_credits=balance,
            currency=wallet.currency,
        ),
        ledger_entries=[
            BillingLedgerEntryResponse(
                id=entry.id,
                entry_type=entry.entry_type,
                origin=entry.origin,
                credits_delta=_to_major(entry.amount_minor),
                balance_after=_to_major(entry.balance_after_minor),
                amount_minor=(
                    int(entry.amount_minor) if entry.entry_type == "purchase" else None
                ),
                amount_currency=entry.currency,
                workflow_run_id=entry.workflow_run_id,
                workflow_id=workflow_ids_by_run_id.get(entry.workflow_run_id),
                billable_quantity=(
                    round(entry.billable_seconds / 60, 2)
                    if entry.billable_seconds
                    else None
                ),
                quantity_unit="minute" if entry.billable_seconds else None,
                description=entry.description,
                created_at=entry.created_at.isoformat() if entry.created_at else "",
            )
            for entry in ledger.entries
        ],
        total_count=ledger.total_count,
        page=page,
        limit=limit,
        total_pages=(ledger.total_count + limit - 1) // limit,
        month_spend=[
            SpendLine(
                kind=f"{row['origin'] or 'other'}:{row['billing_tier'] or BILLING_TIER_BYOK}",
                label=_SPEND_LABELS.get(
                    (row["origin"], row["billing_tier"] or BILLING_TIER_BYOK),
                    (row["origin"] or "Other").replace("_", " ").capitalize(),
                ),
                amount=_to_major(row["amount_minor"]),
                minutes=round(row["seconds"] / 60, 2),
                count=row["count"],
            )
            for row in await db_client.spend_by_type(
                organization_id=organization_id,
                start_at=datetime.now(zone)
                .replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                .astimezone(UTC),
            )
        ],
    )


@router.post("/billing/topup/orders", response_model=TopUpOrderResponse)
async def create_topup_order_route(
    request: CreateTopUpOrderRequest,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    """Create a Razorpay order for a wallet top-up."""
    try:
        order = await create_topup_order(
            organization_id=user.selected_organization_id,
            amount_minor=round(request.amount * 100),
            user_id=user.id,
        )
    except BillingError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    return TopUpOrderResponse(**order)


@router.post("/billing/topup/confirm")
async def confirm_topup_route(
    request: ConfirmTopUpRequest,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    """Verify a Razorpay Checkout payment and credit the wallet."""
    try:
        await confirm_checkout_payment(
            organization_id=user.selected_organization_id,
            order_id=request.razorpay_order_id,
            payment_id=request.razorpay_payment_id,
            signature=request.razorpay_signature,
        )
    except BillingError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    return {"success": True}


FILTERS_DESCRIPTION = """\
JSON-encoded array of filter objects. Each object has the shape:

```json
{ "attribute": "<name>", "type": "<type>", "value": <value> }
```

Supported `attribute` / `type` / `value` combinations:

| attribute       | type          | value shape                                  | matches                                              |
|-----------------|---------------|----------------------------------------------|------------------------------------------------------|
| `runId`         | `number`      | `{ "value": 12345 }`                         | exact run id                                         |
| `workflowId`    | `number`      | `{ "value": 42 }`                            | exact agent (workflow) id                            |
| `campaignId`    | `number`      | `{ "value": 7 }`                             | exact campaign id                                    |
| `callerNumber`  | `text`        | `{ "value": "415555" }`                      | substring match on `initial_context.caller_number`   |
| `calledNumber`  | `text`        | `{ "value": "9911848" }`                     | substring match on `initial_context.called_number`   |
| `dispositionCode` | `multiSelect` | `{ "codes": ["XFER", "DNC"] }`             | any of the codes in `gathered_context.mapped_call_disposition` |
| `duration`      | `numberRange` | `{ "min": 60, "max": 300 }`                  | call duration (seconds), inclusive bounds            |
| `callDirection` | `radio`       | `{ "status": "inbound" }`                    | `inbound` or `outbound`; any other value matches all |
| `callChannel`   | `radio`       | `{ "status": "telephony" }`                  | `telephony`, `web`, or `chat` — the group of run modes for that channel |

Unknown attributes and unsupported `type` values are silently ignored.

Date filtering on this endpoint is done via the dedicated `start_date` / `end_date` query params, not via a `dateRange` filter object.
"""


@router.get("/usage/runs", response_model=UsageHistoryResponse)
async def get_usage_history(
    start_date: Optional[str] = Query(
        None,
        description="ISO 8601 date-time string (UTC). Lower bound (inclusive) on `created_at`.",
        examples=["2026-04-01T00:00:00Z"],
    ),
    end_date: Optional[str] = Query(
        None,
        description="ISO 8601 date-time string (UTC). Upper bound (inclusive) on `created_at`.",
        examples=["2026-05-01T00:00:00Z"],
    ),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    filters: Optional[str] = Query(
        None,
        description=FILTERS_DESCRIPTION,
        examples=[
            '[{"attribute":"callerNumber","type":"text","value":{"value":"415555"}}]',
            '[{"attribute":"campaignId","type":"number","value":{"value":7}},'
            '{"attribute":"duration","type":"numberRange","value":{"min":60,"max":300}}]',
            '[{"attribute":"dispositionCode","type":"multiSelect","value":{"codes":["XFER","DNC"]}}]',
        ],
    ),
    sort_by: Optional[str] = Query(
        None,
        description="Field to sort by ('duration'). Defaults to `created_at`.",
        examples=["duration"],
    ),
    sort_order: str = Query(
        "desc",
        description="Sort order ('asc' or 'desc').",
        pattern="^(asc|desc)$",
    ),
    user: UserModel = Depends(get_user),
):
    """Get paginated workflow runs with usage for the organization."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")

    # Parse dates if provided
    start_dt = datetime.fromisoformat(start_date) if start_date else None
    end_dt = datetime.fromisoformat(end_date) if end_date else None

    # Parse filters if provided
    parsed_filters = None
    if filters:
        try:
            parsed_filters = json.loads(filters)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid filters format")

    try:
        offset = (page - 1) * limit
        (
            runs,
            total_count,
            total_tokens,
            total_duration,
        ) = await db_client.get_usage_history(
            user.selected_organization_id,
            start_date=start_dt,
            end_date=end_dt,
            limit=limit,
            offset=offset,
            filters=parsed_filters,
            sort_by=sort_by,
            sort_order=sort_order,
        )

        total_pages = (total_count + limit - 1) // limit

        sees_money = await has_permission(user, P.BILLING_VIEW)
        charged = (
            await db_client.charged_minor_by_run([run["id"] for run in runs])
            if sees_money
            else {}
        )
        for run in runs:
            if not sees_money:
                run["charge_usd"] = None  # durations stay visible, money does not
            if run["id"] in charged:
                run["charged"] = _to_major(charged[run["id"]])
            public_access_token = run.get("public_access_token")
            run["transcript_public_url"] = artifact_url(
                public_access_token, "transcript"
            )
            run["recording_public_url"] = artifact_url(public_access_token, "recording")
            run["user_recording_public_url"] = (
                artifact_url(public_access_token, "user_recording")
                if has_recording_track(run.get("extra"), "user")
                else None
            )
            run["bot_recording_public_url"] = (
                artifact_url(public_access_token, "bot_recording")
                if has_recording_track(run.get("extra"), "bot")
                else None
            )
            run.pop("extra", None)

        return {
            "runs": runs,
            "total_tokens": total_tokens,
            "total_duration_seconds": total_duration,
            "total_count": total_count,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/usage/runs/report")
async def download_usage_runs_report(
    start_date: Optional[str] = Query(
        None,
        description="ISO 8601 date-time string (UTC). Lower bound (inclusive) on `created_at`.",
    ),
    end_date: Optional[str] = Query(
        None,
        description="ISO 8601 date-time string (UTC). Upper bound (inclusive) on `created_at`.",
    ),
    filters: Optional[str] = Query(
        None,
        description=FILTERS_DESCRIPTION,
    ),
    user: UserModel = Depends(get_user),
) -> StreamingResponse:
    """Download a CSV of runs matching the same filters as `/usage/runs`."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")

    start_dt = datetime.fromisoformat(start_date) if start_date else None
    end_dt = datetime.fromisoformat(end_date) if end_date else None

    parsed_filters = None
    if filters:
        try:
            parsed_filters = json.loads(filters)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid filters format")

    output, filename = await generate_usage_runs_report_csv(
        user.selected_organization_id,
        start_date=start_dt,
        end_date=end_dt,
        filters=parsed_filters,
    )

    return StreamingResponse(
        output,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/usage/daily-breakdown", response_model=DailyUsageBreakdownResponse)
async def get_daily_usage_breakdown(
    days: int = Query(7, ge=1, le=30, description="Number of days to include"),
    user: UserModel = Depends(get_user),
):
    """Get daily usage breakdown for the last N days. Only available for organizations with pricing."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")

    try:
        # Get organization to check if it has pricing
        org = await db_client.get_organization_by_id(user.selected_organization_id)
        if not org or org.price_per_second_usd is None:
            raise HTTPException(
                status_code=400,
                detail="Daily breakdown is only available for organizations with pricing configured",
            )

        # Calculate date range
        end_date = datetime.now()
        start_date = end_date - timedelta(days=days - 1)
        start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)

        # Get daily breakdown
        breakdown = await db_client.get_daily_usage_breakdown(
            user.selected_organization_id,
            start_date,
            end_date,
            org.price_per_second_usd,
        )

        return breakdown
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
