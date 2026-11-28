"""Zoho CRM connector (API v8): OAuth, contact search, upsert and notes.

Written against Zoho's v8 documentation (authorization request, search records, upsert,
notes). Tested with a recorded-shape mock only; it has not run against a real Zoho org.

Zoho is multi data centre: the OAuth callback names the accounts server to use, and the
token response names the API domain. Both are checked against Zoho's own hosts before any
request, so a crafted callback cannot point the server somewhere else.
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from api.utils.url_security import guarded_transport

API_VERSION = "v8"
SCOPES = "ZohoCRM.modules.ALL,ZohoCRM.users.READ,ZohoSearch.securesearch.READ"
DEFAULT_ACCOUNTS_SERVER = os.getenv("ZOHO_ACCOUNTS_SERVER", "https://accounts.zoho.in")
TIMEOUT = httpx.Timeout(10.0)

_ZOHO_TLD = r"(?:com|eu|in|com\.au|jp|com\.cn|ca|sa|uk)"
_ACCOUNTS_HOST = re.compile(rf"^accounts\.(?:zoho\.{_ZOHO_TLD}|zohocloud\.ca)$")
_API_HOST = re.compile(rf"^(?:www\.)?zohoapis\.{_ZOHO_TLD}$")


class ZohoError(Exception):
    def __init__(
        self, message: str, *, retryable: bool = False, status: int | None = None
    ):
        super().__init__(message)
        self.retryable = retryable
        self.status = status


def client_config() -> tuple[str, str, str] | None:
    """(client id, secret, redirect URI) from the environment, or None if not set up."""
    client_id = os.getenv("ZOHO_CLIENT_ID")
    secret = os.getenv("ZOHO_CLIENT_SECRET")
    redirect = os.getenv("ZOHO_REDIRECT_URI")
    if not (client_id and secret and redirect):
        return None
    return client_id, secret, redirect


def _checked_origin(url: str, pattern: re.Pattern, what: str) -> str:
    parts = urlsplit(url if "://" in url else f"https://{url}")
    if parts.scheme != "https" or not pattern.match(parts.hostname or "") or parts.port:
        raise ZohoError(f"Unexpected Zoho {what}.")
    return f"https://{parts.hostname}"


def accounts_origin(url: str) -> str:
    return _checked_origin(url, _ACCOUNTS_HOST, "accounts server")


def api_origin(url: str) -> str:
    return _checked_origin(url, _API_HOST, "API domain")


def authorize_url(state: str, accounts_server: str | None = None) -> str:
    config = client_config()
    if config is None:
        raise ZohoError("Zoho is not set up on this server (ZOHO_CLIENT_ID).")
    client_id, _secret, redirect = config
    query = urlencode(
        {
            "scope": SCOPES,
            "client_id": client_id,
            "response_type": "code",
            "access_type": "offline",
            "prompt": "consent",
            "redirect_uri": redirect,
            "state": state,
        }
    )
    return f"{accounts_origin(accounts_server or DEFAULT_ACCOUNTS_SERVER)}/oauth/v2/auth?{query}"


def _transport():
    # Tests replace this with an httpx.MockTransport.
    return guarded_transport()


def _raise_for(response: httpx.Response, what: str) -> dict:
    if response.status_code == 204:
        return {}
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 300:
        code = body.get("code") if isinstance(body, dict) else None
        raise ZohoError(
            f"{what} failed ({response.status_code}{', ' + code if code else ''}).",
            retryable=response.status_code in (408, 429) or response.status_code >= 500,
            status=response.status_code,
        )
    return body if isinstance(body, dict) else {}


async def _token_request(accounts_server: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=_transport()) as client:
        response = await client.post(
            f"{accounts_origin(accounts_server)}/oauth/v2/token", data=params
        )
    body = _raise_for(response, "Zoho token request")
    if "error" in body:
        # Zoho answers 200 with an error field for a bad code or a revoked token.
        raise ZohoError(f"Zoho refused the token request ({body['error']}).")
    return body


def _tokens_from(body: dict, previous: dict | None = None) -> dict:
    expires_in = int(body.get("expires_in") or 3600)
    return {
        "access_token": body["access_token"],
        "refresh_token": body.get("refresh_token")
        or (previous or {}).get("refresh_token"),
        "expires_at": (
            datetime.now(UTC) + timedelta(seconds=expires_in - 60)
        ).isoformat(),
    }


async def exchange_code(code: str, accounts_server: str) -> tuple[dict, str]:
    """(tokens, api origin) for an authorization code."""
    config = client_config()
    if config is None:
        raise ZohoError("Zoho is not set up on this server (ZOHO_CLIENT_ID).")
    client_id, secret, redirect = config
    body = await _token_request(
        accounts_server,
        {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": secret,
            "redirect_uri": redirect,
            "code": code,
        },
    )
    if not body.get("refresh_token"):
        raise ZohoError("Zoho did not grant offline access. Connect again.")
    return _tokens_from(body), api_origin(body.get("api_domain") or "")


async def refresh(tokens: dict, accounts_server: str) -> dict:
    config = client_config()
    if config is None:
        raise ZohoError("Zoho is not set up on this server (ZOHO_CLIENT_ID).")
    client_id, secret, _redirect = config
    body = await _token_request(
        accounts_server,
        {
            "grant_type": "refresh_token",
            "client_id": client_id,
            "client_secret": secret,
            "refresh_token": tokens.get("refresh_token") or "",
        },
    )
    return _tokens_from(body, tokens)


async def revoke(tokens: dict, accounts_server: str) -> None:
    token = (tokens or {}).get("refresh_token")
    if not token:
        return
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=_transport()) as client:
        response = await client.post(
            f"{accounts_origin(accounts_server)}/oauth/v2/token/revoke",
            data={"token": token},
        )
    _raise_for(response, "Zoho token revoke")


def needs_refresh(tokens: dict) -> bool:
    try:
        return datetime.fromisoformat(tokens["expires_at"]) <= datetime.now(UTC)
    except (KeyError, TypeError, ValueError):
        return True


class ZohoClient:
    """One connection's API calls. ``tokens`` must be fresh (see sync.connector_for)."""

    def __init__(self, api_domain: str, access_token: str):
        self._base = f"{api_origin(api_domain)}/crm/{API_VERSION}"
        self._headers = {"Authorization": f"Zoho-oauthtoken {access_token}"}

    async def _request(self, method: str, path: str, what: str, **kwargs) -> dict:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, transport=_transport(), headers=self._headers
        ) as client:
            response = await client.request(method, f"{self._base}{path}", **kwargs)
        return _raise_for(response, what)

    async def current_user(self) -> dict:
        body = await self._request(
            "GET", "/users", "Zoho connection check", params={"type": "CurrentUser"}
        )
        users = body.get("users") or []
        return users[0] if users else {}

    async def search(
        self, module: str, *, phone: str | None = None, email: str | None = None
    ) -> list[dict]:
        params = {"phone": phone} if phone else {"email": email}
        body = await self._request(
            "GET", f"/{module}/search", f"Zoho {module} search", params=params
        )
        return body.get("data") or []

    async def get(self, module: str, record_id: str) -> dict | None:
        body = await self._request(
            "GET", f"/{module}/{record_id}", f"Zoho {module} read"
        )
        data = body.get("data") or []
        return data[0] if data else None

    async def upsert(
        self, module: str, record: dict, duplicate_check: list[str]
    ) -> tuple[str, str]:
        """(record id, "insert" or "update")."""
        body = await self._request(
            "POST",
            f"/{module}/upsert",
            f"Zoho {module} upsert",
            json={"data": [record], "duplicate_check_fields": duplicate_check},
        )
        row = (body.get("data") or [{}])[0]
        if row.get("status") != "success":
            raise ZohoError(
                f"Zoho {module} upsert was refused ({row.get('code', 'unknown')})."
            )
        return str(row["details"]["id"]), row.get("action", "insert")

    async def update(self, module: str, record_id: str, record: dict) -> None:
        body = await self._request(
            "PUT",
            f"/{module}/{record_id}",
            f"Zoho {module} update",
            json={"data": [record]},
        )
        row = (body.get("data") or [{}])[0]
        if row.get("status") != "success":
            raise ZohoError(
                f"Zoho {module} update was refused ({row.get('code', 'unknown')})."
            )

    async def add_note(
        self, module: str, record_id: str, title: str, content: str
    ) -> str:
        body = await self._request(
            "POST",
            f"/{module}/{record_id}/Notes",
            "Zoho note create",
            json={
                "data": [{"Note_Title": title[:120], "Note_Content": content[:3000]}]
            },
        )
        row = (body.get("data") or [{}])[0]
        if row.get("status") != "success":
            raise ZohoError(
                f"Zoho note create was refused ({row.get('code', 'unknown')})."
            )
        return str(row["details"]["id"])


# Ringent contact field -> Zoho field, used when the owner has not mapped fields.
DEFAULT_CONTACT_MAPPING = {
    "name": "Last_Name",
    "phone": "Phone",
    "email": "Email",
    "interest": "Description",
}
# Fields a mapping may name on the Ringent side.
MAPPABLE_CONTACT_FIELDS = ("name", "phone", "email", "interest", "lifecycle")


def contact_record(contact: Any, mapping: dict[str, str]) -> dict[str, Any]:
    record: dict[str, Any] = {}
    for local, external in mapping.items():
        if local.startswith("custom:"):
            value = (contact.custom_fields or {}).get(local[len("custom:") :])
        elif local == "phone":
            value = contact.phone_normalized or contact.phone
        else:
            value = getattr(contact, local, None)
        if value not in (None, ""):
            record[external] = value
    # Zoho needs Last_Name on Leads and Contacts.
    record.setdefault("Last_Name", contact.name or contact.phone or "Unknown")
    return record
