"""Continue with Google / GitHub."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest

from api import constants
from api.routes import oauth as oauth_routes
from api.services.auth import oauth
from api.services.auth.account import AccountError
from api.utils.auth import create_purpose_token


@pytest.fixture(autouse=True)
def _google_configured(monkeypatch):
    monkeypatch.setattr(constants, "GOOGLE_OAUTH_CLIENT_ID", "gid")
    monkeypatch.setattr(constants, "GOOGLE_OAUTH_CLIENT_SECRET", "gsecret")
    monkeypatch.setattr(constants, "GITHUB_OAUTH_CLIENT_ID", "")
    monkeypatch.setattr(constants, "GITHUB_OAUTH_CLIENT_SECRET", "")
    monkeypatch.setattr(constants, "UI_APP_URL", "http://ui.test")
    monkeypatch.setattr(constants, "BACKEND_API_ENDPOINT", "http://api.test")


def _fragment(response) -> dict:
    return {
        k: v[0]
        for k, v in parse_qs(urlparse(response.headers["location"]).fragment).items()
    }


def test_a_provider_needs_both_id_and_secret(monkeypatch):
    assert oauth.enabled_providers() == ["google"]
    monkeypatch.setattr(constants, "GOOGLE_OAUTH_CLIENT_SECRET", "")
    monkeypatch.setattr(constants, "GITHUB_OAUTH_CLIENT_ID", "hid")
    assert oauth.enabled_providers() == []
    monkeypatch.setattr(constants, "GITHUB_OAUTH_CLIENT_SECRET", "hsecret")
    assert oauth.enabled_providers() == ["github"]


def test_authorize_url_carries_the_redirect_uri_and_state():
    url = oauth.authorize_url(oauth.get_provider("google"), "STATE")
    query = parse_qs(urlparse(url).query)
    assert query["client_id"] == ["gid"]
    assert query["redirect_uri"] == [
        "http://api.test/api/v1/auth/oauth/google/callback"
    ]
    assert query["state"] == ["STATE"]


@pytest.mark.asyncio
async def test_start_redirects_to_the_provider_and_sets_the_state_cookie():
    response = await oauth_routes.start(
        "google", SimpleNamespace(), type="business", invite=None
    )
    assert response.status_code == 302
    assert response.headers["location"].startswith("https://accounts.google.com/")
    assert oauth_routes.STATE_COOKIE in response.headers["set-cookie"]


@pytest.mark.asyncio
async def test_start_for_an_unconfigured_provider_returns_to_the_ui_with_an_error():
    response = await oauth_routes.start(
        "github", SimpleNamespace(), type=None, invite=None
    )
    assert response.headers["location"].startswith(
        "http://ui.test/auth/oauth-complete#"
    )
    assert "error" in _fragment(response)


def _state(**claims):
    base = dict(provider="google", nonce="n1", type="business", invite="")
    return create_purpose_token(
        oauth_routes.PURPOSE_OAUTH_STATE, oauth_routes.STATE_TTL, **{**base, **claims}
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "state, cookie",
    [("garbage", "n1"), (None, "n1"), ("valid", "other-browser"), ("valid", "")],
)
async def test_callback_rejects_a_bad_or_foreign_state(state, cookie, monkeypatch):
    fetch = AsyncMock()
    monkeypatch.setattr(oauth_routes.oauth, "fetch_profile", fetch)
    request = SimpleNamespace(cookies={oauth_routes.STATE_COOKIE: cookie})
    response = await oauth_routes.callback(
        "google", request, code="c", state=_state() if state == "valid" else state
    )
    assert "error" in _fragment(response)
    fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_state_made_for_another_provider_is_rejected():
    request = SimpleNamespace(cookies={oauth_routes.STATE_COOKIE: "n1"})
    response = await oauth_routes.callback(
        "github", request, code="c", state=_state(provider="google")
    )
    assert "error" in _fragment(response)


@pytest.mark.asyncio
async def test_callback_success_hands_the_session_to_the_ui(monkeypatch):
    monkeypatch.setattr(
        oauth_routes.oauth,
        "fetch_profile",
        AsyncMock(return_value=oauth.Profile("a@example.com", "A")),
    )
    session = SimpleNamespace(
        mfa_required=False,
        mfa_token=None,
        token="JWT",
        user=SimpleNamespace(model_dump=lambda: {"id": 1}),
    )
    monkeypatch.setattr(oauth_routes, "_sign_in", AsyncMock(return_value=session))
    request = SimpleNamespace(cookies={oauth_routes.STATE_COOKIE: "n1"})

    response = await oauth_routes.callback("google", request, code="c", state=_state())

    fragment = _fragment(response)
    assert fragment["token"] == "JWT" and fragment["user"] == '{"id": 1}'


@pytest.mark.asyncio
async def test_callback_with_two_factor_hands_over_the_challenge(monkeypatch):
    monkeypatch.setattr(
        oauth_routes.oauth,
        "fetch_profile",
        AsyncMock(return_value=oauth.Profile("a@example.com", "A")),
    )
    session = SimpleNamespace(mfa_required=True, mfa_token="MFA", token=None, user=None)
    monkeypatch.setattr(oauth_routes, "_sign_in", AsyncMock(return_value=session))
    request = SimpleNamespace(cookies={oauth_routes.STATE_COOKIE: "n1"})

    response = await oauth_routes.callback("google", request, code="c", state=_state())

    assert _fragment(response) == {"mfa_token": "MFA"}


@pytest.mark.asyncio
async def test_provider_refusal_becomes_a_readable_error(monkeypatch):
    monkeypatch.setattr(
        oauth_routes.oauth,
        "fetch_profile",
        AsyncMock(
            side_effect=oauth.OAuthError(
                "Your Google account has no verified email address."
            )
        ),
    )
    request = SimpleNamespace(cookies={oauth_routes.STATE_COOKIE: "n1"})
    response = await oauth_routes.callback("google", request, code="c", state=_state())
    assert _fragment(response) == {
        "error": "Your Google account has no verified email address."
    }


# --- turning a verified email into an account --------------------------------


def _db(monkeypatch, *, existing=None):
    """Patch the database and account calls used by _sign_in; return the mocks."""
    mocks = SimpleNamespace(
        create_user=AsyncMock(
            return_value=SimpleNamespace(
                id=9,
                email="new@example.com",
                provider_id="oss_9",
                password_hash=None,
                email_verified_at=object(),
                session_version=0,
                selected_organization_id=None,
            )
        ),
        create_org=AsyncMock(return_value=77),
        accept_invite=AsyncMock(return_value=55),
        verify=AsyncMock(),
        set_password=AsyncMock(),
    )
    monkeypatch.setattr(
        oauth_routes.db_client, "get_user_by_email", AsyncMock(return_value=existing)
    )
    monkeypatch.setattr(
        oauth_routes.db_client, "create_user_with_email", mocks.create_user
    )
    monkeypatch.setattr(
        oauth_routes.db_client, "mark_user_email_verified", mocks.verify
    )
    monkeypatch.setattr(
        oauth_routes.db_client, "update_user_password", mocks.set_password
    )
    monkeypatch.setattr(
        oauth_routes.account, "create_personal_organization", mocks.create_org
    )
    monkeypatch.setattr(oauth_routes.account, "accept_invite", mocks.accept_invite)
    monkeypatch.setattr(oauth_routes.audit, "record", AsyncMock())
    monkeypatch.setattr(oauth_routes, "capture_event", lambda **_: None)
    return mocks


PROFILE = oauth.Profile("new@example.com", "New")


@pytest.mark.asyncio
async def test_new_person_gets_a_verified_account_without_a_password(monkeypatch):
    mocks = _db(monkeypatch)

    session = await oauth_routes._sign_in(
        PROFILE, {"type": "business", "invite": ""}, "google", SimpleNamespace()
    )

    assert mocks.create_user.await_args.kwargs["password_hash"] is None
    assert mocks.create_user.await_args.kwargs["email_verified"] is True
    assert mocks.create_org.await_args.kwargs == {"account_type": "business"}
    assert session.token


@pytest.mark.asyncio
async def test_signup_off_blocks_new_people_but_not_existing_ones(monkeypatch):
    monkeypatch.setattr(constants, "ENABLE_SIGNUP", False)
    mocks = _db(monkeypatch)
    with pytest.raises(oauth.OAuthError):
        await oauth_routes._sign_in(
            PROFILE, {"type": "business", "invite": ""}, "google", SimpleNamespace()
        )
    mocks.create_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_existing_verified_account_just_signs_in(monkeypatch):
    existing = SimpleNamespace(
        id=3,
        email="new@example.com",
        provider_id="oss_3",
        password_hash="hash",
        email_verified_at=object(),
        session_version=0,
        selected_organization_id=5,
    )
    mocks = _db(monkeypatch, existing=existing)

    session = await oauth_routes._sign_in(
        PROFILE, {"type": "business", "invite": ""}, "google", SimpleNamespace()
    )

    mocks.create_user.assert_not_awaited()
    mocks.set_password.assert_not_awaited()
    assert session.token


@pytest.mark.asyncio
async def test_unverified_password_account_loses_its_password_when_the_owner_signs_in(
    monkeypatch,
):
    existing = SimpleNamespace(
        id=3,
        email="new@example.com",
        provider_id="oss_3",
        password_hash="attackers-hash",
        email_verified_at=None,
        session_version=0,
        selected_organization_id=5,
    )
    mocks = _db(monkeypatch, existing=existing)

    await oauth_routes._sign_in(
        PROFILE, {"type": "business", "invite": ""}, "google", SimpleNamespace()
    )

    mocks.verify.assert_awaited_once_with(3)
    mocks.set_password.assert_awaited_once_with(3, None)


@pytest.mark.asyncio
async def test_invite_for_another_email_is_refused(monkeypatch):
    mocks = _db(monkeypatch)
    monkeypatch.setattr(
        oauth_routes.account,
        "get_invite_details",
        AsyncMock(return_value=SimpleNamespace(email="other@example.com")),
    )
    with pytest.raises(oauth.OAuthError, match="other@example.com"):
        await oauth_routes._sign_in(
            PROFILE, {"type": "business", "invite": "tok"}, "google", SimpleNamespace()
        )
    mocks.create_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_invite_error_from_the_account_service_is_shown(monkeypatch):
    _db(monkeypatch)
    monkeypatch.setattr(
        oauth_routes.account,
        "get_invite_details",
        AsyncMock(side_effect=AccountError(404, "This invite expired.")),
    )
    request = SimpleNamespace(cookies={oauth_routes.STATE_COOKIE: "n1"})
    monkeypatch.setattr(
        oauth_routes.oauth, "fetch_profile", AsyncMock(return_value=PROFILE)
    )
    response = await oauth_routes.callback(
        "google", request, code="c", state=_state(invite="tok")
    )
    assert _fragment(response) == {"error": "This invite expired."}


# --- GitHub profile ----------------------------------------------------------


class _FakeHttp:
    def __init__(self, payloads):
        self.payloads = payloads

    def get(self, url, headers=None):
        payload = self.payloads[url]

        class _Ctx:
            async def __aenter__(self_inner):
                return SimpleNamespace(json=AsyncMock(return_value=payload))

            async def __aexit__(self_inner, *exc):
                return False

        return _Ctx()


@pytest.mark.asyncio
async def test_github_uses_the_primary_verified_email():
    http = _FakeHttp(
        {
            "https://api.github.com/user": {"login": "octo", "name": None},
            "https://api.github.com/user/emails": [
                {"email": "old@example.com", "primary": False, "verified": True},
                {"email": "Main@Example.com", "primary": True, "verified": True},
            ],
        }
    )
    profile = await oauth._github_profile(http, {})
    assert profile == oauth.Profile("main@example.com", "octo")


@pytest.mark.asyncio
async def test_github_without_a_verified_primary_email_is_refused():
    http = _FakeHttp(
        {
            "https://api.github.com/user": {"login": "octo"},
            "https://api.github.com/user/emails": [
                {"email": "a@example.com", "primary": True, "verified": False}
            ],
        }
    )
    with pytest.raises(oauth.OAuthError):
        await oauth._github_profile(http, {})
