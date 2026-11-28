"""Transactional email: verification, password reset and team invites.

The provider comes from ``EMAIL_PROVIDER``: Resend's HTTP API, plain SMTP, or
"log" (the default), which writes the message to the API log so local
development works without an email account.
"""

from api.services.email.sender import EmailError, email_configured, send_email
from api.services.email.templates import (
    invite_email,
    low_balance_email,
    organization_status_email,
    password_reset_email,
    platform_balance_email,
    verification_email,
)

__all__ = [
    "EmailError",
    "email_configured",
    "invite_email",
    "low_balance_email",
    "platform_balance_email",
    "organization_status_email",
    "password_reset_email",
    "send_email",
    "verification_email",
]
