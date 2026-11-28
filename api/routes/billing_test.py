"""Billing test mode for platform admins (see api/services/billing/test_mode.py).

Every route besides ``/status`` answers 404 unless test mode is enabled, so in production the
surface does not exist. Every change is audited."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_superuser
from api.services.billing import BillingError, test_mode
from api.services.platform import plans
from api.services.security import audit

router = APIRouter(prefix="/superuser/billing-test", tags=["billing-test"])


def _on() -> None:
    if not test_mode.enabled():
        raise HTTPException(status_code=404, detail="Billing test mode is off.")


async def _run(request, user, org_id, action, details, call):
    try:
        result = await call
    except BillingError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except plans.PlanError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message) from e
    await audit.record(
        f"billing_test.{action}",
        user=user,
        organization_id=org_id,
        details={**details, "test": True},
        request=request,
    )
    return result


class TestModeStatus(BaseModel):
    enabled: bool
    environment: str | None
    max_grant_minor: int
    daily_cap_minor: int
    min_topup_minor: int
    currency: str
    gateway_configured: bool


class TestOrganization(BaseModel):
    id: int
    name: str


class TestLedgerEntry(BaseModel):
    id: int
    entry_type: str
    amount_minor: int
    balance_after_minor: int
    description: str | None
    created_at: str
    is_test: bool
    razorpay_order_id: str | None = None
    razorpay_payment_id: str | None = None


class TestOrganizationWallet(BaseModel):
    organization_id: int
    balance_minor: int
    currency: str
    plan_code: str | None
    ledger: list[TestLedgerEntry]


class GrantRequest(BaseModel):
    organization_id: int
    amount_minor: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=200)


class PaymentRequest(BaseModel):
    organization_id: int
    amount_minor: int = Field(gt=0)
    outcome: Literal["success", "failed", "amount_mismatch"] = "success"
    deliveries: int = Field(default=1, ge=1, le=5)


class RefundRequest(BaseModel):
    organization_id: int
    payment_id: str


class CallRequest(BaseModel):
    organization_id: int
    seconds: int = Field(gt=0)
    managed: bool = True


class PlanRequest(BaseModel):
    organization_id: int
    plan_code: str


@router.get("/status")
async def get_status(_: UserModel = Depends(get_superuser)) -> TestModeStatus:
    return TestModeStatus(**test_mode.status())


@router.get("/organizations")
async def list_organizations(
    _: UserModel = Depends(get_superuser),
) -> list[TestOrganization]:
    _on()
    return [
        TestOrganization(id=i, name=n)
        for i, n in await db_client.list_test_organizations()
    ]


@router.get("/organizations/{organization_id}")
async def get_organization_wallet(
    organization_id: int, _: UserModel = Depends(get_superuser)
) -> TestOrganizationWallet:
    _on()
    wallet = await db_client.get_wallet(organization_id)
    page = await db_client.list_ledger_entries(
        organization_id=organization_id, page=1, limit=30
    )
    ent = await plans.entitlement(organization_id)
    return TestOrganizationWallet(
        organization_id=organization_id,
        balance_minor=int(wallet.balance_minor) if wallet else 0,
        currency=wallet.currency if wallet else "INR",
        plan_code=ent[1].code if ent else None,
        ledger=[
            TestLedgerEntry(
                id=e.id,
                entry_type=e.entry_type,
                amount_minor=int(e.amount_minor),
                balance_after_minor=int(e.balance_after_minor),
                description=e.description,
                created_at=e.created_at.isoformat(),
                is_test=test_mode.is_test_entry(e),
                razorpay_order_id=e.razorpay_order_id,
                razorpay_payment_id=e.razorpay_payment_id,
            )
            for e in page.entries
        ],
    )


@router.get("/bonus-preview")
async def bonus_preview(amount_minor: int, _: UserModel = Depends(get_superuser)):
    _on()
    return test_mode.bonus_preview(amount_minor)


@router.post("/grant")
async def grant(
    body: GrantRequest, request: Request, user: UserModel = Depends(get_superuser)
):
    _on()
    return await _run(
        request,
        user,
        body.organization_id,
        "grant",
        {"amount_minor": body.amount_minor},
        test_mode.grant(body.organization_id, body.amount_minor, body.note, user.id),
    )


@router.post("/payments")
async def simulate_payment(
    body: PaymentRequest, request: Request, user: UserModel = Depends(get_superuser)
):
    _on()
    return await _run(
        request,
        user,
        body.organization_id,
        "payment",
        body.model_dump(),
        test_mode.simulate_payment(
            body.organization_id,
            body.amount_minor,
            body.outcome,
            body.deliveries,
            user.id,
        ),
    )


@router.post("/refunds")
async def simulate_refund(
    body: RefundRequest, request: Request, user: UserModel = Depends(get_superuser)
):
    _on()
    return await _run(
        request,
        user,
        body.organization_id,
        "refund",
        {"payment_id": body.payment_id},
        test_mode.simulate_refund(body.organization_id, body.payment_id),
    )


@router.post("/calls")
async def simulate_call(
    body: CallRequest, request: Request, user: UserModel = Depends(get_superuser)
):
    _on()
    return await _run(
        request,
        user,
        body.organization_id,
        "call",
        {"seconds": body.seconds, "managed": body.managed},
        test_mode.simulate_call(body.organization_id, body.seconds, body.managed),
    )


@router.post("/plan")
async def change_plan(
    body: PlanRequest, request: Request, user: UserModel = Depends(get_superuser)
):
    _on()
    return await _run(
        request,
        user,
        body.organization_id,
        "plan",
        {"plan_code": body.plan_code},
        test_mode.change_plan(body.organization_id, body.plan_code, user.id),
    )
