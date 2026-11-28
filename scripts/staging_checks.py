"""Real (not mocked) checks against the providers' TEST/STAGING accounts. No call is placed, no money moves.

    set -a; . api/.env; set +a
    PYTHONPATH=. python scripts/staging_checks.py

Razorpay: refuses live keys (rzp_live_). With test keys it creates and reads back a Rs 1 test order (test mode: no money),
and checks webhook signing if RAZORPAY_WEBHOOK_SECRET is set. Plivo: only with PLIVO_STAGING_AUTH_ID and
PLIVO_STAGING_AUTH_TOKEN; reads the account, its numbers and the application's answer URL and compares it with
PUBLIC_BASE_URL. Calls, transfers, recordings, failed calls and a browser checkout need a person and a phone:
see the manual list printed at the end. Every line is labelled PASS / FAIL / NOT TESTED."""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import sys
import urllib.request

RESULTS: list[tuple[str, str, str]] = []


def note(name, label, detail=""):
    RESULTS.append((name, label, detail))


async def razorpay_checks():
    from api.services.billing import config, razorpay

    key = config.RAZORPAY_KEY_ID
    if not key or not config.RAZORPAY_KEY_SECRET:
        note("razorpay keys", "NOT TESTED", "no keys")
        return
    if not key.startswith("rzp_test_"):
        note("razorpay keys", "FAIL", "not a test key; refusing to run")
        return
    note("razorpay keys", "PASS", "test mode key")
    try:
        order = await razorpay.create_order(
            amount_minor=100,
            currency="INR",
            receipt="staging-check",
            notes={"purpose": "staging check"},
        )
        note(
            "razorpay test order create",
            "PASS"
            if order.get("status") == "created" and order.get("amount") == 100
            else "FAIL",
            order.get("id", ""),
        )
    except Exception as e:  # noqa: BLE001
        note("razorpay test order create", "FAIL", type(e).__name__)
        return
    secret = config.RAZORPAY_WEBHOOK_SECRET
    if secret:
        body = json.dumps({"event": "payment.captured"}).encode()
        sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        ok = razorpay.verify_webhook_signature(
            body, sig
        ) and not razorpay.verify_webhook_signature(body, "0" * 64)
        note("razorpay webhook signature", "PASS" if ok else "FAIL")
    else:
        note(
            "razorpay webhook signature",
            "NOT TESTED",
            "RAZORPAY_WEBHOOK_SECRET empty (create the webhook in the dashboard)",
        )


def plivo_checks():
    auth_id, token = (
        os.getenv("PLIVO_STAGING_AUTH_ID"),
        os.getenv("PLIVO_STAGING_AUTH_TOKEN"),
    )
    if not auth_id or not token:
        note(
            "plivo account",
            "NOT TESTED",
            "PLIVO_STAGING_AUTH_ID / PLIVO_STAGING_AUTH_TOKEN not set",
        )
        return
    auth = "Basic " + base64.b64encode(f"{auth_id}:{token}".encode()).decode()

    def get(path):
        req = urllib.request.Request(
            f"https://api.plivo.com/v1/Account/{auth_id}/{path}",
            headers={"Authorization": auth},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    try:
        get("")
        note("plivo account", "PASS")
        numbers = get("Number/").get("objects", [])
        note(
            "plivo numbers", "PASS" if numbers else "FAIL", f"{len(numbers)} number(s)"
        )
        base = os.getenv("PUBLIC_BASE_URL", "")
        apps = get("Application/").get("objects", [])
        hits = [
            a for a in apps if base and (a.get("answer_url") or "").startswith(base)
        ]
        note(
            "plivo answer url -> this backend",
            "PASS" if hits else "FAIL",
            f"PUBLIC_BASE_URL={base or 'unset'}",
        )
    except Exception as e:  # noqa: BLE001
        note("plivo account", "FAIL", type(e).__name__)


MANUAL = [
    "plivo inbound call: call the FitZone number; the receptionist answers; a run appears under the right business and agent",
    "plivo outbound call: start the follow-up agent to a team phone; caller id is the business number",
    "plivo webhook signature: a forged request to the answer URL is refused (mocked test: api/tests/telephony/plivo)",
    "plivo recording and status: the run shows duration, status and a playable recording",
    "plivo transfer: ask the agent for a person; the call reaches the transfer number",
    "plivo failed call: call with an empty wallet / outside hours; the caller hears the refusal, the run is marked failed",
    "razorpay test checkout in a browser with a test card; the wallet gains the amount plus the bonus once",
    "razorpay webhook: with a public URL (tunnel) and the secret set, a payment credits once even if the browser closes",
    "razorpay refund from the dashboard (test mode): the wallet loses the purchase and its bonus",
]


async def main():
    if os.getenv("ENVIRONMENT") == "production":
        sys.exit("Refusing to run in production.")
    await razorpay_checks()
    plivo_checks()
    for name, label, detail in RESULTS:
        print(f"{label:11} {name}" + (f"  ({detail})" if detail else ""))
    print("\nNEEDS A PERSON (NOT TESTED until done on staging):")
    for m in MANUAL:
        print(f"  [ ] {m}")


if __name__ == "__main__":
    asyncio.run(main())
