from fastapi import APIRouter, Depends, HTTPException, Request

from api.constants import ENABLE_SIGNUP
from api.db import db_client
from api.db.models import UserModel
from api.enums import PostHogEvent
from api.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    InviteDetailsResponse,
    LoginRequest,
    MessageResponse,
    MfaCodeRequest,
    MfaDisableRequest,
    MfaSetupResponse,
    MfaStatusResponse,
    MfaVerifyRequest,
    RecoveryCodesResponse,
    ResetPasswordRequest,
    SignupRequest,
    TokenRequest,
    UserResponse,
)
from api.services import organization_status
from api.services.auth import account, mfa
from api.services.auth.account import AccountError
from api.services.auth.depends import get_user_any_status, require_local_auth
from api.services.auth.permissions import get_role, permissions_for
from api.services.posthog_client import capture_event
from api.services.security import audit, captcha, rate_limit
from api.utils.auth import (
    MFA_CHALLENGE_TTL,
    PURPOSE_MFA,
    create_jwt_token,
    create_purpose_token,
    decode_purpose_token,
    hash_password,
    password_fingerprint,
    verify_password,
)

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
)


def _http_error(error: AccountError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=error.detail)


def _user_response(user: UserModel, name: str | None = None) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        name=name or getattr(user, "name", None),
        organization_id=user.selected_organization_id,
        provider_id=user.provider_id,
        email_verified=getattr(user, "email_verified_at", None) is not None
        or not getattr(user, "password_hash", None),
        email_verification_required=account.verification_required(),
    )


def _auth_response(user: UserModel, name: str | None = None) -> AuthResponse:
    return AuthResponse(
        token=create_jwt_token(
            user.id,
            user.email,
            user.password_hash,
            getattr(user, "session_version", 0) or 0,
        ),
        user=_user_response(user, name),
    )


def _mfa_enabled(user: UserModel) -> bool:
    return bool(
        getattr(user, "mfa_enabled_at", None) and getattr(user, "mfa_secret", None)
    )


def _session_or_mfa_challenge(user: UserModel) -> AuthResponse:
    """A session, unless the account has two-factor on: then a short-lived
    challenge token that only /auth/mfa/verify accepts."""
    if not _mfa_enabled(user):
        return _auth_response(user)
    return AuthResponse(
        mfa_required=True,
        mfa_token=create_purpose_token(
            PURPOSE_MFA,
            MFA_CHALLENGE_TTL,
            sub=str(user.id),
            pwh=password_fingerprint(user.password_hash),
            sv=int(getattr(user, "session_version", 0) or 0),
        ),
    )


async def _code_is_fresh(user_id: int, step: int) -> bool:
    """An authenticator code works once: replaying a seen step fails."""
    try:
        redis = await rate_limit._get_redis()
        return bool(await redis.set(f"mfa_step:{user_id}:{step}", "1", nx=True, ex=180))
    except Exception:
        return True


