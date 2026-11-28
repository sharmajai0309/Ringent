"""Billing configuration, read from the environment.

All money values are in the currency's minor unit (paise for INR).
"""

import json
import os


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


BILLING_ENABLED = os.getenv("BILLING_ENABLED", "false").lower() == "true"
BILLING_CURRENCY = os.getenv("BILLING_CURRENCY", "INR")

# Platform price per call minute, charged per second of call time, for calls
# on the customer's own provider keys (BYOK).
BILLING_PRICE_PER_MINUTE_MINOR = _int_env("BILLING_PRICE_PER_MINUTE_MINOR", 200)
# Price per minute for calls on Ringent-managed models, where the platform
# pays the LLM, transcription and voice providers. Covers that cost plus margin.
# Rs 6 (GST included): measured cost is about Rs 2.30 for the models plus about Rs 0.45 for the phone
# line (Plivo India Rs 0.38 a minute, rounded up), so Rs 4 left 16% after GST and the payment fee.
# See PRODUCTION_CHECKLIST.md "Pricing" for the arithmetic; change it from the environment.
BILLING_MANAGED_PRICE_PER_MINUTE_MINOR = _int_env(
    "BILLING_MANAGED_PRICE_PER_MINUTE_MINOR", 600
)
# Each call that is still running holds this many minutes of the wallet, so calls running together cannot
# spend more than the balance; a new call may only use what is left after them. See ``call_budget``.
BILLING_CALL_RESERVE_MINUTES = _int_env("BILLING_CALL_RESERVE_MINUTES", 5)
# Calls are refused while the balance is below this amount.
BILLING_MIN_BALANCE_MINOR = _int_env(
    "BILLING_MIN_BALANCE_MINOR", BILLING_PRICE_PER_MINUTE_MINOR
)
# The owner is emailed once when a call takes the balance below this many
# minutes of calls (at the rate the call was billed at).
BILLING_LOW_BALANCE_MINUTES = _int_env("BILLING_LOW_BALANCE_MINUTES", 10)
# One-time credit given to every new organization's wallet.
BILLING_SIGNUP_CREDIT_MINOR = _int_env("BILLING_SIGNUP_CREDIT_MINOR", 0)

BILLING_MIN_TOPUP_MINOR = _int_env("BILLING_MIN_TOPUP_MINOR", 10_000)


# Bonus credit on a top-up: (smallest amount in paise, bonus percent), the highest tier the payment
# reaches applies to the whole payment, and this list is also the list of packs the UI offers (so it is the
# only place the packs are defined). The biggest tier must keep the managed minute above the margin floor
# (api/tests/test_billing_pricing.py checks it). JSON, e.g. [[50000,0],[100000,5]]. A list with a
# non-positive amount or a percent outside 0-100 is ignored and the default is used.
_DEFAULT_TIERS = [
    (50_000, 0),
    (100_000, 5),
    (250_000, 10),
    (500_000, 15),
    (1_000_000, 20),
]


def _bonus_tiers() -> list[tuple[int, int]]:
    try:
        raw = json.loads(os.getenv("BILLING_TOPUP_BONUS_TIERS", "") or "null")
        tiers = sorted((int(a), int(p)) for a, p in raw) if raw else _DEFAULT_TIERS
    except (ValueError, TypeError):
        return list(_DEFAULT_TIERS)
    if any(a <= 0 or not 0 <= p <= 100 for a, p in tiers):
        return list(_DEFAULT_TIERS)
    return tiers


BILLING_TOPUP_BONUS_TIERS = _bonus_tiers()
BILLING_MAX_TOPUP_MINOR = _int_env("BILLING_MAX_TOPUP_MINOR", 50_000_000)

# Billing test mode (api/services/billing/test_mode.py): admin-only helpers that add test credit and
# simulate payments, refunds and call usage. Off unless BILLING_TEST_MODE_ENABLED=true, and never on when
# ENVIRONMENT=production, whatever this says. Every row it writes is marked as a test.
BILLING_TEST_MODE_ENABLED = (
    os.getenv("BILLING_TEST_MODE_ENABLED", "false").lower() == "true"
)
BILLING_TEST_MAX_GRANT_MINOR = _int_env("BILLING_TEST_MAX_GRANT_MINOR", 1_000_000)
BILLING_TEST_DAILY_CAP_MINOR = _int_env("BILLING_TEST_DAILY_CAP_MINOR", 5_000_000)

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
RAZORPAY_API_BASE = os.getenv("RAZORPAY_API_BASE", "https://api.razorpay.com/v1")


def razorpay_configured() -> bool:
    return bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)
