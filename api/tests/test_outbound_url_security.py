"""Customer-controlled URLs cannot reach anything private, in any deployment mode."""

import ipaddress
from unittest.mock import AsyncMock, patch

import httpx
import httpx2
import pytest

from api.schemas.tool import HttpApiConfig, McpToolConfig
from api.services.workflow.mcp_tool_session import McpToolSession
from api.services.workflow.tools.custom_tool import execute_http_tool
from api.utils import url_security
from api.utils.url_security import (
    avalidate_outbound_url,
    guarded_transport,
    reject_literal_private_url,
    validate_outbound_url,
    validate_user_configured_service_url,
)

PUBLIC = "93.184.216.34"


def _dns(table: dict[str, list[str]]):
    def resolve(hostname, port):
        try:
            return [ipaddress.ip_address(hostname)]
        except ValueError:
            pass
        answers = table.get(hostname)
        if answers is None:
            raise url_security.UnresolvableServiceURLError("no such host")
        return [ipaddress.ip_address(a) for a in answers]

    return patch.object(url_security, "_resolve_hostname_ips", resolve)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost:8000/",
        "http://10.0.0.5/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://100.64.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://[fc00::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://[64:ff9b::7f00:1]/",
        "http://0.0.0.0/",
        "http://224.0.0.1/",
        "ftp://example.com/",
        "file:///etc/passwd",
        "gopher://example.com/",
        "http://",
    ],
)
def test_unsafe_urls_are_refused_in_oss_mode_too(url):
    with _dns({"localhost": ["127.0.0.1"]}), pytest.raises(ValueError):
        validate_outbound_url(url, field_name="u")


def test_a_public_name_that_resolves_private_is_refused():
    with _dns({"sneaky.example.com": ["10.0.0.1"]}), pytest.raises(ValueError):
        validate_outbound_url("https://sneaky.example.com/", field_name="u")


def test_one_private_answer_among_public_ones_is_refused():
    with _dns({"mixed.example.com": [PUBLIC, "127.0.0.1"]}), pytest.raises(ValueError):
        validate_outbound_url("https://mixed.example.com/", field_name="u")


def test_a_public_url_passes():
    with _dns({"api.example.com": [PUBLIC]}):
        validate_outbound_url("https://api.example.com/x", field_name="u")


def test_allowlist_is_exact_and_port_scoped(monkeypatch):
    monkeypatch.setattr(
        url_security,
        "OUTBOUND_URL_ALLOWED_HOSTS",
        frozenset({"crm.lan", "10.0.0.9:8080"}),
    )
    with _dns({"crm.lan": ["10.0.0.5"], "other.lan": ["10.0.0.5"]}):
        validate_outbound_url("http://crm.lan/", field_name="u")
        validate_outbound_url("http://10.0.0.9:8080/", field_name="u")
        with pytest.raises(ValueError):
            validate_outbound_url("http://10.0.0.9:9090/", field_name="u")
        with pytest.raises(ValueError):
            validate_outbound_url("http://other.lan/", field_name="u")
        with pytest.raises(ValueError):
            validate_outbound_url("http://sub.crm.lan/", field_name="u")


def _recording_inner(http, *responses):
    seen = []
    queue = list(responses)

    async def respond(request):
        seen.append(request)
        return queue.pop(0) if queue else http.Response(200, json={"ok": True})

    return seen, http.MockTransport(respond)


@pytest.mark.asyncio
async def test_transport_connects_to_the_address_it_checked():
    """A name that changes its answer later cannot move the connection."""
    answers = iter([[PUBLIC], ["127.0.0.1"]])

    def resolve(hostname, port):
        return [ipaddress.ip_address(a) for a in next(answers)]

    transport = guarded_transport()
    seen, transport._inner = _recording_inner(httpx)
    with patch.object(url_security, "_resolve_hostname_ips", resolve):
        async with httpx.AsyncClient(transport=transport) as client:
            await client.get("https://rebind.example.com/path?q=1")
    request = seen[0]
    assert request.url.host == PUBLIC
    assert request.url.path == "/path" and request.url.query == b"q=1"
    assert request.headers["host"] == "rebind.example.com"
    assert request.extensions["sni_hostname"] == "rebind.example.com"