@router.post(
    "/signup",
    response_model=AuthResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.SIGNUP_PER_IP)),
    ],
)
async def signup(request: SignupRequest, http_request: Request):
    if not ENABLE_SIGNUP and not request.invite_token:
        raise HTTPException(status_code=403, detail="Signup is disabled")
    # An emailed invite already proves a human; open sign-ups need the CAPTCHA.
    if not request.invite_token:
        await captcha.require_captcha(request.captcha_token, http_request)

    invite = None
    if request.invite_token:
        try:
            invite = await account.get_invite_details(request.invite_token)
        except AccountError as e:
            raise _http_error(e)
        if invite.email.lower() != request.email.lower():
            raise HTTPException(
                status_code=403,
                detail=f"This invite is for {invite.email}. Sign up with that email.",
            )

    # Check if email is already taken
    existing_user = await db_client.get_user_by_email(request.email)
    if existing_user:
        raise HTTPException(status_code=409, detail="Email already registered")

    user = await db_client.create_user_with_email(
        email=request.email,
        password_hash=hash_password(request.password),
        name=request.name,
        # An invite link was emailed to this address, so it's proven.
        email_verified=invite is not None,
    )

    if invite is not None:
        try:
            organization_id = await account.accept_invite(user, request.invite_token)
        except AccountError as e:
            raise _http_error(e)
    else:
        organization_id = await account.create_personal_organization(
            user, account_type=request.account_type
        )
        user.selected_organization_id = organization_id
        try:
            await account.send_verification_email(user, rate_limited=False)
        except AccountError:
            pass  # The user can resend it from the app.

    await audit.record(
        audit.SIGN_UP,
        user=user,
        organization_id=organization_id,
        details={"invited": invite is not None},
        request=http_request,
    )
    capture_event(
        distinct_id=str(user.provider_id),
        event=PostHogEvent.SIGNED_UP,
        properties={
            "organization_id": organization_id,
            "auth_provider": "local",
            "invited": invite is not None,
        },
    )

    return _auth_response(user, request.name)


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.LOGIN_PER_IP)),
    ],
)
async def login(request: LoginRequest, http_request: Request):
    # Brute force: an email locks after repeated wrong passwords, whichever IPs
    # they come from; each IP is limited too.
    email_key = request.email.lower()
    failures = await rate_limit.peek(rate_limit.LOGIN_FAILURES_PER_EMAIL, email_key)
    if failures >= rate_limit.LOGIN_FAILURES_PER_EMAIL.limit:
        if failures == rate_limit.LOGIN_FAILURES_PER_EMAIL.limit:
            await rate_limit.hit(rate_limit.LOGIN_FAILURES_PER_EMAIL, email_key)
            locked = await db_client.get_user_by_email(request.email)
            if locked is not None:
                await audit.record(
                    audit.SIGN_IN_LOCKED, user=locked, request=http_request
                )
        raise rate_limit.too_many(
            rate_limit.LOGIN_FAILURES_PER_EMAIL.window_seconds,
            "Too many failed sign-in attempts for this account. Try again in 15 "
            "minutes, or reset your password.",
        )

    # Look up user by email
    user = await db_client.get_user_by_email(request.email)
    if (
        not user
        or not user.password_hash
        or not verify_password(request.password, user.password_hash)
    ):
        await rate_limit.hit(rate_limit.LOGIN_FAILURES_PER_EMAIL, email_key)
        if user is not None:
            await audit.record(audit.SIGN_IN_FAILED, user=user, request=http_request)
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if _mfa_enabled(user):
        # The password was right; failures reset only after the second factor.
        return _session_or_mfa_challenge(user)
    await rate_limit.reset(rate_limit.LOGIN_FAILURES_PER_EMAIL, email_key)
    await audit.record(audit.SIGN_IN, user=user, request=http_request)

    capture_event(
        distinct_id=str(user.provider_id),
        event=PostHogEvent.SIGNED_IN,
        properties={
            "organization_id": user.selected_organization_id,
            "auth_provider": "local",
        },
    )

    return _auth_response(user)


@router.get("/me", response_model=UserResponse)
async def get_current_user(user: UserModel = Depends(get_user_any_status)):
    response = _user_response(user)
    response.role = await get_role(user)
    response.permissions = sorted(p.value for p in permissions_for(response.role))
    response.is_superuser = bool(getattr(user, "is_superuser", False))
    if user.selected_organization_id:
        organization = await db_client.get_organization_by_id(
            user.selected_organization_id
        )
        if organization is not None:
            response.account_type = organization.account_type
            response.account_type_locked = organization.account_type_locked
            response.profile_completed = organization.profile_completed_at is not None
        status = await organization_status.get_status(user.selected_organization_id)
        response.organization_status = status
        if status != organization_status.APPROVED and not response.is_superuser:
            response.organization_status_message = organization_status.blocked_message(
                status
            )
    return response


@router.post(
    "/verify-email",
    response_model=MessageResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.TOKEN_LINKS_PER_IP)),
    ],
)
async def verify_email(request: TokenRequest, http_request: Request):
    try:
        verified = await account.verify_email(request.token)
    except AccountError as e:
        raise _http_error(e)
    await audit.record(audit.EMAIL_VERIFIED, user=verified, request=http_request)
    return MessageResponse(message="Email verified")


