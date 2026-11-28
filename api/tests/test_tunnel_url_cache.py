"""TunnelURLProvider caches the cloudflared lookup so /health doesn't stall on it."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from api.utils import tunnel
from api.utils.tunnel import TunnelURLProvider

URLS = ("https://abc.trycloudflare.com", "wss://abc.trycloudflare.com")


@pytest.fixture(autouse=True)
def _reset_cache():
    TunnelURLProvider.reset_cache()
    yield
    TunnelURLProvider.reset_cache()


@pytest.mark.asyncio
async def test_hit_is_cached():
    with patch.object(
        TunnelURLProvider, "_get_cloudflared_urls", AsyncMock(return_value=URLS)
    ) as lookup:
        assert await TunnelURLProvider.get_tunnel_urls() == URLS
        assert await TunnelURLProvider.get_tunnel_urls() == URLS
    assert lookup.await_count == 1


@pytest.mark.asyncio
async def test_miss_is_cached_and_raises():
    with patch.object(
        TunnelURLProvider, "_get_cloudflared_urls", AsyncMock(return_value=None)
    ) as lookup:
        for _ in range(3):
            with pytest.raises(ValueError):
                await TunnelURLProvider.get_tunnel_urls()
    assert lookup.await_count == 1


@pytest.mark.asyncio
async def test_lookup_exception_is_treated_as_miss():
    with patch.object(
        TunnelURLProvider,
        "_get_cloudflared_urls",
        AsyncMock(side_effect=RuntimeError("boom")),
    ):
        with pytest.raises(ValueError):
            await TunnelURLProvider.get_tunnel_urls()


@pytest.mark.asyncio
async def test_concurrent_first_calls_share_one_lookup():
    async def slow_lookup():
        await asyncio.sleep(0.01)
        return URLS

    with patch.object(
        TunnelURLProvider, "_get_cloudflared_urls", AsyncMock(side_effect=slow_lookup)
    ) as lookup:
        results = await asyncio.gather(
            *(TunnelURLProvider.get_tunnel_urls() for _ in range(5))
        )
    assert results == [URLS] * 5
    assert lookup.await_count == 1


@pytest.mark.asyncio
async def test_expired_entry_served_stale_then_refreshed_in_background():
    new_urls = ("https://new.trycloudflare.com", "wss://new.trycloudflare.com")
    with patch.object(
        TunnelURLProvider,
        "_get_cloudflared_urls",
        AsyncMock(side_effect=[None, new_urls]),
    ) as lookup:
        with pytest.raises(ValueError):
            await TunnelURLProvider.get_tunnel_urls()

        # Expire the cached miss: the next call answers from the cache right
        # away and kicks off a refresh instead of waiting on it.
        TunnelURLProvider._expires_at = 0.0
        with pytest.raises(ValueError):
            await TunnelURLProvider.get_tunnel_urls()

        await TunnelURLProvider._refresh_task
        assert await TunnelURLProvider.get_tunnel_urls() == new_urls
    assert lookup.await_count == 2


@pytest.mark.asyncio
async def test_hit_lives_longer_than_miss():
    assert tunnel._HIT_TTL_SECONDS > tunnel._MISS_TTL_SECONDS
    with (
        patch.object(
            TunnelURLProvider, "_get_cloudflared_urls", AsyncMock(return_value=URLS)
        ),
        patch.object(tunnel.time, "monotonic", return_value=1000.0),
    ):
        await TunnelURLProvider.get_tunnel_urls()
    assert TunnelURLProvider._expires_at == 1000.0 + tunnel._HIT_TTL_SECONDS