@pytest.mark.asyncio
async def test_transport_refuses_a_name_that_now_resolves_private():
    transport = guarded_transport()
    seen, transport._inner = _recording_inner(httpx)
    with _dns({"rebind.example.com": ["127.0.0.1"]}):
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(httpx.RequestError, match="refused"):
                await client.get("https://rebind.example.com/")
    assert seen == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "target",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/admin",
        "http://internal.example.com/",
        "file:///etc/passwd",
    ],
)
async def test_a_redirect_to_a_private_place_is_refused(target):
    transport = guarded_transport()
    seen, transport._inner = _recording_inner(
        httpx, httpx.Response(302, headers={"location": target})
    )
    with _dns({"public.example.com": [PUBLIC], "internal.example.com": ["10.1.1.1"]}):
        async with httpx.AsyncClient(
            transport=transport, follow_redirects=True
        ) as client:
            with pytest.raises(httpx.HTTPError):
                await client.get("https://public.example.com/")
    assert len(seen) == 1  # the first hop only


@pytest.mark.asyncio
async def test_a_redirect_to_a_public_place_is_followed():
    transport = guarded_transport()
    seen, transport._inner = _recording_inner(
        httpx, httpx.Response(302, headers={"location": "https://b.example.com/"})
    )
    with _dns({"a.example.com": [PUBLIC], "b.example.com": ["93.184.216.35"]}):
        async with httpx.AsyncClient(
            transport=transport, follow_redirects=True
        ) as client:
            response = await client.get("https://a.example.com/")
    assert response.status_code == 200
    assert [r.url.host for r in seen] == [PUBLIC, "93.184.216.35"]


@pytest.mark.asyncio
async def test_transport_works_with_the_mcp_sdk_http_family():
    transport = guarded_transport(httpx2)
    seen, transport._inner = _recording_inner(httpx2)
    with _dns({"mcp.example.com": [PUBLIC], "evil.example.com": ["10.0.0.1"]}):
        async with httpx2.AsyncClient(transport=transport) as client:
            await client.post("https://mcp.example.com/mcp", json={})
            with pytest.raises(httpx2.RequestError):
                await client.post("https://evil.example.com/mcp", json={})
    assert [r.url.host for r in seen] == [PUBLIC]


@pytest.mark.asyncio
async def test_http_tool_cannot_reach_a_private_address_through_a_template():
    tool = type(
        "T",
        (),
        {
            "name": "t",
            "tool_uuid": "u",
            "definition": {
                "config": {
                    "method": "GET",
                    "url": "http://{{host}}/x",
                    "parameters": [{"name": "host", "type": "string"}],
                }
            },
        },
    )()
    result = await execute_http_tool(tool, {"host": "169.254.169.254"})
    assert result["status"] == "error"
    assert "URL validation failed" in result["error"]


@pytest.mark.asyncio
async def test_mcp_session_does_not_connect_to_a_private_server():
    session = McpToolSession(
        tool_uuid="u",
        tool_name="n",
        url="http://169.254.169.254/mcp",
        credential=None,
        tools_filter=[],
        timeout_secs=1,
        sse_read_timeout_secs=1,
    )
    with patch("api.services.workflow.mcp_tool_session.MCPClient") as client:
        await session.start()
    client.assert_not_called()
    assert session.available is False


@pytest.mark.asyncio
async def test_mcp_session_sends_through_the_guarded_transport():
    session = McpToolSession(
        tool_uuid="u",
        tool_name="n",
        url="https://mcp.example.com/",
        credential=None,
        tools_filter=[],
        timeout_secs=1,
        sse_read_timeout_secs=1,
    )
    with (
        _dns({"mcp.example.com": [PUBLIC]}),
        patch("api.services.workflow.mcp_tool_session.MCPClient") as client,
    ):
        client.return_value.start = AsyncMock(side_effect=RuntimeError("stop here"))
        await session.start()
    assert client.call_args.kwargs["http_transport_factory"] is guarded_transport


