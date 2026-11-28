"""Cloudflare Turnstile CAPTCHA on sign-up and password reset.

Off unless TURNSTILE_SECRET_KEY is set (with TURNSTILE_SITE_KEY for the UI).
"""

from __future__ import annotations

import os

import httpx
from fastapi import HTTPException, Request
from loguru import logger

from api.services.security.rate_limit import client_ip

VERIFY_URL = os.getenv(
    "TURNSTILE_VERIFY_URL", "https://challenges.cloudflare.com/turnstile/v0/siteverify"
)


def site_key() -> str | None:
    return os.getenv("TURNSTILE_SITE_KEY") or None


def _secret() -> str | None:
    return os.getenv("TURNSTILE_SECRET_KEY") or None


def enabled() -> bool:
    return bool(_secret())


async def require_captcha(token: str | None, request: Request) -> None:
    """Raise 400 unless CAPTCHA is off or ``token`` passes Turnstile."""
    secret = _secret()
    if not secret:
        return
    if not token:
        raise HTTPException(status_code=400, detail="Complete the CAPTCHA to continue.")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                VERIFY_URL,
                data={
                    "secret": secret,
                    "response": token,
                    "remoteip": client_ip(request),
                },
            )
        ok = bool(response.json().get("success"))
    except Exception as exc:
        # Turnstile unreachable: fail closed, sign-up waits rather than bots get in.
        logger.warning(f"Turnstile verification failed: {exc}")
        ok = False
    if not ok:
        raise HTTPException(
            status_code=400, detail="CAPTCHA check failed. Please try again."
        )
