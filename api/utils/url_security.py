import asyncio
import ipaddress
import os
import socket
from typing import Any
from urllib.parse import urlparse

import aiohttp
import aiohttp.abc
import httpx

from api.constants import OUTBOUND_URL_ALLOWED_HOSTS

_NAT64_NETWORK = ipaddress.ip_network("64:ff9b::/96")


class UnresolvableServiceURLError(ValueError):
    """The hostname did not resolve; unlike a blocked address this may pass later."""


async def avalidate_user_configured_service_url(url: str, *, field_name: str) -> None:
    """``validate_user_configured_service_url`` without blocking the event loop on DNS."""
    await asyncio.to_thread(
        validate_user_configured_service_url, url, field_name=field_name
    )


def validate_user_configured_service_url(
    url: str,
    *,
    field_name: str,
    platform_url: str | None = None,
) -> None:
    """A model service URL from a customer's settings, under one policy in every mode.

    A self-hosted model on a private address needs an exact entry in
    ``OUTBOUND_URL_ALLOWED_HOSTS``, set by whoever runs this deployment. ``platform_url`` and
    ``MANAGED_EMBEDDINGS_URL`` are addresses that deployment set itself: only those exact
    URLs skip the check.
    """
    if url and url in (platform_url, os.getenv("MANAGED_EMBEDDINGS_URL")):
        return

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https", "ws", "wss"} or not parsed.hostname:
        raise ValueError(f"{field_name} must be an http, https, ws, or wss URL")

    hostname = parsed.hostname
    if _is_allowlisted(hostname, parsed.port):
        return
    if hostname.lower() == "localhost":
        raise ValueError(
            f"{field_name} cannot point to localhost unless it is in "
            "OUTBOUND_URL_ALLOWED_HOSTS"
        )

    for ip in _resolve_hostname_ips(hostname, parsed.port):
        if _is_blocked_saas_service_ip(ip):
            raise ValueError(
                f"{field_name} must resolve to a public IP address, or be in "
                "OUTBOUND_URL_ALLOWED_HOSTS"
            )


def _is_allowlisted(hostname: str, port: int | None) -> bool:
    host = hostname.lower()
    return host in OUTBOUND_URL_ALLOWED_HOSTS or (
        port is not None and f"{host}:{port}" in OUTBOUND_URL_ALLOWED_HOSTS
    )


def is_allowlisted_host(hostname: str, port: int | None) -> bool:
    return _is_allowlisted(hostname, port)


def _checked_public_ips(hostname: str, port: int | None) -> list[str]:
    """The addresses a name resolves to. Raises ValueError if any is not public."""
    ips = _resolve_hostname_ips(hostname, port)
    if not ips or any(_is_blocked_saas_service_ip(ip) for ip in ips):
        raise ValueError("must resolve only to public IP addresses")
    return [str(ip) for ip in ips]


def validate_outbound_url(url: str, *, field_name: str) -> None:
    """A customer-controlled URL the platform will call, in every deployment mode.

    Passing is not enough on its own: the name could resolve elsewhere by the time of
    the request. Send it through ``guarded_transport``.
    """
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"{field_name} must be an http or https URL")
    if _is_allowlisted(parsed.hostname, parsed.port):
        return
    try:
        _checked_public_ips(parsed.hostname, parsed.port)
    except UnresolvableServiceURLError:
        raise
    except ValueError as e:
        raise ValueError(f"{field_name} {e}") from e


async def avalidate_outbound_url(url: str, *, field_name: str) -> None:
    await asyncio.to_thread(validate_outbound_url, url, field_name=field_name)


def reject_literal_private_url(url: str, *, field_name: str) -> None:
    """The check at save time, with no DNS: a name may not exist yet, and a template
    has no address until the call. Runtime checks every request anyway."""
    if "{{" in url:
        return
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"{field_name} must be an http(s) URL")
    if _is_allowlisted(parsed.hostname, parsed.port):
        return
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError(f"{field_name} cannot point to localhost")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return
    if _is_blocked_saas_service_ip(ip):
        raise ValueError(f"{field_name} must be a public address")