@router.post(
    "/resend-verification",
    response_model=MessageResponse,
    dependencies=[Depends(require_local_auth)],
)
async def resend_verification(user: UserModel = Depends(get_user_any_status)):
    try:
        await account.send_verification_email(user)
    except AccountError as e:
        raise _http_error(e)
    return MessageResponse(message="Verification email sent")


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.PASSWORD_RESET_PER_IP)),
    ],
)
async def forgot_password(request: ForgotPasswordRequest, http_request: Request):
    await captcha.require_captcha(request.captcha_token, http_request)
    await account.request_password_reset(request.email)
    return MessageResponse(
        message="If an account exists for this email, a reset link is on its way."
    )


@router.post(
    "/reset-password",
    response_model=AuthResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.TOKEN_LINKS_PER_IP)),
    ],
)
async def reset_password(request: ResetPasswordRequest, http_request: Request):
    try:
        user = await account.reset_password(request.token, request.password)
    except AccountError as e:
        raise _http_error(e)
    await audit.record(audit.PASSWORD_RESET, user=user, request=http_request)
    # A reset link proves the email, not the second factor.
    return _session_or_mfa_challenge(user)


@router.get(
    "/invites/{token}",
    response_model=InviteDetailsResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.TOKEN_LINKS_PER_IP)),
    ],
)
async def get_invite(token: str):
    try:
        invite = await account.get_invite_details(token)
    except AccountError as e:
        raise _http_error(e)
    return InviteDetailsResponse(
        email=invite.email,
        invited_by=invite.invited_by,
        account_exists=await db_client.get_user_by_email(invite.email) is not None,
    )


@router.post(
    "/invites/accept",
    response_model=UserResponse,
    dependencies=[Depends(require_local_auth)],
)
async def accept_invite(
    request: TokenRequest,
    http_request: Request,
    user: UserModel = Depends(get_user_any_status),
):
    try:
        await account.accept_invite(user, request.token)
    except AccountError as e:
        raise _http_error(e)
    await audit.record(audit.INVITE_ACCEPTED, user=user, request=http_request)
    return _user_response(user)


# ---------------------------------------------------------------------------
# Two-factor authentication and sessions
# ---------------------------------------------------------------------------


@router.post(
    "/mfa/verify",
    response_model=AuthResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.LOGIN_PER_IP)),
    ],
)
async def verify_mfa(request: MfaVerifyRequest, http_request: Request):
    claims = decode_purpose_token(PURPOSE_MFA, request.mfa_token)
    user = await db_client.get_user_by_id(int(claims["sub"])) if claims else None
    if (
        user is None
        or not _mfa_enabled(user)
        or claims.get("pwh") != password_fingerprint(user.password_hash)
        or int(claims.get("sv", 0)) != int(user.session_version or 0)
    ):
        raise HTTPException(status_code=401, detail="Sign in again.")

    email_key = (user.email or "").lower()
    if (
        await rate_limit.peek(rate_limit.LOGIN_FAILURES_PER_EMAIL, email_key)
        >= rate_limit.LOGIN_FAILURES_PER_EMAIL.limit
    ):
        raise rate_limit.too_many(
            rate_limit.LOGIN_FAILURES_PER_EMAIL.window_seconds,
            "Too many failed attempts for this account. Try again in 15 minutes.",
        )

    secret = mfa.decrypt_secret(user.mfa_secret)
    step = mfa.matching_step(secret, request.code) if secret else None
    if step is not None and await _code_is_fresh(user.id, step):
        pass
    else:
        remaining = mfa.use_recovery_code(request.code, user.mfa_recovery_codes)
        if remaining is None:
            await rate_limit.hit(rate_limit.LOGIN_FAILURES_PER_EMAIL, email_key)
            await audit.record(audit.MFA_FAILED, user=user, request=http_request)
            raise HTTPException(status_code=401, detail="That code isn't right.")
        await db_client.set_mfa_recovery_codes(user.id, remaining)
        await audit.record(
            audit.MFA_RECOVERY_CODE_USED,
            user=user,
            details={"recovery_codes_left": len(remaining)},
            request=http_request,
        )

    await rate_limit.reset(rate_limit.LOGIN_FAILURES_PER_EMAIL, email_key)
    await audit.record(
        audit.SIGN_IN, user=user, details={"two_factor": True}, request=http_request
    )
    return _auth_response(user)


