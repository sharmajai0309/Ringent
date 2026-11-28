"""Quick setup run again: a renamed business keeps its Plivo config, a new
Cal.com key replaces the saved one."""

from types import SimpleNamespace

import pytest

from api.routes import onboarding
from api.services.onboarding.smb_setup import CalendarAccount

USER = SimpleNamespace(selected_organization_id=7)


def _config(id, name, auth_id, provider="plivo"):
    return SimpleNamespace(
        id=id, name=name, provider=provider, credentials={"auth_id": auth_id}
    )


@pytest.mark.asyncio
async def test_a_renamed_business_finds_its_plivo_config_by_account(monkeypatch):
    rows = [
        _config(1, "Plivo - Old Name", "MA-1"),
        _config(2, "Plivo - Other", "MA-2"),
    ]

    async def list_configs(org_id):
        assert org_id == 7
        return rows

    monkeypatch.setattr(
        onboarding.db_client, "list_telephony_configurations", list_configs
    )
    find = onboarding._actions(USER).find_config

    assert await find("Plivo - New Name", "MA-1") == 1
    # unknown account: fall back to the name, then to "not found"
    assert await find("Plivo - Other", "MA-9") == 2
    assert await find("Plivo - Nobody", "MA-9") is None


@pytest.mark.asyncio
async def test_a_telnyx_config_with_the_same_name_is_not_taken(monkeypatch):
    async def list_configs(org_id):
        return [_config(1, "Plivo - Glow", "MA-1", provider="telnyx")]

    monkeypatch.setattr(
        onboarding.db_client, "list_telephony_configurations", list_configs
    )
    assert await onboarding._actions(USER).find_config("Plivo - Glow", "MA-1") is None


def _calendar(key="new-key", event_type_id=99):
    return CalendarAccount(
        api_key=key, event_type_id=event_type_id, timezone="Asia/Kolkata"
    )


def _patch_calendar(monkeypatch, existing):
    seen = {"cred_update": [], "tool_update": [], "cred_create": [], "tool_create": []}

    async def get_tools(org_id, status=None, category=None):
        return existing

    async def update_credential(uuid, body, user):
        seen["cred_update"].append((uuid, body.credential_data))
        return SimpleNamespace(uuid=uuid)

    async def create_credential(body, user):
        seen["cred_create"].append(body.credential_data)
        return SimpleNamespace(uuid="cred-new")

    async def update_tool(uuid, body, user):
        seen["tool_update"].append((uuid, body.definition.model_dump()))
        return SimpleNamespace(tool_uuid=uuid)

    async def create_tool(body, user):
        seen["tool_create"].append(body.definition.model_dump())
        return SimpleNamespace(tool_uuid="tool-new")

    monkeypatch.setattr(onboarding.db_client, "get_tools_for_organization", get_tools)
    monkeypatch.setattr(
        onboarding.credential_routes, "update_credential", update_credential
    )
    monkeypatch.setattr(
        onboarding.credential_routes, "create_credential", create_credential
    )
    monkeypatch.setattr(onboarding.tool_routes, "update_tool", update_tool)
    monkeypatch.setattr(onboarding.tool_routes, "create_tool", create_tool)
    return seen


@pytest.mark.asyncio
async def test_rerun_replaces_the_saved_calendar_key_and_settings(monkeypatch):
    tool = SimpleNamespace(
        name="Booking Calendar",
        tool_uuid="tool-1",
        definition={
            "schema_version": 1,
            "type": "calendar",
            "config": {
                "provider": "cal_com",
                "credential_uuid": "cred-1",
                "event_type_id": 1,
                "timezone": "UTC",
                "fallback_email": "old@example.com",
            },
        },
    )
    seen = _patch_calendar(monkeypatch, [tool])

    uuid = await onboarding._actions(USER).create_calendar_tool(
        "Booking Calendar", _calendar()
    )

    assert uuid == "tool-1"
    assert seen["cred_update"] == [("cred-1", {"token": "new-key"})]
    assert seen["cred_create"] == [] and seen["tool_create"] == []
    config = seen["tool_update"][0][1]["config"]
    assert config["credential_uuid"] == "cred-1"
    assert config["event_type_id"] == 99
    assert config["timezone"] == "Asia/Kolkata"
    assert not config.get("fallback_email")  # cleared in the form, so cleared here too


@pytest.mark.asyncio
async def test_rerun_makes_a_new_key_when_the_old_one_was_deleted(monkeypatch):
    tool = SimpleNamespace(
        name="Booking Calendar",
        tool_uuid="tool-1",
        definition={
            "schema_version": 1,
            "type": "calendar",
            "config": {
                "provider": "cal_com",
                "credential_uuid": "gone",
                "event_type_id": 1,
            },
        },
    )
    seen = _patch_calendar(monkeypatch, [tool])

    async def missing(uuid, body, user):
        raise onboarding.HTTPException(status_code=404, detail="Credential not found")

    monkeypatch.setattr(onboarding.credential_routes, "update_credential", missing)

    await onboarding._actions(USER).create_calendar_tool(
        "Booking Calendar", _calendar()
    )

    assert seen["cred_create"] == [{"token": "new-key"}]
    assert seen["tool_update"][0][1]["config"]["credential_uuid"] == "cred-new"