def guarded_transport(http: Any = httpx) -> Any:
    """An HTTP transport that checks every hop and connects only to the address it checked.

    Each request, including each redirect a client follows, is resolved once here. All
    answers must be public, and the connection goes to one of them by IP, so the name
    cannot change its answer between the check and the connect. TLS and the Host header
    still use the name. ``http`` is the httpx family of the client using it.
    """

    class GuardedTransport(http.AsyncBaseTransport):
        def __init__(self) -> None:
            self._inner = http.AsyncHTTPTransport()

        async def handle_async_request(self, request):
            url = request.url
            host, port = url.host, url.port
            if url.scheme not in ("http", "https") or not host:
                raise http.ConnectError("Only http and https URLs are allowed")
            if not _is_allowlisted(host, port):
                try:
                    ips = await asyncio.to_thread(_checked_public_ips, host, port)
                except ValueError as e:
                    # ConnectError: nothing left this machine.
                    raise http.ConnectError(f"Destination refused: {e}") from e
                request.url = url.copy_with(host=ips[0])
                request.extensions = {**request.extensions, "sni_hostname": host}
            return await self._inner.handle_async_request(request)

        async def aclose(self) -> None:
            await self._inner.aclose()

    return GuardedTransport()


class OutboundDestinationRefused(aiohttp.ClientConnectionError):
    """aiohttp's name for the same refusal: its callers already handle connection errors."""


class _GuardedResolver(aiohttp.abc.AbstractResolver):
    """Answers only with addresses it checked, so aiohttp connects to exactly those."""

    async def resolve(self, host, port=0, family=socket.AF_UNSPEC):
        if _is_allowlisted(host, port):
            return await aiohttp.ThreadedResolver().resolve(host, port, family)
        try:
            ips = await asyncio.to_thread(_checked_public_ips, host, port)
        except ValueError as e:
            raise OutboundDestinationRefused(f"Destination refused: {e}") from e
        return [
            {
                "hostname": host,
                "host": ip,
                "port": port,
                "family": socket.AF_INET6 if ":" in ip else socket.AF_INET,
                "proto": 0,
                "flags": socket.AI_NUMERICHOST,
            }
            for ip in ips
        ]

    async def close(self) -> None:
        return None


class GuardedConnector(aiohttp.TCPConnector):
    """For aiohttp calls to an address from a customer's settings, such as a PBX.

    aiohttp skips the resolver for a literal IP, so that case is checked here. This runs for
    every connection, redirects included. No DNS cache: each new connection is checked again.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(resolver=_GuardedResolver(), use_dns_cache=False, **kwargs)

    async def connect(self, req, traces, timeout):
        host, port = req.url.host, req.url.port
        if req.url.scheme not in ("http", "https", "ws", "wss") or not host:
            raise OutboundDestinationRefused("Only http and https URLs are allowed")
        if not _is_allowlisted(host, port):
            try:
                ip = ipaddress.ip_address(host.strip("[]"))
            except ValueError:
                pass  # a name: the resolver checks it
            else:
                if _is_blocked_saas_service_ip(ip):
                    raise OutboundDestinationRefused(
                        "Destination refused: must be a public address"
                    )
        return await super().connect(req, traces, timeout)


async def pinned_websocket_target(http_url: str) -> dict[str, Any]:
    """Arguments for ``websockets.connect`` that fix the connection to a checked address.

    Empty for an allowlisted host, which connects as usual. Raises ValueError if refused.
    """
    parsed = urlparse(http_url)
    await avalidate_outbound_url(http_url, field_name="WebSocket endpoint")
    if _is_allowlisted(parsed.hostname, parsed.port):
        return {}
    secure = parsed.scheme == "https"
    ips = await asyncio.to_thread(_checked_public_ips, parsed.hostname, parsed.port)
    target: dict[str, Any] = {
        "host": ips[0],
        "port": parsed.port or (443 if secure else 80),
    }
    if secure:
        target["server_hostname"] = parsed.hostname
    return target


def _resolve_hostname_ips(
    hostname: str, port: int | None
) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        return [ipaddress.ip_address(hostname)]
    except ValueError:
        pass

    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise UnresolvableServiceURLError(
            "Could not resolve service URL hostname"
        ) from e

    return [ipaddress.ip_address(addr_info[4][0]) for addr_info in addr_infos]


def _is_blocked_saas_service_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    # An IPv4 address wrapped in IPv6 is judged as what it really reaches.
    mapped = getattr(ip, "ipv4_mapped", None) or getattr(ip, "sixtofour", None)
    if mapped is not None:
        ip = mapped
    return (
        not ip.is_global
        or ip.is_multicast
        or (ip.version == 6 and ip in _NAT64_NETWORK)
    )
