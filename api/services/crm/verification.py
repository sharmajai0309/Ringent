"""Proving a caller is the member before the phone agent shares anything private.

The agent asks the backend to send a one-time code to the number registered on the member's record (never to
a number the caller says), the caller reads it back, and the backend compares it. The model never decides:
private CRM operations ask ``is_verified`` for this call and this contact. A matching caller id or a name is
not proof.

Codes: 6 digits from ``secrets``, stored as an HMAC (keyed by the data key), single use, valid
``OTP_TTL_SECONDS``, at most ``OTP_MAX_ATTEMPTS`` tries and ``OTP_MAX_SENDS`` sends per call with
``OTP_RESEND_SECONDS`` between sends. A success is valid for the same call for ``OTP_VERIFIED_SECONDS``.
Codes are never logged or returned.

Sending: ``OTP_SENDER``.
* ``test`` keeps codes in memory for automated tests and refuses to work in production.
* ``plivo`` sends an SMS through Plivo's Message API. India requires DLT registration: a header (sender id),
  an approved template whose text matches ``OTP_SMS_TEXT`` and the entity / template ids. Every one of
  ``OTP_SMS_AUTH_ID``, ``OTP_SMS_AUTH_TOKEN``, ``OTP_SMS_SENDER``, ``OTP_SMS_DLT_ENTITY_ID``,
  ``OTP_SMS_DLT_TEMPLATE_ID`` must be set or no sender exists.
Anything missing or failing is closed: the agent is told verification is unavailable and shares nothing private.
Sending is retried on a network error or a 5xx answer (``OTP_SMS_RETRIES``), never on a 4xx."""

import hashlib
import hmac
import os
import secrets

from api import constants
from api.db import db_client
from api.enums import Environment
from api.services import clock


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


OTP_TTL_SECONDS = _int("OTP_TTL_SECONDS", 300)
OTP_MAX_ATTEMPTS = _int("OTP_MAX_ATTEMPTS", 5)
OTP_MAX_SENDS = _int("OTP_MAX_SENDS", 3)
OTP_RESEND_SECONDS = _int("OTP_RESEND_SECONDS", 30)
OTP_VERIFIED_SECONDS = _int("OTP_VERIFIED_SECONDS", 1800)
OTP_SENDER = os.getenv("OTP_SENDER", "")


class TestOtpSender:
    """Keeps the last code per number in memory so a test can read it. Never available in production."""

    outbox: dict[str, str] = {}

    async def send(self, phone: str, code: str) -> bool:
        if constants.ENVIRONMENT == Environment.PRODUCTION.value:
            return False
        self.outbox[phone] = code
        return True


class PlivoSmsSender:
    """Plivo Message API with India DLT fields. The code is only in the request body, never in a log line."""

    API = os.getenv("OTP_SMS_API_BASE", "https://api.plivo.com/v1")

    def __init__(
        self,
        auth_id,
        auth_token,
        src,
        entity_id,
        template_id,
        text,
        retries,
        transport=None,
    ):
        self.auth_id, self.auth_token, self.src = auth_id, auth_token, src
        self.entity_id, self.template_id, self.text = entity_id, template_id, text
        self.retries, self.transport = retries, transport

    async def send(self, phone: str, code: str) -> bool:
        import asyncio

        import httpx
        from loguru import logger

        body = {
            "src": self.src,
            "dst": phone.lstrip("+"),
            "text": self.text.replace("{code}", code),
            "dlt_entity_id": self.entity_id,
            "dlt_template_id": self.template_id,
        }
        url = f"{self.API}/Account/{self.auth_id}/Message/"
        for attempt in range(self.retries + 1):
            try:
                async with httpx.AsyncClient(
                    timeout=10, transport=self.transport
                ) as client:
                    r = await client.post(
                        url, json=body, auth=(self.auth_id, self.auth_token)
                    )
                if r.status_code < 300:
                    return True
                if r.status_code < 500:
                    logger.warning(f"OTP SMS refused by the provider ({r.status_code})")
                    return False
                logger.warning(
                    f"OTP SMS provider error ({r.status_code}), attempt {attempt + 1}"
                )
            except httpx.HTTPError as e:
                logger.warning(
                    f"OTP SMS not sent ({type(e).__name__}), attempt {attempt + 1}"
                )
            if attempt < self.retries:
                await asyncio.sleep(0.5 * (attempt + 1))
        return False


