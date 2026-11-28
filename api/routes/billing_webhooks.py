from fastapi import APIRouter, Header, HTTPException, Request

from api.services.billing import BillingError, handle_razorpay_webhook

router = APIRouter(prefix="/billing", tags=["billing"])


@router.post("/razorpay/webhook", include_in_schema=False)
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str = Header(default=""),
):
    """Razorpay webhook (payment.captured / order.paid / payment.failed / refund.processed). Authenticated by its
    HMAC signature, so wallet credit does not depend on the browser returning."""
    raw_body = await request.body()
    try:
        await handle_razorpay_webhook(raw_body, x_razorpay_signature)
    except BillingError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    return {"status": "ok"}