@router.get(
    "/mfa",
    response_model=MfaStatusResponse,
    dependencies=[Depends(require_local_auth)],
)
async def mfa_status(user: UserModel = Depends(get_user_any_status)):
    return MfaStatusResponse(
        enabled=_mfa_enabled(user),
        recovery_codes_left=len(user.mfa_recovery_codes or [])
        if _mfa_enabled(user)
        else 0,
    )


@router.post(
    "/mfa/setup",
    response_model=MfaSetupResponse,
    dependencies=[Depends(require_local_auth)],
)
async def start_mfa_setup(user: UserModel = Depends(get_user_any_status)):
    if _mfa_enabled(user):
        raise HTTPException(status_code=409, detail="Two-factor is already on.")
    secret = mfa.new_secret()
    await db_client.set_mfa_secret(user.id, mfa.encrypt_secret(secret))
    return MfaSetupResponse(
        secret=secret, otpauth_uri=mfa.otpauth_uri(secret, user.email or str(user.id))
    )


@router.post(
    "/mfa/enable",
    response_model=RecoveryCodesResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.LOGIN_PER_IP)),
    ],
)
async def enable_mfa(
    request: MfaCodeRequest,
    http_request: Request,
    user: UserModel = Depends(get_user_any_status),
):
    if _mfa_enabled(user):
        raise HTTPException(status_code=409, detail="Two-factor is already on.")
    secret = mfa.decrypt_secret(user.mfa_secret) if user.mfa_secret else None
    if not secret:
        raise HTTPException(status_code=400, detail="Start two-factor setup first.")
    step = mfa.matching_step(secret, request.code)
    if step is None or not await _code_is_fresh(user.id, step):
        raise HTTPException(
            status_code=400,
            detail="That code isn't right. Check your authenticator app's time.",
        )
    codes, hashes = mfa.new_recovery_codes()
    await db_client.enable_mfa(user.id, hashes)
    await audit.record(audit.MFA_ENABLED, user=user, request=http_request)
    return RecoveryCodesResponse(recovery_codes=codes)


@router.post(
    "/mfa/disable",
    response_model=MessageResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.LOGIN_PER_IP)),
    ],
)
async def disable_mfa(
    request: MfaDisableRequest,
    http_request: Request,
    user: UserModel = Depends(get_user_any_status),
):
    # A stolen session alone can't turn two-factor off.
    if not _mfa_enabled(user):
        raise HTTPException(status_code=409, detail="Two-factor is already off.")
    if not user.password_hash or not verify_password(
        request.password, user.password_hash
    ):
        raise HTTPException(status_code=403, detail="Wrong password.")
    secret = mfa.decrypt_secret(user.mfa_secret)
    if (
        secret is None or mfa.matching_step(secret, request.code) is None
    ) and mfa.use_recovery_code(request.code, user.mfa_recovery_codes) is None:
        raise HTTPException(status_code=403, detail="That code isn't right.")
    await db_client.disable_mfa(user.id)
    await audit.record(audit.MFA_DISABLED, user=user, request=http_request)
    return MessageResponse(message="Two-factor turned off")


@router.post(
    "/mfa/recovery-codes",
    response_model=RecoveryCodesResponse,
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.LOGIN_PER_IP)),
    ],
)
async def regenerate_recovery_codes(
    request: MfaCodeRequest, user: UserModel = Depends(get_user_any_status)
):
    if not _mfa_enabled(user):
        raise HTTPException(status_code=409, detail="Two-factor is off.")
    secret = mfa.decrypt_secret(user.mfa_secret)
    if secret is None or mfa.matching_step(secret, request.code) is None:
        raise HTTPException(status_code=403, detail="That code isn't right.")
    codes, hashes = mfa.new_recovery_codes()
    await db_client.set_mfa_recovery_codes(user.id, hashes)
    return RecoveryCodesResponse(recovery_codes=codes)


@router.post(
    "/sessions/revoke",
    response_model=MessageResponse,
    dependencies=[Depends(require_local_auth)],
)
async def sign_out_everywhere(
    http_request: Request, user: UserModel = Depends(get_user_any_status)
):
    """End every session of this user, this one included."""
    await db_client.bump_session_version(user.id)
    await audit.record(audit.SIGNED_OUT_EVERYWHERE, user=user, request=http_request)
    return MessageResponse(message="Signed out on every device")
