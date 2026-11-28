from pydantic import BaseModel, EmailStr, field_validator

from api.services.account_type import AccountType


def _check_password(v: str) -> str:
    if len(v) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(v.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes")
    return v


class SignupRequest(BaseModel):
    email: EmailStr
    password: str
    name: str | None = None
    # Joins the inviting organization instead of creating a new one.
    invite_token: str | None = None
    # Cloudflare Turnstile response, when CAPTCHA is on.
    captcha_token: str | None = None
    # What the new organization is for (see api/services/account_type.py).
    # Ignored when joining by invite.
    account_type: AccountType = "developer"

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        return _check_password(v)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: int
    email: str | None
    name: str | None = None
    organization_id: int | None = None
    provider_id: str | None = None
    email_verified: bool = True
    # Whether calls are blocked until the email is verified.
    email_verification_required: bool = False
    # Team role in the selected organization and what it allows
    # (see api/services/auth/permissions.py). Filled on /auth/me.
    role: str | None = None
    permissions: list[str] = []
    # Type of the selected organization and whether a superuser locked it.
    account_type: AccountType | None = None
    account_type_locked: bool = False
    # False until the first-run profile steps are done (name, company, business type).
    profile_completed: bool = True
    # Platform approval of the selected organization (pending, approved,
    # rejected, suspended) and, when it isn't approved, why the app is
    # blocked. Filled on /auth/me.
    organization_status: str | None = None
    organization_status_message: str | None = None
    is_superuser: bool = False


class AuthResponse(BaseModel):
    """A session, or, when the account has two-factor on, a challenge:
    ``mfa_required`` with an ``mfa_token`` to send to /auth/mfa/verify."""

    token: str | None = None
    user: UserResponse | None = None
    mfa_required: bool = False
    mfa_token: str | None = None


class TokenRequest(BaseModel):
    token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    captcha_token: str | None = None


class ResetPasswordRequest(BaseModel):
    token: str
    password: str

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        return _check_password(v)


class MessageResponse(BaseModel):
    message: str


class InviteDetailsResponse(BaseModel):
    email: str
    invited_by: str | None = None
    # Whether the invited address already has an account (sign in vs. sign up).
    account_exists: bool


class MfaVerifyRequest(BaseModel):
    mfa_token: str
    # A 6-digit authenticator code, or a recovery code.
    code: str


class MfaStatusResponse(BaseModel):
    enabled: bool
    recovery_codes_left: int


class MfaSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MfaCodeRequest(BaseModel):
    code: str


class MfaDisableRequest(BaseModel):
    password: str
    code: str


class RecoveryCodesResponse(BaseModel):
    recovery_codes: list[str]
