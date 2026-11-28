"""Continue with Google or GitHub.

``GET /auth/oauth/{provider}/start`` sends the browser to the provider;
``GET /auth/oauth/{provider}/callback`` is where the provider sends it back. The
callback ends by redirecting to the UI (``/auth/oauth-complete``) with the
session in the URL fragment, which the UI turns into its own sign-in cookie.
See ``api.services.auth.oauth`` for the provider calls.
"""

import hmac
import json
import secrets
from datetime import timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from loguru import logger

from api import constants
from api.db import db_client
from api.enums import PostHogEvent
from api.routes.auth import _auth_response, _session_or_mfa_challenge
from api.schemas.auth import AuthResponse
from api.services import account_type as account_types
from api.services.auth import account, oauth
from api.services.auth.account import AccountError
from api.services.auth.depends import require_local_auth
from api.services.posthog_client import capture_event
from api.services.security import audit, rate_limit
from api.utils.auth import create_purpose_token, decode_purpose_token

router = APIRouter(
    prefix="/auth/oauth",
    tags=["auth"],
    dependencies=[
        Depends(require_local_auth),
        Depends(rate_limit.per_ip(rate_limit.OAUTH_PER_IP)),
    ],
)

PURPOSE_OAUTH_STATE = "oauth_state"
STATE_TTL = timedelta(minutes=10)
# Ties the callback to the browser that started the sign-in (CSRF).
STATE_COOKIE = "rs_oauth_state"


def _to_ui(response_params: dict) -> RedirectResponse:
    """Hand the result to the UI in the fragment, which never reaches a server log."""
    base = constants.UI_APP_URL.rstrip("/")
    response = RedirectResponse(
        f"{base}/auth/oauth-complete#{urlencode(response_params)}", status_code=302
    )
    response.delete_cookie(STATE_COOKIE, path="/api/v1/auth/oauth")
    return response


@router.get("/{provider_id}/start", include_in_schema=False)
async def start(
    provider_id: str,
    request: Request,
    type: str | None = None,
    invite: str | None = None,
):
    try:
        provider = oauth.get_provider(provider_id)
    except oauth.OAuthError as e:
        return _to_ui({"error": str(e)})
    nonce = secrets.token_urlsafe(24)
    state = create_purpose_token(
        PURPOSE_OAUTH_STATE,
        STATE_TTL,
        provider=provider.id,
        nonce=nonce,
        type=type if type in account_types.ACCOUNT_TYPES else account_types.DEFAULT,
        invite=invite or "",
    )
    response = RedirectResponse(oauth.authorize_url(provider, state), status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        nonce,
        max_age=int(STATE_TTL.total_seconds()),
        path="/api/v1/auth/oauth",
        httponly=True,
        samesite="lax",
        secure=constants.BACKEND_API_ENDPOINT.startswith("https://"),
    )
    return response


@router.get("/{provider_id}/callback", include_in_schema=False)
async def callback(
    provider_id: str,
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    claims = decode_purpose_token(PURPOSE_OAUTH_STATE, state or "")
    cookie = request.cookies.get(STATE_COOKIE, "")
    if (
        claims is None
        or claims.get("provider") != provider_id
        or not hmac.compare_digest(str(claims.get("nonce", "")), cookie)
    ):
        return _to_ui({"error": "This sign-in link expired. Please try again."})
    if error or not code:
        return _to_ui({"error": "The sign-in was cancelled."})
    try:
        provider = oauth.get_provider(provider_id)
        profile = await oauth.fetch_profile(provider, code)
        session = await _sign_in(profile, claims, provider.id, request)
    except (oauth.OAuthError, AccountError) as e:
        message = e.detail if isinstance(e, AccountError) else str(e)
        return _to_ui({"error": message})
    except Exception:
        logger.exception("OAuth sign-in failed")
        return _to_ui({"error": "Sign-in failed. Please try again."})

    if session.mfa_required:
        return _to_ui({"mfa_token": session.mfa_token or ""})
    return _to_ui(
        {
            "token": session.token or "",
            "user": json.dumps(session.user.model_dump() if session.user else {}),
        }
    )


async def _sign_in(
    profile: oauth.Profile, claims: dict, provider_id: str, request: Request
) -> AuthResponse:
    invite = claims.get("invite") or None
    user = await db_client.get_user_by_email(profile.email)

    if user is None:
        if not constants.ENABLE_SIGNUP and not invite:
            raise oauth.OAuthError("Sign-up is disabled.")
        if invite:
            details = await account.get_invite_details(invite)
            if details.email.lower() != profile.email.lower():
                raise oauth.OAuthError(
                    f"This invite is for {details.email}. Continue with that email."
                )
        user = await db_client.create_user_with_email(
            email=profile.email,
            password_hash=None,
            name=profile.name,
            email_verified=True,
        )
        if invite:
            organization_id = await account.accept_invite(user, invite)
        else:
            organization_id = await account.create_personal_organization(
                user, account_type=claims.get("type") or account_types.DEFAULT
            )
            user.selected_organization_id = organization_id
        await audit.record(
            audit.SIGN_UP,
            user=user,
            organization_id=organization_id,
            details={"invited": bool(invite), "provider": provider_id},
            request=request,
        )
        capture_event(
            distinct_id=str(user.provider_id),
            event=PostHogEvent.SIGNED_UP,
            properties={
                "organization_id": organization_id,
                "auth_provider": provider_id,
                "invited": bool(invite),
            },
        )
        return _auth_response(user, profile.name)

    if user.email_verified_at is None:
        # Someone could have registered this address with a password before its
        # owner did. The provider has just proven the owner, so verify the email
        # and drop the password: it may not be the owner's. Every session and
        # reset link carries a fingerprint of the hash, so they all stop working.
        await db_client.mark_user_email_verified(user.id)
        if user.password_hash:
            await db_client.update_user_password(user.id, None)
        user = await db_client.get_user_by_email(profile.email) or user
    if invite:
        await account.accept_invite(user, invite)
        user = await db_client.get_user_by_email(profile.email) or user
    await audit.record(
        audit.SIGN_IN,
        user=user,
        details={"provider": provider_id},
        request=request,
    )
    capture_event(
        distinct_id=str(user.provider_id),
        event=PostHogEvent.SIGNED_IN,
        properties={
            "organization_id": user.selected_organization_id,
            "auth_provider": provider_id,
        },
    )
    return _session_or_mfa_challenge(user)
