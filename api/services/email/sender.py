import asyncio
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

import httpx
from loguru import logger

from api import constants

RESEND_URL = "https://api.resend.com/emails"


class EmailError(Exception):
    pass


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    html: str


def email_configured() -> bool:
    """True when emails actually leave the server (not just the log)."""
    if constants.EMAIL_PROVIDER == "resend":
        return bool(constants.RESEND_API_KEY)
    if constants.EMAIL_PROVIDER == "smtp":
        return bool(constants.SMTP_HOST)
    return False


async def send_email(email: Email) -> None:
    provider = constants.EMAIL_PROVIDER
    if provider == "resend":
        await _send_resend(email)
    elif provider == "smtp":
        await asyncio.to_thread(_send_smtp, email)
    else:
        logger.info(
            "Email (EMAIL_PROVIDER=log) to {}: {}\n{}",
            email.to,
            email.subject,
            email.text,
        )


async def _send_resend(email: Email) -> None:
    if not constants.RESEND_API_KEY:
        raise EmailError("RESEND_API_KEY is not set")
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {constants.RESEND_API_KEY}"},
            json={
                "from": constants.EMAIL_FROM,
                "to": [email.to],
                "subject": email.subject,
                "text": email.text,
                "html": email.html,
            },
        )
    if response.status_code >= 300:
        raise EmailError(
            f"Resend returned {response.status_code}: {response.text[:200]}"
        )


def _send_smtp(email: Email) -> None:
    if not constants.SMTP_HOST:
        raise EmailError("SMTP_HOST is not set")
    message = EmailMessage()
    message["From"] = constants.EMAIL_FROM
    message["To"] = email.to
    message["Subject"] = email.subject
    message.set_content(email.text)
    message.add_alternative(email.html, subtype="html")
    try:
        with smtplib.SMTP(constants.SMTP_HOST, constants.SMTP_PORT, timeout=15) as smtp:
            if constants.SMTP_USE_TLS:
                smtp.starttls()
            if constants.SMTP_USERNAME:
                smtp.login(constants.SMTP_USERNAME, constants.SMTP_PASSWORD or "")
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError) as e:
        raise EmailError(f"SMTP send failed: {e}") from e
