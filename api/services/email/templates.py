from html import escape

from api.services.email.sender import Email


def _html(heading: str, body: str, button_label: str, link: str, footer: str) -> str:
    link = escape(link, quote=True)
    return f"""<!doctype html>
<html><body style="margin:0;padding:24px;background:#f5f5f4;font-family:Arial,sans-serif;color:#1c1917">
<table role="presentation" width="100%" style="max-width:520px;margin:0 auto;background:#fff;border-radius:8px;padding:32px">
<tr><td>
<p style="font-size:18px;font-weight:bold;margin:0 0 16px">Ringent</p>
<h1 style="font-size:20px;margin:0 0 12px">{escape(heading)}</h1>
<p style="font-size:15px;line-height:1.5;margin:0 0 24px">{escape(body)}</p>
<a href="{link}" style="display:inline-block;background:#1c1917;color:#fff;text-decoration:none;padding:12px 20px;border-radius:6px;font-size:15px">{escape(button_label)}</a>
<p style="font-size:13px;line-height:1.5;color:#78716c;margin:24px 0 0">If the button doesn't work, open this link:<br><a href="{link}" style="color:#78716c;word-break:break-all">{link}</a></p>
<p style="font-size:13px;line-height:1.5;color:#78716c;margin:16px 0 0">{escape(footer)}</p>
</td></tr></table>
</body></html>"""


def verification_email(to: str, link: str) -> Email:
    body = "Confirm your email address to start making calls with Ringent."
    footer = "If you didn't create a Ringent account, you can ignore this email."
    return Email(
        to=to,
        subject="Verify your Ringent email",
        text=f"{body}\n\n{link}\n\n{footer}",
        html=_html("Verify your email", body, "Verify email", link, footer),
    )


def password_reset_email(to: str, link: str) -> Email:
    body = "Someone asked to reset the password for your Ringent account. The link works for one hour."
    footer = (
        "If you didn't ask for this, ignore this email; your password stays the same."
    )
    return Email(
        to=to,
        subject="Reset your Ringent password",
        text=f"{body}\n\n{link}\n\n{footer}",
        html=_html("Reset your password", body, "Choose a new password", link, footer),
    )


def invite_email(to: str, inviter: str, link: str) -> Email:
    body = f"{inviter} invited you to join their team on Ringent. The invite works for 7 days."
    footer = "If you weren't expecting this invite, you can ignore this email."
    return Email(
        to=to,
        subject=f"{inviter} invited you to Ringent",
        text=f"{body}\n\n{link}\n\n{footer}",
        html=_html("You're invited", body, "Accept invite", link, footer),
    )


_ORGANIZATION_STATUS_COPY = {
    "approved": (
        "Your Ringent account is approved",
        "Your account is approved",
        "Your Ringent account has been approved. You can now build agents and make calls.",
    ),
    "restored": (
        "Your Ringent account is active again",
        "Your account is active again",
        "Your Ringent account has been restored. You and your team can sign in and make calls again.",
    ),
    "rejected": (
        "Your Ringent account request",
        "Your account wasn't approved",
        "We couldn't approve your Ringent account.",
    ),
    "suspended": (
        "Your Ringent account is suspended",
        "Your account is suspended",
        "Your Ringent account has been suspended. Calls and sign-ins for your team are paused.",
    ),
}


def organization_status_email(
    to: str, change: str, link: str, reason: str | None = None
) -> Email:
    """``change`` is approved, restored, rejected or suspended."""
    subject, heading, body = _ORGANIZATION_STATUS_COPY[change]
    if reason:
        body = f"{body} Reason: {reason}"
    footer = "Reply to this email if you have questions."
    return Email(
        to=to,
        subject=subject,
        text=f"{body}\n\n{link}\n\n{footer}",
        html=_html(heading, body, "Open Ringent", link, footer),
    )


_LOW_BALANCE_COPY = {
    "low": (
        "Your Ringent balance is running low",
        "Your balance is running low",
        "Your Ringent wallet has {balance} left, enough for about {minutes} more minutes of calls. Add money so your phone agent keeps answering.",
    ),
    "empty": (
        "Your Ringent balance is finished",
        "Your balance is finished",
        "Your Ringent wallet has {balance} left. New calls are not answered until you add money.",
    ),
}


def low_balance_email(
    to: str, kind: str, balance: str, minutes: int, link: str
) -> Email:
    """``kind`` is low (a few minutes left) or empty (calls are refused)."""
    subject, heading, body = _LOW_BALANCE_COPY[kind]
    body = body.format(balance=balance, minutes=minutes)
    footer = "You get this email once each time your balance drops this low."
    return Email(
        to=to,
        subject=subject,
        text=f"{body}\n\n{link}\n\n{footer}",
        html=_html(heading, body, "Add money", link, footer),
    )


def platform_balance_email(to: str, usd: float, available: bool) -> Email:
    """To the platform's superusers: the DeepSeek account every managed agent runs on."""
    state = (
        f"has ${usd:.2f} left"
        if available
        else "is empty, so calls have moved to the fallback model"
    )
    body = (
        f"The DeepSeek account {state}. Top it up at platform.deepseek.com. When it runs "
        "out during a call, that call goes silent."
    )
    link = "https://platform.deepseek.com/top_up"
    footer = "You get this email at most once a day."
    return Email(
        to=to,
        subject="Ringent: DeepSeek balance is low",
        text=f"{body}\n\n{link}\n\n{footer}",
        html=_html("DeepSeek balance is low", body, "Top up", link, footer),
    )
