"""The CRM tool's shape: opt-in functions, declared arguments only, registration."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from api.enums import ToolCategory
from api.schemas.tool import CreateToolRequest
from api.services.workflow.pipecat_engine_custom_tools import CustomToolManager
from api.services.workflow.tools import crm as crm_tool


def _tool(*operations):
    return SimpleNamespace(
        name="Front desk",
        tool_uuid="t-crm",
        category=ToolCategory.CRM.value,
        definition={"type": "crm", "config": {"operations": list(operations)}},
    )


def test_only_enabled_operations_become_functions():
    names = [
        f["name"]
        for f in crm_tool.crm_function_definitions(
            _tool("find_customer", "book_appointment")
        )
    ]
    assert names == ["front_desk_find_customer", "front_desk_book_appointment"]
    for fn in crm_tool.crm_function_definitions(_tool(*crm_tool._RUNNERS)):
        # The organization is never something the model can name.
        assert not {"organization_id", "org_id", "workflow_run_id"} & set(
            fn["properties"]
        )


def test_create_request_validates_crm_config():
    ok = CreateToolRequest(
        name="Gym CRM",
        category="crm",
        definition={"type": "crm", "config": {"operations": ["find_customer"]}},
    )
    assert ok.definition.config.appointment_minutes == 60
    with pytest.raises(ValidationError):
        CreateToolRequest(
            name="x",
            category="crm",
            definition={"type": "crm", "config": {"operations": ["drop_table"]}},
        )
    with pytest.raises(ValidationError):
        CreateToolRequest(
            name="x",
            category="crm",
            definition={"type": "crm", "config": {"operations": []}},
        )


@pytest.fixture(autouse=True)
def _agent_has_a_business(monkeypatch):
    # These tests exercise the tool with patched runners; the agent's business lookup
    # is covered against the database in test_crm_db.py.
    monkeypatch.setattr(crm_tool, "_business_for_call", AsyncMock(return_value=1))


async def test_undeclared_arguments_are_dropped():
    seen = {}

    async def fake(tool, context, arguments):
        seen.update(arguments)
        return {"status": "ok"}

    context = crm_tool.CallContext(
        organization_id=1, workflow_run_id=None, caller_phone=None
    )
    with patch.dict(crm_tool._RUNNERS, {"find_customer": fake}):
        await crm_tool.run_crm_operation(
            _tool("find_customer"),
            "find_customer",
            {"phone": "1", "organization_id": 99, "sql": "x"},
            context,
        )
    assert seen == {"phone": "1"}


async def test_engine_registers_one_function_per_operation(mock_engine):
    tool = _tool("find_customer", "create_lead")
    manager = CustomToolManager(mock_engine)
    with patch(
        "api.services.workflow.pipecat_engine_custom_tools.db_client.get_tools_by_uuids",
        AsyncMock(return_value=[tool]),
    ):
        schemas = await manager.get_tool_schemas(["t-crm"])
        await manager.register_handlers(["t-crm"])
    assert [s.name for s in schemas] == [
        "front_desk_find_customer",
        "front_desk_create_lead",
    ]
    registered = [
        c.args[0] for c in mock_engine.active_agent.llm.register_function.call_args_list
    ]
    assert registered == ["front_desk_find_customer", "front_desk_create_lead"]


async def test_availability_knows_today_and_refuses_the_past():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    ist = ZoneInfo("Asia/Kolkata")
    today = datetime.now(ist).date()
    seen = {}

    async def free_slots(organization_id, *, first_day, **kwargs):
        seen["first_day"] = first_day
        return []

    tool = _tool("check_availability")
    context = crm_tool.CallContext(
        organization_id=1, workflow_run_id=None, caller_phone=None
    )
    with (
        patch.object(
            crm_tool.availability, "organization_tz", AsyncMock(return_value=ist)
        ),
        patch.object(crm_tool.availability, "free_slots", free_slots),
    ):
        # A model that guesses a past year is told today's date instead of "no slots".
        past = await crm_tool.run_crm_operation(
            tool, "check_availability", {"date": "2025-06-11"}, context
        )
        assert past["status"] == "error" and today.isoformat() in past["error"]
        assert "first_day" not in seen
        result = await crm_tool.run_crm_operation(
            tool, "check_availability", {"date": "tomorrow"}, context
        )
    assert seen["first_day"] == today + timedelta(days=1)
    assert result["today"].startswith(today.isoformat())


async def test_the_wait_line_is_said_before_a_booking_only(mock_engine):
    tool = _tool("find_customer", "book_appointment")
    tool.definition["config"]["wait_message"] = "One moment, booking that now."
    mock_engine.queue_text_message = AsyncMock()
    manager = CustomToolManager(mock_engine)
    with patch(
        "api.services.workflow.pipecat_engine_custom_tools.db_client.get_tools_by_uuids",
        AsyncMock(return_value=[tool]),
    ):
        await manager.register_handlers(["t-crm"])
    handlers = {
        c.args[0]: c.args[1]
        for c in mock_engine.active_agent.llm.register_function.call_args_list
    }
    with patch(
        "api.services.workflow.pipecat_engine_custom_tools.run_crm_operation",
        AsyncMock(return_value={"status": "ok"}),
    ):
        for name in ("front_desk_find_customer", "front_desk_book_appointment"):
            params = SimpleNamespace(arguments={}, result_callback=AsyncMock())
            await handlers[name](params)
    mock_engine.queue_text_message.assert_awaited_once_with(
        "One moment, booking that now.", mute_user=True
    )
