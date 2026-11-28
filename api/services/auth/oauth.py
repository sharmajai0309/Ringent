"""Sign in and sign up with Google or GitHub (OAuth authorization-code flow).

The browser goes to ``/auth/oauth/{provider}/start``, the provider sends it back
to ``/auth/oauth/{provider}/callback`` with a code, and this module turns that
code into a verified email address. Turning the email into a Ringent session
is done by the route, the same way a password sign-in does it.

Only an email the provider says is verified is accepted.
"""

from dataclasses import dataclass
from urllib.parse import urlencode

import aiohttp

from api import constants
from api.services.http_client import policy, shared_session


class OAuthError(Exception):
    """The sign-in cannot continue; the message is safe to show the user."""


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    authorize_url: str
    token_url: str
    scope: str
    client_id: str
    client_secret: str


@dataclass(frozen=True)
class Profile:
    email: str
    name: str | None


def _providers() -> dict[str, Provider]:
    found = {
        "google": Provider(
            id="google",
            label="Google",
            authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",
            scope="openid email profile",
            client_id=constants.GOOGLE_OAUTH_CLIENT_ID,
            client_secret=constants.GOOGLE_OAUTH_CLIENT_SECRET,
        ),
        "github": Provider(
            id="github",
            label="GitHub",
            authorize_url="https://github.com/login/oauth/authorize",
            token_url="https://github.com/login/oauth/access_token",
            scope="read:user user:email",
            client_id=constants.GITHUB_OAUTH_CLIENT_ID,
            client_secret=constants.GITHUB_OAUTH_CLIENT_SECRET,
        ),
    }
    return {k: p for k, p in found.items() if p.client_id and p.client_secret}


def enabled_providers() -> list[str]:
    """Provider ids that have credentials configured, for /health and the UI."""
    return sorted(_providers())


def get_provider(provider_id: str) -> Provider:
    provider = _providers().get(provider_id)
    if provider is None:
        raise OAuthError("This sign-in method is not available.")
    return provider


def callback_url(provider_id: str) -> str:
    """The address registered with the provider as the redirect URI."""
    base = constants.BACKEND_API_ENDPOINT.rstrip("/")
    return f"{base}/api/v1/auth/oauth/{provider_id}/callback"


def authorize_url(provider: Provider, state: str) -> str:
    query = {
        "client_id": provider.client_id,
        "redirect_uri": callback_url(provider.id),
        "response_type": "code",
        "scope": provider.scope,
        "state": state,
    }
    if provider.id == "google":
        query["prompt"] = "select_account"
    return f"{provider.authorize_url}?{urlencode(query)}"


_OAUTH_POLICY = policy("oauth", total=15)


async def fetch_profile(provider: Provider, code: str) -> Profile:
    """Exchange the code and read the user's verified email. Raises OAuthError."""
    try:
        async with shared_session("oauth", _OAUTH_POLICY) as http:
            async with http.post(
                provider.token_url,
                data={
                    "client_id": provider.client_id,
                    "client_secret": provider.client_secret,
                    "code": code,
                    "redirect_uri": callback_url(provider.id),
                    "grant_type": "authorization_code",
                },
                headers={"Accept": "application/json"},
            ) as response:
                body = await response.json(content_type=None)
            token = body.get("access_token") if isinstance(body, dict) else None
            if not token:
                raise OAuthError(
                    f"{provider.label} did not accept the sign-in. Please try again."
                )
            auth = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            if provider.id == "google":
                return await _google_profile(http, auth)
            return await _github_profile(http, auth)
    except (aiohttp.ClientError, TimeoutError) as e:
        raise OAuthError(f"Could not reach {provider.label}. Please try again.") from e


async def _google_profile(http: aiohttp.ClientSession, auth: dict) -> Profile:
    async with http.get(
        "https://openidconnect.googleapis.com/v1/userinfo", headers=auth
    ) as response:
        info = await response.json(content_type=None)
    if not info.get("email") or info.get("email_verified") is not True:
        raise OAuthError("Your Google account has no verified email address.")
    return Profile(email=info["email"].lower(), name=info.get("name"))


async def _github_profile(http: aiohttp.ClientSession, auth: dict) -> Profile:
    async with http.get("https://api.github.com/user", headers=auth) as response:
        user = await response.json(content_type=None)
    async with http.get("https://api.github.com/user/emails", headers=auth) as response:
        emails = await response.json(content_type=None)
    primary = (
        next(
            (
                e
                for e in emails
                if isinstance(e, dict) and e.get("primary") and e.get("verified")
            ),
            None,
        )
        if isinstance(emails, list)
        else None
    )
    if primary is None:
        raise OAuthError("Your GitHub account has no verified primary email address.")
    return Profile(
        email=str(primary["email"]).lower(),
        name=user.get("name") or user.get("login"),
    )
