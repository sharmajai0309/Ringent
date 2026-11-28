"""First-run profile: who the person is, their company, and what the business does."""

import re
from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

from api.services.account_type import AccountType

# The kinds of business the ready-made agent supports (smb_industries.INDUSTRIES).
BusinessType = Literal[
    "salon",
    "clinic",
    "real_estate",
    "restaurant",
    "gym",
    "coaching",
    "car_service",
    "shop",
    "other",
]
JobTitle = Literal["owner", "manager", "developer", "other"]
CallUse = Literal["inbound", "outbound", "both"]
MonthlyCalls = Literal["under_500", "500_to_5000", "over_5000"]
TeamSize = Literal["solo", "2_10", "11_50", "over_50"]
Source = Literal["search", "friend", "social", "event", "other"]

_PHONE_DIGITS = re.compile(r"\d{10,15}")


def normalize_phone(value: str) -> str:
    """An Indian mobile (10 digits starting 6-9) becomes +91..., or an international +number."""
    cleaned = re.sub(r"[\s\-().]", "", value)
    if cleaned.startswith("+"):
        digits = cleaned[1:]
        if _PHONE_DIGITS.fullmatch(digits):
            return f"+{digits}"
    else:
        digits = cleaned[3:] if cleaned.startswith("091") else cleaned
        digits = digits[2:] if digits.startswith("91") and len(digits) == 12 else digits
        digits = digits[1:] if digits.startswith("0") and len(digits) == 11 else digits
        if re.fullmatch(r"[6-9]\d{9}", digits):
            return f"+91{digits}"
    raise ValueError(
        "Enter a valid mobile number, for example 98765 43210 or +44 20 7946 0958"
    )


def normalize_website(value: str) -> str:
    url = value.strip()
    if "://" not in url:
        url = f"https://{url}"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or "." not in (parsed.hostname or ""):
        raise ValueError("Enter a website like www.example.com")
    return url


class ProfileUpdate(BaseModel):
    """Any subset of the fields; what is left out stays as it is. An empty string clears an optional field."""

    # About you
    name: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    job_title: Optional[JobTitle | Literal[""]] = None
    # Your company
    company_name: Optional[str] = Field(default=None, max_length=120)
    website: Optional[str] = Field(default=None, max_length=200)
    city: Optional[str] = Field(default=None, max_length=80)
    state: Optional[str] = Field(default=None, max_length=80)
    # Your business
    account_type: Optional[AccountType] = None
    business_type: Optional[BusinessType] = None
    call_use: Optional[CallUse | Literal[""]] = None
    monthly_calls: Optional[MonthlyCalls | Literal[""]] = None
    team_size: Optional[TeamSize | Literal[""]] = None
    source: Optional[Source | Literal[""]] = None

    @field_validator("name", "company_name")
    @classmethod
    def _required_text(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = " ".join(v.split())
        if not v:
            raise ValueError("This field cannot be empty")
        return v

    @field_validator("city", "state")
    @classmethod
    def _optional_text(cls, v: Optional[str]) -> Optional[str]:
        return None if v is None else " ".join(v.split())

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return "" if v is not None else None
        return normalize_phone(v)

    @field_validator("website")
    @classmethod
    def _website(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return "" if v is not None else None
        return normalize_website(v)


class ProfileResponse(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    job_title: Optional[str] = None
    company_name: Optional[str] = None
    website: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    account_type: AccountType
    account_type_locked: bool = False
    business_type: Optional[str] = None
    call_use: Optional[str] = None
    monthly_calls: Optional[str] = None
    team_size: Optional[str] = None
    source: Optional[str] = None
    # False until name, company name and business type are all set.
    completed: bool
    # Whether this member may edit the company part (settings.manage).
    can_edit_company: bool
    # The trial credit granted by this call, in paise (0 when none).
    trial_credit_minor: int = 0
