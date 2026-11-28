"""Minimal Razorpay client: create orders and verify signatures."""

import hashlib
import hmac

import httpx

from api.services.billing import config


class RazorpayError(Exception):
    pass


def _hmac_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_checkout_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Signature Razorpay Checkout returns to the browser after payment."""
    if not (config.RAZORPAY_KEY_SECRET and order_id and payment_id and signature):
        return False
    expected = _hmac_hex(
        config.RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}".encode()
    )
    return hmac.compare_digest(expected, signature)


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    if not (config.RAZORPAY_WEBHOOK_SECRET and signature):
        return False
    expected = _hmac_hex(config.RAZORPAY_WEBHOOK_SECRET, raw_body)
    return hmac.compare_digest(expected, signature)


async def create_order(
    *, amount_minor: int, currency: str, receipt: str, notes: dict
) -> dict:
    if not config.razorpay_configured():
        raise RazorpayError("Razorpay is not configured")
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as client:
        response = await client.post(
            f"{config.RAZORPAY_API_BASE}/orders",
            auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET),
            json={
                "amount": amount_minor,
                "currency": currency,
                "receipt": receipt[:40],
                "notes": notes,
            },
        )
    if response.status_code >= 400:
        raise RazorpayError(
            f"Razorpay order failed ({response.status_code}): {response.text}"
        )
    return response.json()