def test_pipecat_client_passes_the_factory_to_its_http_client():
    from pipecat.services.mcp_service import MCPClient, StreamableHttpParameters

    client = MCPClient(
        StreamableHttpParameters(url="https://x.example.com"),
        http_transport_factory=guarded_transport,
    )
    assert client._http_transport_factory is guarded_transport


@pytest.mark.parametrize(
    "build",
    [
        lambda url: HttpApiConfig(method="GET", url=url),
        lambda url: McpToolConfig(url=url),
    ],
)
def test_saving_a_tool_refuses_a_literal_private_url(build):
    with pytest.raises(ValueError):
        build("http://169.254.169.254/")
    with pytest.raises(ValueError):
        build("http://localhost:3000/")


def test_saving_allows_a_template_and_a_name_not_yet_resolvable():
    reject_literal_private_url("https://{{host}}/x", field_name="u")
    reject_literal_private_url("https://not-created-yet.example.com/", field_name="u")


@pytest.mark.asyncio
async def test_async_variant_refuses_too():
    with pytest.raises(ValueError):
        await avalidate_outbound_url("http://10.0.0.1/", field_name="u")


def test_hostinger_embeddings_address_was_refused_and_only_it_is_excepted(monkeypatch):
    """`http://embeddings:8020/v1` on a saas deployment: an internal name."""
    internal = "http://embeddings:8020/v1"
    with _dns({"embeddings": ["172.20.0.5"]}):
        with pytest.raises(ValueError):
            validate_user_configured_service_url(internal, field_name="base_url")
        validate_user_configured_service_url(
            internal, field_name="base_url", platform_url=internal
        )
        with pytest.raises(ValueError):
            validate_user_configured_service_url(
                "http://embeddings:9000/v1",
                field_name="base_url",
                platform_url=internal,
            )


def test_embedding_service_uses_the_exception_only_for_the_platform_address(
    monkeypatch,
):
    from api.services.gen_ai.embedding.openai_service import OpenAIEmbeddingService

    monkeypatch.setenv("MANAGED_EMBEDDINGS_URL", "http://embeddings:8020/v1")
    with _dns({"embeddings": ["172.20.0.5"], "attacker.internal": ["10.0.0.1"]}):
        OpenAIEmbeddingService(
            db_client=None, api_key="k", base_url="http://embeddings:8020/v1"
        )
        with pytest.raises(ValueError):
            OpenAIEmbeddingService(
                db_client=None, api_key="k", base_url="http://attacker.internal/v1"
            )


async def _aiohttp_get(url, *handler_args):
    import aiohttp

    from api.utils.url_security import GuardedConnector

    async with aiohttp.ClientSession(connector=GuardedConnector()) as session:
        async with session.get(url, allow_redirects=True) as response:
            return response.status


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest",
        "http://127.0.0.1:1/",
        "http://10.0.0.5/vicidial/agc/api.php",
        "http://[::ffff:127.0.0.1]/",
    ],
)
async def test_vicidial_style_session_refuses_a_literal_private_address(url):
    import aiohttp

    with pytest.raises(aiohttp.ClientConnectionError, match="refused"):
        await _aiohttp_get(url)


@pytest.mark.asyncio
async def test_vicidial_style_session_refuses_a_name_that_resolves_private():
    import aiohttp

    with (
        _dns({"pbx.example.com": ["10.0.0.5"]}),
        pytest.raises(aiohttp.ClientConnectionError, match="refused"),
    ):
        await _aiohttp_get("http://pbx.example.com/")