def sender():
    """The configured sender, or None (verification unavailable). Never the test sender in production."""
    if OTP_SENDER == "test":
        return (
            TestOtpSender()
            if constants.ENVIRONMENT != Environment.PRODUCTION.value
            else None
        )
    if OTP_SENDER == "plivo":
        values = {
            k: os.getenv(k, "")
            for k in (
                "OTP_SMS_AUTH_ID",
                "OTP_SMS_AUTH_TOKEN",
                "OTP_SMS_SENDER",
                "OTP_SMS_DLT_ENTITY_ID",
                "OTP_SMS_DLT_TEMPLATE_ID",
            )
        }
        if not all(values.values()):
            return None
        text = os.getenv(
            "OTP_SMS_TEXT",
            "Your verification code is {code}. Do not share it with anyone.",
        )
        if "{code}" not in text:
            return None
        return PlivoSmsSender(
            values["OTP_SMS_AUTH_ID"],
            values["OTP_SMS_AUTH_TOKEN"],
            values["OTP_SMS_SENDER"],
            values["OTP_SMS_DLT_ENTITY_ID"],
            values["OTP_SMS_DLT_TEMPLATE_ID"],
            text,
            _int("OTP_SMS_RETRIES", 2),
        )
    return None


def _hash(code: str, row_salt: str) -> str:
    key = (constants.DATA_ENCRYPTION_KEY or constants.OSS_JWT_SECRET).encode()
    return hmac.new(key, f"{row_salt}:{code}".encode(), hashlib.sha256).hexdigest()


def _salt(organization_id: int, run_id: int, contact_id: int) -> str:
    return f"{organization_id}:{run_id}:{contact_id}"


async def send_code(
    organization_id: int, business_id: int, run_id: int, contact_id: int, phone: str
) -> str:
    """Returns ``sent``, ``wait`` (resend too soon), ``limit`` (too many sends) or ``unavailable``."""
    out = sender()
    if out is None:
        return "unavailable"
    code = f"{secrets.randbelow(10**6):06d}"
    stored = await db_client.issue_member_code(
        organization_id=organization_id,
        business_id=business_id,
        run_id=run_id,
        contact_id=contact_id,
        code_hash=_hash(code, _salt(organization_id, run_id, contact_id)),
        now=clock.now(),
        ttl_seconds=OTP_TTL_SECONDS,
        max_sends=OTP_MAX_SENDS,
        resend_seconds=OTP_RESEND_SECONDS,
    )
    if stored != "issued":
        return stored
    return "sent" if await out.send(phone, code) else "unavailable"


async def check_code(
    organization_id: int, run_id: int, contact_id: int, code: str
) -> str:
    """Returns ``verified``, ``wrong``, ``expired``, ``locked`` (too many tries) or ``no_code``."""
    given = "".join(ch for ch in str(code or "") if ch.isdigit())
    expected = _hash(given, _salt(organization_id, run_id, contact_id))
    return await db_client.check_member_code(
        organization_id=organization_id,
        run_id=run_id,
        contact_id=contact_id,
        matches=lambda stored: (
            len(given) == 6 and hmac.compare_digest(stored, expected)
        ),
        now=clock.now(),
        max_attempts=OTP_MAX_ATTEMPTS,
        verified_seconds=OTP_VERIFIED_SECONDS,
    )


async def is_verified(
    organization_id: int, run_id: int | None, contact_id: int
) -> bool:
    if run_id is None:
        return False
    until = await db_client.member_verified_until(organization_id, run_id, contact_id)
    return until is not None and clock.now() <= until
