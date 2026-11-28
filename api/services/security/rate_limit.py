"""Fixed-window request rate limits in Redis.

Limits are keyed by client IP, user, organization or any other string, and
shared by every API worker. When Redis is unreachable the limiter fails open
(logs and allows), so an outage of the limiter never takes the API down with
it; the per-organization call and wallet limits still bound what can be spent.

Client IP: the reverse proxy (nginx / Traefik) appends the address it saw to
X-Forwarded-For, so the right-most entry is the real client. That is only
trustworthy when the API is reachable through the proxy alone, which is why
docker-compose binds the API port to 127.0.0.1.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

import redis.asyncio as aioredis
from fastapi import HTTPException, Request
from loguru import logger

from api import constants

# Set RATE_LIMITS_ENABLED=false to switch every limit off (e.g. load tests).
ENABLED = (os.getenv("RATE_LIMITS_ENABLED") or "true").lower() == "true"

_redis: Optional[aioredis.Redis] = None
_redis_loop: Optional[asyncio.AbstractEventLoop] = None


async def _get_redis() -> aioredis.Redis:
    # One client per event loop: a client is bound to the loop it was made on.
    global _redis, _redis_loop
    loop = asyncio.get_running_loop()
    if _redis is None or _redis_loop is not loop:
        _redis = await aioredis.from_url(constants.REDIS_URL, decode_responses=True)
        _redis_loop = loop
    return _redis


@dataclass(frozen=True)
class Limit:
    name: str
    limit: int
    window_seconds: int


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    if hops:
        return hops[-1]
    return request.client.host if request.client else "unknown"


async def hit(limit: Limit, key: str, *, cost: int = 1) -> tuple[bool, int]:
    """Count a request. Returns (allowed, seconds until the window resets)."""
    if not ENABLED:
        return True, 0
    window = int(time.time() // limit.window_seconds)
    redis_key = f"ratelimit:{limit.name}:{key}:{window}"
    retry_after = limit.window_seconds - int(time.time() % limit.window_seconds)
    try:
        redis = await _get_redis()
        pipe = redis.pipeline()
        pipe.incrby(redis_key, cost)
        pipe.expire(redis_key, limit.window_seconds + 1)
        count, _ = await pipe.execute()
    except Exception as exc:
        logger.warning(f"Rate limiter unavailable, allowing request: {exc}")
        return True, 0
    return int(count) <= limit.limit, retry_after


async def peek(limit: Limit, key: str) -> int:
    """Current count in this window, without counting a request."""
    if not ENABLED:
        return 0
    window = int(time.time() // limit.window_seconds)
    try:
        redis = await _get_redis()
        value = await redis.get(f"ratelimit:{limit.name}:{key}:{window}")
    except Exception:
        return 0
    return int(value or 0)


async def reset(limit: Limit, key: str) -> None:
    window = int(time.time() // limit.window_seconds)
    try:
        redis = await _get_redis()
        await redis.delete(f"ratelimit:{limit.name}:{key}:{window}")
    except Exception:
        pass


def too_many(retry_after: int, message: str | None = None) -> HTTPException:
    minutes = max(1, round(retry_after / 60))
    return HTTPException(
        status_code=429,
        detail=message
        or f"Too many requests. Try again in {minutes} minute{'s' if minutes > 1 else ''}.",
        headers={"Retry-After": str(max(retry_after, 1))},
    )


async def enforce(limit: Limit, key: str, message: str | None = None) -> None:
    allowed, retry_after = await hit(limit, key)
    if not allowed:
        raise too_many(retry_after, message)


def per_ip(limit: Limit, message: str | None = None) -> Callable:
    """Route dependency: ``limit`` requests per client IP per window."""

    async def dependency(request: Request) -> None:
        await enforce(limit, client_ip(request), message)

    return dependency


# ---------------------------------------------------------------------------
# Limits. Generous enough for real use; tight enough to stop scripts.
# ---------------------------------------------------------------------------

LOGIN_PER_IP = Limit("login_ip", 30, 5 * 60)
LOGIN_FAILURES_PER_EMAIL = Limit("login_fail_email", 10, 15 * 60)
SIGNUP_PER_IP = Limit("signup_ip", 10, 60 * 60)
# Each Google/GitHub sign-in is two requests (start and callback).
OAUTH_PER_IP = Limit("oauth_ip", 60, 60 * 60)
PASSWORD_RESET_PER_IP = Limit("password_reset_ip", 10, 60 * 60)
TOKEN_LINKS_PER_IP = Limit("token_links_ip", 60, 10 * 60)
INVITES_PER_ORG = Limit("invites_org", 50, 24 * 60 * 60)
# Every authenticated API request, per user (API keys count as their creator).
API_PER_USER = Limit("api_user", 1200, 60)
# Agent generation calls an LLM.
AGENT_GENERATION_PER_ORG = Limit("agent_generation_org", 30, 60 * 60)
# Anonymous public endpoints (website widget, public agent links, downloads).
PUBLIC_PER_IP = Limit("public_ip", 300, 60)
# Starting a widget voice/chat session from one IP.
EMBED_SESSIONS_PER_IP = Limit("embed_sessions_ip", 20, 10 * 60)