@pytest.mark.asyncio
async def test_a_pbx_on_the_allowlist_connects(monkeypatch):
    """A real local server, reached only because this exact host and port is listed."""
    from aiohttp import web

    async def ok(_request):
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_get("/", ok)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        import aiohttp

        with pytest.raises(aiohttp.ClientConnectionError):
            await _aiohttp_get(f"http://127.0.0.1:{port}/")
        monkeypatch.setattr(
            url_security, "OUTBOUND_URL_ALLOWED_HOSTS", frozenset({f"127.0.0.1:{port}"})
        )
        assert await _aiohttp_get(f"http://127.0.0.1:{port}/") == 200
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_a_redirect_from_an_allowed_pbx_to_a_private_place_is_refused(
    monkeypatch,
):
    from aiohttp import ClientConnectionError, web

    async def redirect(_request):
        raise web.HTTPFound("http://169.254.169.254/latest")

    app = web.Application()
    app.router.add_get("/", redirect)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    monkeypatch.setattr(
        url_security, "OUTBOUND_URL_ALLOWED_HOSTS", frozenset({f"127.0.0.1:{port}"})
    )
    try:
        with pytest.raises(ClientConnectionError, match="refused"):
            await _aiohttp_get(f"http://127.0.0.1:{port}/")
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_ari_socket_goes_to_the_checked_address():
    from api.utils.url_security import pinned_websocket_target

    with _dns({"ari.example.com": [PUBLIC], "pbx.lan": ["10.0.0.5"]}):
        target = await pinned_websocket_target("https://ari.example.com:8089")
        assert target == {
            "host": PUBLIC,
            "port": 8089,
            "server_hostname": "ari.example.com",
        }
        with pytest.raises(ValueError):
            await pinned_websocket_target("http://pbx.lan:8088")


@pytest.mark.asyncio
async def test_ari_socket_to_a_listed_private_pbx_is_not_pinned(monkeypatch):
    from api.utils.url_security import pinned_websocket_target

    monkeypatch.setattr(
        url_security, "OUTBOUND_URL_ALLOWED_HOSTS", frozenset({"pbx.lan:8088"})
    )
    with _dns({"pbx.lan": ["10.0.0.5"]}):
        assert await pinned_websocket_target("http://pbx.lan:8088") == {}


def _llm(**kwargs):
    from api.services.pipecat.service_factory import create_llm_service_from_provider

    return create_llm_service_from_provider(**kwargs)


def _sends_through_guard(client) -> bool:
    return type(client._client._transport).__name__ == "GuardedTransport"


def test_a_customer_model_url_is_pinned_and_a_vendor_host_is_left_alone():
    with _dns({"my-llm.example.com": [PUBLIC]}):
        custom = _llm(
            provider="openai",
            model="m",
            api_key="k",
            base_url="https://my-llm.example.com/v1",
        )
    assert _sends_through_guard(custom._client)
    vendor = _llm(provider="openai", model="m", api_key="k")
    assert not _sends_through_guard(vendor._client)


@pytest.mark.asyncio
async def test_a_pinned_model_client_refuses_a_rebinding_host_at_request_time():
    with _dns({"my-llm.example.com": [PUBLIC]}):
        custom = _llm(
            provider="openai",
            model="m",
            api_key="k",
            base_url="https://my-llm.example.com/v1",
        )
    with _dns({"my-llm.example.com": ["169.254.169.254"]}):
        with pytest.raises(Exception, match="(?i)connection"):
            await custom._client.with_options(max_retries=0).chat.completions.create(
                model="m", messages=[]
            )


def test_private_model_url_is_refused_in_every_mode():
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        _llm(provider="openai", model="m", api_key="k", base_url="http://10.0.0.5/v1")


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://api.deepgram.com", True),
        ("https://api.eu.deepgram.com", True),
        ("https://deepgram.com.evil.example.com", False),
    ],
)
def test_deepgram_url_stays_on_the_vendor_host(url, ok):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from api.services.pipecat.service_factory import _deepgram_base_url

    config = SimpleNamespace(base_url=url)
    if ok:
        assert _deepgram_base_url(config) == url
    else:
        with pytest.raises(HTTPException):
            _deepgram_base_url(config)
