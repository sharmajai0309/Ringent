"""Email verification, password reset, team invites and membership."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api import constants
from api.routes.auth import router as auth_router
from api.services import quota_service
from api.services.auth import account
from api.services.auth import depends as auth_depends
from api.services.auth.account import AccountError
from api.services.email import invite_email
from api.utils.auth import (
    PURPOSE_RESET_PASSWORD,
    PURPOSE_VERIFY_EMAIL,
    create_jwt_token,
    create_purpose_token,
    decode_jwt_token,
    decode_purpose_token,
    hash_password,
    password_fingerprint,
)


def _user(**overrides):
    values = dict(
        id=7,
        email="asha@example.com",
        provider_id="oss_1_abc",
        password_hash=hash_password("old-password"),
        email_verified_at=None,
        selected_organization_id=42,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _token_from(email) -> str:
    link = next(word for word in email.text.split() if word.startswith("http"))
    return parse_qs(urlparse(link).query)["token"][0]


@pytest.fixture
def sent(monkeypatch):
    """Capture outgoing emails and lift the per-address cooldown."""
    outbox = []

    async def fake_send(email):
        outbox.append(email)

    monkeypatch.setattr(account, "send_email", fake_send)
    monkeypatch.setattr(account, "_claim_email_slot", AsyncMock(return_value=True))
    return outbox


def _patch_db(monkeypatch, **methods):
    for name, value in methods.items():
        monkeypatch.setattr(account.db_client, name, value)


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------


def test_purpose_tokens_only_work_for_their_purpose():
    token = create_purpose_token(PURPOSE_VERIFY_EMAIL, timedelta(hours=1), sub="7")

    assert decode_purpose_token(PURPOSE_VERIFY_EMAIL, token)["sub"] == "7"
    assert decode_purpose_token(PURPOSE_RESET_PASSWORD, token) is None
    with pytest.raises(Exception):
        decode_jwt_token(token)  # never usable as a session


def test_expired_purpose_token_is_rejected():
    token = create_purpose_token(PURPOSE_VERIFY_EMAIL, timedelta(seconds=-1), sub="7")
    assert decode_purpose_token(PURPOSE_VERIFY_EMAIL, token) is None


@pytest.mark.asyncio
async def test_session_ends_when_password_changes(monkeypatch):
    user = _user()
    token = create_jwt_token(user.id, user.email, user.password_hash)
    monkeypatch.setattr(auth_depends, "AUTH_PROVIDER", "local")
    monkeypatch.setattr(
        auth_depends.db_client, "get_user_by_id", AsyncMock(return_value=user)
    )
    monkeypatch.setattr(
        auth_depends.db_client,
        "get_organization_status",
        AsyncMock(return_value="approved"),
    )

    assert await auth_depends.get_user(authorization=f"Bearer {token}") is user

    user.password_hash = hash_password("new-password")
    with pytest.raises(HTTPException) as exc:
        await auth_depends.get_user(authorization=f"Bearer {token}")
    assert exc.value.status_code == 401


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verification_link_verifies_the_user(monkeypatch, sent):
    user = _user()
    mark = AsyncMock()
    _patch_db(
        monkeypatch,
        get_user_by_id=AsyncMock(return_value=user),
        mark_user_email_verified=mark,
    )

    await account.send_verification_email(user)
    assert sent[0].to == "asha@example.com"
    assert "/auth/verify-email?token=" in sent[0].text

    await account.verify_email(_token_from(sent[0]))
    mark.assert_awaited_once_with(7)


@pytest.mark.asyncio
async def test_verification_link_is_tied_to_the_address(monkeypatch, sent):
    user = _user()
    _patch_db(
        monkeypatch,
        get_user_by_id=AsyncMock(return_value=user),
        mark_user_email_verified=AsyncMock(),
    )
    await account.send_verification_email(user)
    user.email = "someone-else@example.com"

    with pytest.raises(AccountError) as exc:
        await account.verify_email(_token_from(sent[0]))
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_verified_user_gets_no_verification_email(sent):
    await account.send_verification_email(
        _user(email_verified_at=datetime.now(timezone.utc))
    )
    assert sent == []


@pytest.mark.asyncio
async def test_verification_resend_is_rate_limited(monkeypatch, sent):
    monkeypatch.setattr(account, "_claim_email_slot", AsyncMock(return_value=False))
    with pytest.raises(AccountError) as exc:
        await account.send_verification_email(_user())
    assert exc.value.status_code == 429
    assert sent == []


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reset_for_unknown_email_sends_nothing(monkeypatch, sent):
    _patch_db(monkeypatch, get_user_by_email=AsyncMock(return_value=None))
    await account.request_password_reset("nobody@example.com")
    assert sent == []


@pytest.mark.asyncio
async def test_reset_link_changes_password_once(monkeypatch, sent):
    user = _user()
    update_password = AsyncMock()
    _patch_db(
        monkeypatch,
        get_user_by_email=AsyncMock(return_value=user),
        get_user_by_id=AsyncMock(return_value=user),
        update_user_password=update_password,
        mark_user_email_verified=AsyncMock(),
    )

    await account.request_password_reset("Asha@Example.com")
    token = _token_from(sent[0])
    assert "/auth/reset-password?token=" in sent[0].text

    result = await account.reset_password(token, "brand-new-password")
    new_hash = update_password.await_args.args[1]
    assert result.password_hash == new_hash
    assert result.email_verified_at is not None

    with pytest.raises(AccountError):
        await account.reset_password(token, "another-password")


# ---------------------------------------------------------------------------
# Invites
# ---------------------------------------------------------------------------


def _roles(monkeypatch, roles: dict[int, str]):
    """Team roles by user id (the default actor, _user(), is id 7)."""

    async def role_of(user_id, organization_id):
        return roles.get(user_id)

    monkeypatch.setattr(account.db_client, "get_organization_member_role", role_of)


def _invite(**overrides):
    values = dict(
        id=5,
        organization_id=42,
        email="ravi@example.com",
        role="viewer",
        accepted_at=None,
        revoked_at=None,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        invited_by_user=SimpleNamespace(email="asha@example.com"),
        created_at=datetime.now(timezone.utc),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.asyncio
async def test_invite_emails_a_link_and_stores_only_a_hash(monkeypatch, sent):
    _roles(monkeypatch, {7: "owner"})
    create = AsyncMock(return_value=_invite())
    _patch_db(
        monkeypatch,
        get_user_by_email=AsyncMock(return_value=None),
        create_organization_invite=create,
    )

    await account.create_invite(
        organization_id=42, inviter=_user(), email=" Ravi@Example.com "
    )

    token = _token_from(sent[0])
    assert sent[0].to == "ravi@example.com"
    kwargs = create.await_args.kwargs
    assert kwargs["email"] == "ravi@example.com"
    assert kwargs["token_hash"] == account._hash_invite_token(token)
    assert token not in kwargs["token_hash"]
    assert kwargs["role"] == "viewer"


@pytest.mark.asyncio
async def test_inviting_an_existing_member_is_refused(monkeypatch, sent):
    _roles(monkeypatch, {7: "admin"})
    _patch_db(
        monkeypatch,
        get_user_by_email=AsyncMock(return_value=_user(id=9)),
        is_user_member_of_organization=AsyncMock(return_value=True),
    )
    with pytest.raises(AccountError) as exc:
        await account.create_invite(
            organization_id=42, inviter=_user(), email="x@example.com"
        )
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_failed_invite_email_revokes_the_invite(monkeypatch):
    _roles(monkeypatch, {7: "owner"})
    revoke = AsyncMock(return_value=True)
    _patch_db(
        monkeypatch,
        get_user_by_email=AsyncMock(return_value=None),
        create_organization_invite=AsyncMock(return_value=_invite()),
        revoke_organization_invite=revoke,
    )
    monkeypatch.setattr(account, "_claim_email_slot", AsyncMock(return_value=True))

    async def failing_send(email):
        raise account.EmailError("down")

    monkeypatch.setattr(account, "send_email", failing_send)
    with pytest.raises(AccountError) as exc:
        await account.create_invite(
            organization_id=42, inviter=_user(), email="r@example.com"
        )
    assert exc.value.status_code == 502
    revoke.assert_awaited_once_with(5, 42)


@pytest.mark.asyncio
async def test_accepting_an_invite_joins_and_switches(monkeypatch):
    user = _user(id=9, email="ravi@example.com", selected_organization_id=1)
    add = AsyncMock()
    select = AsyncMock()
    _patch_db(
        monkeypatch,
        get_organization_invite_by_token_hash=AsyncMock(return_value=_invite()),
        mark_organization_invite_accepted=AsyncMock(return_value=True),
        add_user_to_organization=add,
        update_user_selected_organization=select,
        mark_user_email_verified=AsyncMock(),
    )

    assert await account.accept_invite(user, "token") == 42
    add.assert_awaited_once_with(9, 42, role="viewer")
    select.assert_awaited_once_with(9, 42)
    assert user.selected_organization_id == 42
    assert user.email_verified_at is not None


@pytest.mark.asyncio
async def test_invite_for_another_address_is_refused(monkeypatch):
    _patch_db(
        monkeypatch,
        get_organization_invite_by_token_hash=AsyncMock(return_value=_invite()),
    )
    with pytest.raises(AccountError) as exc:
        await account.accept_invite(_user(email="mallory@example.com"), "token")
    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    "invite",
    [
        None,
        _invite(accepted_at=datetime.now(timezone.utc)),
        _invite(revoked_at=datetime.now(timezone.utc)),
        _invite(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)),
    ],
)
@pytest.mark.asyncio
async def test_unusable_invites_are_refused(monkeypatch, invite):
    _patch_db(
        monkeypatch,
        get_organization_invite_by_token_hash=AsyncMock(return_value=invite),
    )
    with pytest.raises(AccountError) as exc:
        await account.get_invite_details("token")
    assert exc.value.status_code == 404


def test_invite_email_escapes_the_inviter():
    email = invite_email(
        "r@example.com", "<b>evil</b>", "https://app/auth/invite?token=x"
    )
    assert "<b>evil</b>" not in email.html
    assert "&lt;b&gt;evil&lt;/b&gt;" in email.html


# ---------------------------------------------------------------------------
# Membership
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_you_cannot_remove_yourself():
    with pytest.raises(AccountError) as exc:
        await account.remove_member(organization_id=42, actor=_user(), user_id=7)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_removed_member_without_other_teams_gets_their_own(monkeypatch):
    removed = _user(id=9, provider_id="oss_9", selected_organization_id=42)
    remove = AsyncMock()
    create_org = AsyncMock(return_value=77)
    _roles(monkeypatch, {7: "owner", 9: "viewer"})
    _patch_db(
        monkeypatch,
        remove_user_from_organization=remove,
        get_user_by_id=AsyncMock(return_value=removed),
        get_user_organization_ids=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(account, "create_personal_organization", create_org)

    await account.remove_member(organization_id=42, actor=_user(), user_id=9)

    remove.assert_awaited_once_with(9, 42)
    create_org.assert_awaited_once_with(removed)


@pytest.mark.asyncio
async def test_removed_member_moves_to_their_other_team(monkeypatch):
    select = AsyncMock()
    _roles(monkeypatch, {7: "admin", 9: "viewer"})
    _patch_db(
        monkeypatch,
        remove_user_from_organization=AsyncMock(),
        get_user_by_id=AsyncMock(return_value=_user(id=9, selected_organization_id=42)),
        get_user_organization_ids=AsyncMock(return_value=[3]),
        update_user_selected_organization=select,
    )

    await account.remove_member(organization_id=42, actor=_user(), user_id=9)
    select.assert_awaited_once_with(9, 3)


@pytest.mark.parametrize(
    "actor_role,target_role,allowed",
    [
        ("owner", "admin", True),
        ("owner", "viewer", True),
        ("admin", "viewer", True),
        ("admin", "admin", False),
        ("admin", "owner", False),
        ("owner", "owner", False),
        ("viewer", "viewer", False),
        (None, "viewer", False),
    ],
)
@pytest.mark.asyncio
async def test_who_can_remove_whom(monkeypatch, actor_role, target_role, allowed):
    _roles(monkeypatch, {7: actor_role, 9: target_role})
    leave = AsyncMock()
    monkeypatch.setattr(account, "_leave", leave)

    if allowed:
        await account.remove_member(organization_id=42, actor=_user(), user_id=9)
        leave.assert_awaited_once_with(9, 42)
    else:
        with pytest.raises(AccountError) as exc:
            await account.remove_member(organization_id=42, actor=_user(), user_id=9)
        assert exc.value.status_code == 403
        leave.assert_not_awaited()


@pytest.mark.parametrize(
    "inviter_role,invite_role,allowed",
    [
        ("owner", "admin", True),
        ("owner", "viewer", True),
        ("admin", "viewer", True),
        ("admin", "admin", False),
        ("viewer", "viewer", False),
    ],
)
@pytest.mark.asyncio
async def test_who_can_invite(monkeypatch, sent, inviter_role, invite_role, allowed):
    _roles(monkeypatch, {7: inviter_role})
    create = AsyncMock(return_value=_invite(role=invite_role))
    _patch_db(
        monkeypatch,
        get_user_by_email=AsyncMock(return_value=None),
        create_organization_invite=create,
    )
    if allowed:
        await account.create_invite(
            organization_id=42, inviter=_user(), email="r@example.com", role=invite_role
        )
        assert create.await_args.kwargs["role"] == invite_role
    else:
        with pytest.raises(AccountError) as exc:
            await account.create_invite(
                organization_id=42,
                inviter=_user(),
                email="r@example.com",
                role=invite_role,
            )
        assert exc.value.status_code == 403
        create.assert_not_awaited()
        assert sent == []


@pytest.mark.asyncio
async def test_invite_role_must_be_admin_or_member(monkeypatch):
    _roles(monkeypatch, {7: "owner"})
    with pytest.raises(AccountError) as exc:
        await account.create_invite(
            organization_id=42, inviter=_user(), email="r@example.com", role="owner"
        )
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_members_cannot_cancel_invites(monkeypatch):
    _roles(monkeypatch, {7: "viewer"})
    revoke = AsyncMock(return_value=True)
    _patch_db(monkeypatch, revoke_organization_invite=revoke)
    with pytest.raises(AccountError) as exc:
        await account.revoke_invite(42, _user(), 5)
    assert exc.value.status_code == 403
    revoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_invitee_joins_with_the_invited_role(monkeypatch):
    add = AsyncMock()
    _patch_db(
        monkeypatch,
        get_organization_invite_by_token_hash=AsyncMock(
            return_value=_invite(role="admin")
        ),
        mark_organization_invite_accepted=AsyncMock(return_value=True),
        add_user_to_organization=add,
        update_user_selected_organization=AsyncMock(),
        mark_user_email_verified=AsyncMock(),
    )
    await account.accept_invite(_user(id=9, email="ravi@example.com"), "token")
    add.assert_awaited_once_with(9, 42, role="admin")


@pytest.mark.asyncio
async def test_only_the_owner_changes_roles(monkeypatch):
    setter = AsyncMock(return_value=True)
    _patch_db(monkeypatch, set_organization_member_role=setter)

    for actor_role in ("admin", "viewer"):
        _roles(monkeypatch, {7: actor_role, 9: "viewer"})
        with pytest.raises(AccountError) as exc:
            await account.change_member_role(
                organization_id=42, actor=_user(), user_id=9, role="admin"
            )
        assert exc.value.status_code == 403

    _roles(monkeypatch, {7: "owner", 9: "viewer"})
    await account.change_member_role(
        organization_id=42, actor=_user(), user_id=9, role="admin"
    )
    setter.assert_awaited_once_with(9, 42, "admin")


@pytest.mark.parametrize(
    "target_role,new_role,allowed",
    [
        ("developer", "supervisor", True),
        ("viewer", "developer", True),
        ("supervisor", "viewer", True),
        ("viewer", "admin", False),
        ("admin", "viewer", False),
        ("developer", "owner", False),
    ],
)
@pytest.mark.asyncio
async def test_admins_manage_non_admin_roles_only(
    monkeypatch, target_role, new_role, allowed
):
    _roles(monkeypatch, {7: "admin", 9: target_role})
    setter = AsyncMock(return_value=True)
    transfer = AsyncMock()
    _patch_db(
        monkeypatch,
        set_organization_member_role=setter,
        transfer_organization_ownership=transfer,
    )
    if allowed:
        await account.change_member_role(
            organization_id=42, actor=_user(), user_id=9, role=new_role
        )
        setter.assert_awaited_once_with(9, 42, new_role)
    else:
        with pytest.raises(AccountError) as exc:
            await account.change_member_role(
                organization_id=42, actor=_user(), user_id=9, role=new_role
            )
        assert exc.value.status_code == 403
        setter.assert_not_awaited()
        transfer.assert_not_awaited()


@pytest.mark.parametrize("role", ["admin", "developer", "supervisor", "viewer"])
@pytest.mark.asyncio
async def test_owner_can_invite_every_role_but_owner(monkeypatch, sent, role):
    _roles(monkeypatch, {7: "owner"})
    create = AsyncMock(return_value=_invite(role=role))
    _patch_db(
        monkeypatch,
        get_user_by_email=AsyncMock(return_value=None),
        create_organization_invite=create,
    )
    await account.create_invite(
        organization_id=42, inviter=_user(), email="r@example.com", role=role
    )
    assert create.await_args.kwargs["role"] == role


def test_invites_default_to_least_privilege():
    assert account.DEFAULT_INVITE_ROLE == "viewer"


@pytest.mark.asyncio
async def test_making_someone_owner_hands_over_ownership(monkeypatch):
    _roles(monkeypatch, {7: "owner", 9: "admin"})
    transfer = AsyncMock()
    setter = AsyncMock()
    _patch_db(
        monkeypatch,
        transfer_organization_ownership=transfer,
        set_organization_member_role=setter,
    )
    await account.change_member_role(
        organization_id=42, actor=_user(), user_id=9, role="owner"
    )
    transfer.assert_awaited_once_with(42, 7, 9)
    setter.assert_not_awaited()


@pytest.mark.asyncio
async def test_owner_cannot_change_own_role_or_unknown_members(monkeypatch):
    _roles(monkeypatch, {7: "owner"})
    with pytest.raises(AccountError) as exc:
        await account.change_member_role(
            organization_id=42, actor=_user(), user_id=7, role="viewer"
        )
    assert exc.value.status_code == 400
    with pytest.raises(AccountError) as exc:
        await account.change_member_role(
            organization_id=42, actor=_user(), user_id=9, role="admin"
        )
    assert exc.value.status_code == 404
    with pytest.raises(AccountError) as exc:
        await account.change_member_role(
            organization_id=42, actor=_user(), user_id=9, role="superuser"
        )
    assert exc.value.status_code == 400


@pytest.mark.parametrize(
    "role,allowed", [("viewer", True), ("admin", True), ("owner", False)]
)
@pytest.mark.asyncio
async def test_leaving_a_team(monkeypatch, role, allowed):
    _roles(monkeypatch, {7: role})
    leave = AsyncMock()
    monkeypatch.setattr(account, "_leave", leave)
    if allowed:
        await account.leave_team(_user(), 42)
        leave.assert_awaited_once_with(7, 42)
    else:
        with pytest.raises(AccountError) as exc:
            await account.leave_team(_user(), 42)
        assert exc.value.status_code == 400
        leave.assert_not_awaited()


@pytest.mark.asyncio
async def test_personal_organization_is_owned_by_its_creator(monkeypatch):
    add = AsyncMock()
    _patch_db(
        monkeypatch,
        get_or_create_organization_by_provider_id=AsyncMock(
            return_value=(SimpleNamespace(id=42), True)
        ),
        add_user_to_organization=add,
        update_user_selected_organization=AsyncMock(),
    )
    monkeypatch.setattr(account, "ensure_organization_bootstrapped", AsyncMock())
    assert await account.create_personal_organization(_user()) == 42
    add.assert_awaited_once_with(7, 42, role="owner")


@pytest.mark.asyncio
async def test_switching_to_a_foreign_organization_is_refused(monkeypatch):
    _patch_db(monkeypatch, is_user_member_of_organization=AsyncMock(return_value=False))
    with pytest.raises(AccountError) as exc:
        await account.switch_organization(_user(), 99)
    assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# Call gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_calls_need_a_verified_member_when_required(monkeypatch):
    monkeypatch.setattr(constants, "AUTH_PROVIDER", "local")
    monkeypatch.setattr(constants, "REQUIRE_EMAIL_VERIFICATION", True)
    db = quota_service.db_client
    monkeypatch.setattr(
        db, "get_workflow", AsyncMock(return_value=SimpleNamespace(id=1, user_id=7))
    )
    monkeypatch.setattr(db, "get_user_by_id", AsyncMock(return_value=_user()))
    monkeypatch.setattr(
        db, "get_organization_status", AsyncMock(return_value="approved")
    )
    monkeypatch.setattr(
        db, "organization_has_verified_member", AsyncMock(return_value=False)
    )

    result = await quota_service.authorize_workflow_run_start(
        workflow_id=1, organization_id=42
    )

    assert not result.has_quota
    assert result.error_code == "email_not_verified"


def test_verification_is_off_by_default_outside_saas(monkeypatch):
    monkeypatch.setattr(constants, "AUTH_PROVIDER", "local")
    monkeypatch.setattr(constants, "REQUIRE_EMAIL_VERIFICATION", False)
    assert account.verification_required() is False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(auth_router)
    return TestClient(app)


def test_forgot_password_answers_the_same_for_any_email(monkeypatch):
    monkeypatch.setattr(account, "request_password_reset", AsyncMock())
    client = _client()

    known = client.post("/auth/forgot-password", json={"email": "asha@example.com"})
    unknown = client.post("/auth/forgot-password", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()


def test_signup_sends_a_verification_email(monkeypatch, sent):
    created = _user(selected_organization_id=None)
    monkeypatch.setattr(
        account.db_client, "get_user_by_email", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        account.db_client, "create_user_with_email", AsyncMock(return_value=created)
    )
    monkeypatch.setattr(
        account, "create_personal_organization", AsyncMock(return_value=42)
    )

    response = _client().post(
        "/auth/signup", json={"email": "asha@example.com", "password": "password123"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["organization_id"] == 42
    assert body["user"]["email_verified"] is False
    assert len(sent) == 1 and sent[0].to == "asha@example.com"
    assert decode_jwt_token(body["token"])["pwh"] == password_fingerprint(
        created.password_hash
    )


def test_signup_with_invite_for_another_email_is_refused(monkeypatch):
    monkeypatch.setattr(
        account,
        "get_invite_details",
        AsyncMock(
            return_value=account.InviteDetails(
                email="ravi@example.com",
                invited_by="asha@example.com",
                organization_id=42,
            )
        ),
    )

    response = _client().post(
        "/auth/signup",
        json={
            "email": "mallory@example.com",
            "password": "password123",
            "invite_token": "token",
        },
    )

    assert response.status_code == 403


def test_signup_with_invite_joins_the_team_verified(monkeypatch, sent):
    created = _user(id=9, email="ravi@example.com", selected_organization_id=None)
    monkeypatch.setattr(
        account,
        "get_invite_details",
        AsyncMock(
            return_value=account.InviteDetails(
                email="ravi@example.com",
                invited_by="asha@example.com",
                organization_id=42,
            )
        ),
    )
    create_user = AsyncMock(return_value=created)
    monkeypatch.setattr(
        account.db_client, "get_user_by_email", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(account.db_client, "create_user_with_email", create_user)

    async def fake_accept(user, token):
        user.selected_organization_id = 42
        return 42

    monkeypatch.setattr(account, "accept_invite", fake_accept)
    create_org = AsyncMock()
    monkeypatch.setattr(account, "create_personal_organization", create_org)

    response = _client().post(
        "/auth/signup",
        json={
            "email": "Ravi@example.com",
            "password": "password123",
            "invite_token": "t",
        },
    )

    assert response.status_code == 200
    assert response.json()["user"]["organization_id"] == 42
    assert create_user.await_args.kwargs["email_verified"] is True
    create_org.assert_not_awaited()
    assert sent == []
