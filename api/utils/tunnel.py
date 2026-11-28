"""Utility for getting the cloudflared tunnel URL at runtime."""

import asyncio
import re
import time
from typing import Optional

import aiohttp
from loguru import logger

from api.services.http_client import SHORT, shared_session

# How long a lookup result is served before it is refreshed. A miss is retried
# sooner so a tunnel that comes up after the API is picked up quickly.
_HIT_TTL_SECONDS = 60.0
_MISS_TTL_SECONDS = 15.0


class TunnelURLProvider:
    """Provider for getting tunnel URLs from cloudflared service.

    The cloudflared lookup is cached per process. Only the very first lookup is
    awaited; after that the cached result is returned immediately and an expired
    entry is refreshed in the background. Without this every /health call paid
    for a DNS lookup of the ``cloudflared`` host, which stalls ~3s when the
    tunnel container isn't running.
    """

    _urls: Optional[tuple[str, str]] = None
    _fetched: bool = False
    _expires_at: float = 0.0
    _lock: Optional[asyncio.Lock] = None
    _refresh_task: Optional[asyncio.Task] = None

    @classmethod
    async def get_tunnel_urls(cls) -> tuple[str, str]:
        """
        Get the tunnel URLs for external access.

        Returns:
            tuple[str, str]: (https_url, wss_url) - Both URLs include full protocol

        Raises:
            ValueError: If no tunnel URL can be determined
        """
        if not cls._fetched:
            await cls.refresh()
        elif time.monotonic() >= cls._expires_at:
            cls._refresh_in_background()

        if cls._urls:
            return cls._urls

        raise ValueError(
            "No tunnel URL available. Please set BACKEND_API_ENDPOINT environment "
            "variable or ensure cloudflared service is running."
        )

    @classmethod
    async def refresh(cls) -> None:
        """Query cloudflared now and update the cache (one lookup at a time)."""
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        async with cls._lock:
            # Another caller may have refreshed while we waited for the lock.
            if cls._fetched and time.monotonic() < cls._expires_at:
                return
            try:
                urls = await cls._get_cloudflared_urls()
            except Exception as e:
                logger.warning(f"Failed to get tunnel URL from cloudflared: {e}")
                urls = None
            cls._urls = urls
            cls._fetched = True
            ttl = _HIT_TTL_SECONDS if urls else _MISS_TTL_SECONDS
            cls._expires_at = time.monotonic() + ttl

    @classmethod
    def warm_up(cls) -> None:
        """Start the first lookup in the background (called at app startup)."""
        cls._refresh_in_background()

    @classmethod
    def _refresh_in_background(cls) -> None:
        if cls._refresh_task is not None and not cls._refresh_task.done():
            return
        cls._refresh_task = asyncio.create_task(cls.refresh())

    @classmethod
    def reset_cache(cls) -> None:
        """Forget the cached lookup (tests, or after reconfiguring the tunnel)."""
        cls._urls = None
        cls._fetched = False
        cls._expires_at = 0.0
        cls._lock = None
        cls._refresh_task = None

    @classmethod
    async def _get_cloudflared_urls(cls) -> Optional[tuple[str, str]]:
        """
        Query cloudflared metrics endpoint to get the tunnel URLs.

        Returns:
            Optional[tuple[str, str]]: (https_url, wss_url) with full protocols, or None if not found
        """
        try:
            # Try to connect to cloudflared metrics endpoint
            # The service name in docker-compose is 'cloudflared'
            metrics_url = "http://cloudflared:2000/metrics"

            async with shared_session("cloudflared", SHORT) as session:
                async with session.get(
                    metrics_url, timeout=aiohttp.ClientTimeout(total=5)
                ) as response:
                    if response.status != 200:
                        logger.warning(
                            f"Cloudflared metrics returned status {response.status}"
                        )
                        return None

                    text = await response.text()

                    # Look for the tunnel URL in metrics
                    # Cloudflared exposes this in the userHostname metric
                    match = re.search(r'userHostname="([^"]+)"', text)
                    if match:
                        hostname = match.group(1)
                        # Remove https:// or wss:// if present
                        hostname = hostname.replace("https://", "").replace(
                            "wss://", ""
                        )
                        return "https://" + hostname, "wss://" + hostname

                    # Alternative: Look for trycloudflare.com domain
                    match = re.search(r"([a-z0-9-]+\.trycloudflare\.com)", text)
                    if match:
                        hostname = match.group(1)
                        hostname = hostname.replace("https://", "").replace(
                            "wss://", ""
                        )
                        return f"https://{hostname}", f"wss://{hostname}"

                    logger.warning("Could not find tunnel URL in cloudflared metrics")
                    return None

        except asyncio.TimeoutError:
            logger.debug("Timeout connecting to cloudflared metrics endpoint")
            return None
        except aiohttp.ClientError as e:
            # Expected when no tunnel container runs; the miss is cached.
            logger.debug(f"Error connecting to cloudflared: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error getting cloudflared URL: {e}")
            return None
