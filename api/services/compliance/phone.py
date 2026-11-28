import os
import re

# Country code assumed for national-format numbers (e.g. a bare 10-digit
# Indian mobile number). Ringent is India-first.
DEFAULT_COUNTRY_CODE = os.getenv("DEFAULT_PHONE_COUNTRY_CODE", "91")

_SIP_PREFIX = re.compile(r"^(sips?|tel):", re.IGNORECASE)


def normalize_phone_number(raw: object) -> str | None:
    """Canonical "+<digits>" form used to compare numbers, or None.

    Accepts E.164 ("+91 98765 43210"), international prefix ("0091..."),
    national formats ("09876543210", "9876543210") and SIP/tel URIs.
    """
    if raw is None:
        return None
    text = _SIP_PREFIX.sub("", str(raw).strip()).split("@", 1)[0].strip()
    if not text:
        return None
    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if not digits:
        return None

    if has_plus:
        pass
    elif digits.startswith("00"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = DEFAULT_COUNTRY_CODE + digits[1:]
    elif len(digits) == 10:
        digits = DEFAULT_COUNTRY_CODE + digits

    if not 8 <= len(digits) <= 15:
        return None
    return f"+{digits}"


# Run providers whose initial context comes from the visitor (website widget,
# text chat). Numbers there are unverified, so nothing is ever sent to them.
_UNTRUSTED_PROVIDERS = {"smallwebrtc", "webrtc", "textchat"}


def customer_phone_number(initial_context: dict | None) -> str | None:
    """The customer's number on a phone call: who was dialled on outbound
    calls, who called in on inbound ones. None for web and chat sessions."""
    context = initial_context or {}
    provider = str(context.get("provider") or "").lower()
    if not provider or provider in _UNTRUSTED_PROVIDERS:
        return None
    if context.get("direction") == "inbound":
        raw = context.get("caller_number")
    else:
        raw = context.get("called_number") or context.get("phone_number")
    return normalize_phone_number(raw)
