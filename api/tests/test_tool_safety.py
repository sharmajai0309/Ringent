"""The model chooses declared parameters only; the owner's values and secrets are out of reach."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from loguru import logger
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema

from api.services.workflow.mcp_tool_session import McpToolSession
from api.services.workflow.pipecat_engine_custom_tools import CustomToolManager
from api.services.workflow.tools import custom_tool
from api.services.workflow.tools.custom_tool import execute_http_tool
from api.services.workflow.tools.tool_safety import (
    MAX_RESULT_CHARS,
    REDACTED,
    RepeatedCallGuard,
    minimize_tool_result,
)


def _tool(**config):
    return SimpleNamespace(
        name="crm",
        tool_uuid="tool-1",
        description="",
        category="http_api",
        definition={
            "config": {
                "method": "POST",
                "url": "https://api.example.com/x",
                "parameters": [
                    {"name": "note", "type": "string", "required": True},
                    {"name": "count", "type": "number", "required": False},
                ],
                "preset_parameters": [
                    {
                        "name": "account_id",
                        "type": "string",
                        "value_template": "fixed-account",
                    }
                ],
                **config,
            }
        },
    )


@pytest.fixture
def sent():
    """Requests that would leave, through a real client with a fake network."""
    requests = []

    async def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    real_client = httpx.AsyncClient

    def client(**kw):
        kw["transport"] = httpx.MockTransport(respond)
        return real_client(**kw)

    with (
        patch.object(custom_tool.httpx, "AsyncClient", client),
        patch.object(custom_tool, "validate_outbound_url"),
    ):
        yield requests


def _body(request):
    import json

    return json.loads(request.content)


@pytest.mark.asyncio
async def test_the_model_cannot_replace_a_preset(sent):
    await execute_http_tool(_tool(), {"note": "hi", "account_id": "someone-else"})
    assert _body(sent[0]) == {"note": "hi", "account_id": "fixed-account"}


@pytest.mark.asyncio
async def test_undeclared_arguments_never_leave(sent):
    await execute_http_tool(
        _tool(), {"note": "hi", "organization_id": 99, "is_admin": True}
    )
    assert set(_body(sent[0])) == {"note", "account_id"}


@pytest.mark.asyncio
async def test_a_preset_declared_as_a_parameter_too_stays_fixed(sent):
    tool = _tool(
        parameters=[{"name": "account_id", "type": "string", "required": True}]
    )
    await execute_http_tool(tool, {"account_id": "someone-else"})
    assert _body(sent[0]) == {"account_id": "fixed-account"}


@pytest.mark.asyncio
async def test_url_template_cannot_use_a_model_value_for_a_preset(sent):
    tool = _tool(url="https://api.example.com/{{account_id}}/x")
    await execute_http_tool(tool, {"note": "hi", "account_id": "someone-else"})
    assert "someone-else" not in str(sent[0].url)


@pytest.mark.asyncio
async def test_wrong_type_and_missing_required_are_refused_without_a_request(sent):
    bad_type = await execute_http_tool(_tool(), {"note": "hi", "count": "many"})
    missing = await execute_http_tool(_tool(), {"count": 1})
    assert bad_type["status"] == "error" and "count" in bad_type["error"]
    assert "many" not in bad_type["error"]
    assert missing["status"] == "error" and "note" in missing["error"]
    assert sent == []


@pytest.mark.asyncio
async def test_valid_call_still_works_and_types_are_coerced(sent):
    result = await execute_http_tool(_tool(), {"note": "hi", "count": "3"})
    assert result["status"] == "success"
    assert _body(sent[0])["count"] == 3


@pytest.mark.asyncio
async def test_idempotency_key_goes_on_writes_only(sent):
    await execute_http_tool(_tool(), {"note": "hi"}, idempotency_key="k1")
    await execute_http_tool(_tool(method="GET"), {"note": "hi"}, idempotency_key="k2")
    assert sent[0].headers["idempotency-key"] == "k1"
    assert "idempotency-key" not in sent[1].headers


def test_secret_fields_are_redacted_from_what_the_model_sees():
    result = minimize_tool_result(
        {
            "status": "success",
            "data": {
                "name": "Asha",
                "api_key": "k",
                "user": {"password": "p", "auth_token": "t"},
                "items": [{"secret": "s", "pincode": "400001"}],
                "token_count": 5,
            },
        }
    )
    data = result["data"]
    assert data["name"] == "Asha" and data["token_count"] == 5
    assert data["api_key"] == REDACTED
    assert data["user"] == {"password": REDACTED, "auth_token": REDACTED}
    assert data["items"][0] == {"secret": REDACTED, "pincode": "400001"}


def test_a_huge_result_is_cut_down():
    result = minimize_tool_result({"status": "success", "data": "x" * 50000})
    assert result["truncated"] is True and result["status"] == "success"
    assert len(result["data"]) == MAX_RESULT_CHARS
    assert len(minimize_tool_result("y" * 50000)) < MAX_RESULT_CHARS + 20


@pytest.mark.asyncio
async def test_a_repeat_returns_the_first_result_and_a_failure_can_be_retried():
    clock = [0.0]
    guard = RepeatedCallGuard(clock=lambda: clock[0])
    write = AsyncMock(return_value={"status": "success", "id": 1})
    assert await guard.run("k", 30, write) == {"status": "success", "id": 1}
    assert await guard.run("k", 30, write) == {"status": "success", "id": 1}
    assert write.await_count == 1
    clock[0] = 31
    await guard.run("k", 30, write)
    assert write.await_count == 2

    failing = AsyncMock(return_value={"status": "error"})
    await guard.run("f", 30, failing)
    await guard.run("f", 30, failing)
    assert failing.await_count == 2


@pytest.mark.asyncio
async def test_parallel_repeats_share_one_write():
    guard = RepeatedCallGuard()
    release = asyncio.Event()
    calls = []

    async def write():
        calls.append(1)
        await release.wait()
        return {"status": "success"}

    first = asyncio.create_task(guard.run("k", 30, write))
    second = asyncio.create_task(guard.run("k", 30, write))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    release.set()
    assert await first == await second
    assert calls == [1]


def _manager(offered=("crm",)):
    engine = MagicMock()
    engine._workflow_run_id = 7
    engine._call_context_vars = {}
    engine._gathered_context = {}
    engine.queue_text_message = AsyncMock()
    agent = MagicMock()
    agent.tools = ToolsSchema(
        standard_tools=[
            FunctionSchema(name=n, description="", properties={}, required=[])
            for n in offered
        ]
    )
    manager = CustomToolManager(engine, agent)
    manager.get_organization_id = AsyncMock(return_value=1)
    return manager


def _params(arguments):
    return SimpleNamespace(arguments=arguments, result_callback=AsyncMock())


@pytest.mark.asyncio
async def test_a_function_from_another_step_does_not_run():
    manager = _manager(offered=("other_step_tool",))
    handler, _ = manager._create_handler(_tool(), "crm")
    params = _params({"note": "hi"})
    with patch(
        "api.services.workflow.pipecat_engine_custom_tools.execute_http_tool"
    ) as execute:
        await handler(params)
    execute.assert_not_called()
    assert params.result_callback.await_args.args[0]["status"] == "error"


@pytest.mark.asyncio
async def test_a_repeated_write_in_a_call_is_sent_once_and_a_read_every_time():
    manager = _manager()
    handler, _ = manager._create_handler(_tool(), "crm")
    execute = AsyncMock(return_value={"status": "success"})
    with patch(
        "api.services.workflow.pipecat_engine_custom_tools.execute_http_tool", execute
    ):
        await handler(_params({"note": "hi"}))
        await handler(_params({"note": "hi"}))
        assert execute.await_count == 1
        await handler(_params({"note": "something else"}))
        assert execute.await_count == 2
        read, _ = manager._create_handler(_tool(method="GET"), "crm")
        await read(_params({"note": "hi"}))
        await read(_params({"note": "hi"}))
        assert execute.await_count == 4


@pytest.mark.asyncio
async def test_tool_handler_redacts_result_and_keeps_values_out_of_info_logs():
    manager = _manager()
    handler, _ = manager._create_handler(_tool(), "crm")
    params = _params({"note": "my-private-value"})
    lines = []
    sink = logger.add(lines.append, level="INFO")
    try:
        with patch(
            "api.services.workflow.pipecat_engine_custom_tools.execute_http_tool",
            AsyncMock(return_value={"status": "success", "data": {"token": "abc"}}),
        ):
            await handler(params)
    finally:
        logger.remove(sink)
    assert params.result_callback.await_args.args[0]["data"]["token"] == REDACTED
    assert not any("my-private-value" in str(line) for line in lines)


@pytest.mark.asyncio
async def test_mcp_call_sends_declared_arguments_only():
    session = McpToolSession(
        tool_uuid="u",
        tool_name="n",
        url="https://m.example.com",
        credential=None,
        tools_filter=[],
        timeout_secs=1,
        sse_read_timeout_secs=1,
    )
    session.available = True
    session._name_map["n__search"] = "search"
    session._schemas.append(
        FunctionSchema(
            name="n__search", description="", properties={"q": {}}, required=[]
        )
    )
    session._session = MagicMock()
    session._session.call_tool = AsyncMock(
        return_value=SimpleNamespace(content=[], isError=False)
    )
    await session.call("n__search", {"q": "x", "tenant": "other"})
    assert session._session.call_tool.await_args.kwargs["arguments"] == {"q": "x"}