@pytest.mark.asyncio
async def test_first_run_still_creates_the_tool(monkeypatch):
    seen = _patch_calendar(monkeypatch, [])

    uuid = await onboarding._actions(USER).create_calendar_tool(
        "Booking Calendar", _calendar()
    )

    assert uuid == "tool-new"
    assert seen["cred_create"] == [{"token": "new-key"}]
    assert seen["tool_update"] == []


@pytest.mark.asyncio
async def test_wrong_plivo_details_get_a_plain_message(monkeypatch):
    async def create(body, user):
        raise onboarding.HTTPException(
            status_code=401,
            detail="Failed to auto-create Plivo Application: HTTP 401 {}",
        )

    async def list_configs(org_id):
        return []

    monkeypatch.setattr(
        onboarding.db_client, "list_telephony_configurations", list_configs
    )
    monkeypatch.setattr(
        onboarding.organization_routes, "create_telephony_configuration", create
    )

    with pytest.raises(onboarding.SetupStepError) as error:
        await onboarding._actions(USER).create_config(
            "Plivo - Glow", onboarding.PlivoAccount("MA1", "bad", "+918012345678")
        )

    assert "Check the Auth ID and Auth Token" in str(error.value)


def _link(monkeypatch, *, result, numbers=None):
    class Provider:
        async def link_number(self, address):
            self.address = address
            return result

    provider = Provider()

    async def numbers_for(config_id):
        return (
            numbers
            if numbers is not None
            else [SimpleNamespace(id=5, address="+918012345678")]
        )

    async def get_provider(config_id, org_id):
        return provider

    monkeypatch.setattr(
        onboarding.db_client, "list_phone_numbers_for_config", numbers_for
    )
    monkeypatch.setattr(onboarding, "get_telephony_provider_by_id", get_provider)
    return provider


@pytest.mark.asyncio
async def test_link_number_asks_the_provider_to_link_that_number(monkeypatch):
    provider = _link(monkeypatch, result=SimpleNamespace(ok=True, message=""))

    await onboarding._actions(USER).link_number(3, 5)

    assert provider.address == "+918012345678"


@pytest.mark.asyncio
async def test_link_number_reports_what_plivo_said(monkeypatch):
    _link(monkeypatch, result=SimpleNamespace(ok=False, message="Plivo API 404: nope"))

    with pytest.raises(onboarding.SetupStepError) as error:
        await onboarding._actions(USER).link_number(3, 5)

    assert "Plivo API 404" in str(error.value)


@pytest.mark.asyncio
async def test_link_number_fails_cleanly_when_the_number_is_gone(monkeypatch):
    _link(monkeypatch, result=SimpleNamespace(ok=True, message=""), numbers=[])

    with pytest.raises(onboarding.SetupStepError):
        await onboarding._actions(USER).link_number(3, 5)


@pytest.mark.asyncio
async def test_owner_transfer_tool_is_created_once_then_its_number_is_replaced(
    monkeypatch,
):
    seen = _patch_calendar(monkeypatch, [])
    uuid = await onboarding._actions(USER).create_transfer_tool(
        "Call the Owner", "+919876543210", "One moment."
    )
    assert uuid == "tool-new"
    created = seen["tool_create"][0]
    assert created["type"] == "transfer_call"
    assert created["config"]["destination"] == "+919876543210"
    assert created["config"]["customMessage"] == "One moment."

    tool = SimpleNamespace(
        name="Call the Owner",
        tool_uuid="tool-9",
        definition={
            "schema_version": 1,
            "type": "transfer_call",
            "config": {"destination": "+910000000000", "timeout": 20},
        },
    )
    seen = _patch_calendar(monkeypatch, [tool])
    uuid = await onboarding._actions(USER).create_transfer_tool(
        "Call the Owner", "+919876543210", "One moment."
    )
    assert uuid == "tool-9" and seen["tool_create"] == []
    config = seen["tool_update"][0][1]["config"]
    assert config["destination"] == "+919876543210"
    assert config["timeout"] == 20  # a hand-tuned setting survives


@pytest.mark.asyncio
@pytest.mark.parametrize("status,kept", [("archived", False), ("active", True)])
async def test_a_deleted_agent_on_the_number_is_not_reused(monkeypatch, status, kept):
    row = SimpleNamespace(
        id=5, address_normalized="+911234567890", inbound_workflow_id=27
    )

    async def numbers(config_id):
        return [row]

    async def workflow(workflow_id, organization_id=None, user_id=None):
        return SimpleNamespace(name="Gym", status=status, workflow_configurations={})

    monkeypatch.setattr(onboarding.db_client, "list_phone_numbers_for_config", numbers)
    monkeypatch.setattr(onboarding.db_client, "get_workflow", workflow)
    found = await onboarding._actions(USER).find_number(1, "+911234567890")

    assert found.id == 5
    assert (found.inbound_workflow_id == 27) is kept
