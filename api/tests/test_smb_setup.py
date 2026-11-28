"""The one-shot small-business setup, with the real handlers replaced by fakes."""

import pytest

from api.services.onboarding.smb_setup import (
    CALENDAR_TOOL_NAME,
    CalendarAccount,
    ExistingNumber,
    PlivoAccount,
    SetupActions,
    SetupRequest,
    SetupStepError,
    run_smb_setup,
)
from api.services.workflow_generator.smb_template import (
    SmbBusiness,
    WhatsAppConfirmation,
)


class Fake:
    """Records what the setup asked for; every action can be made to fail."""

    def __init__(self, *, config_id=None, number=None, fail_on=None):
        self.calls: list[tuple] = []
        self.config_id = config_id
        self.number = number
        self.fail_on = fail_on

    def _maybe_fail(self, name):
        if self.fail_on == name:
            raise SetupStepError(f"{name} failed")

    def actions(self) -> SetupActions:
        async def find_config(name, auth_id):
            self.calls.append(("find_config", name, auth_id))
            return self.config_id

        async def create_config(name, plivo):
            self._maybe_fail("create_config")
            self.calls.append(("create_config", name))
            return 11

        async def update_config(config_id, plivo):
            self._maybe_fail("update_config")
            self.calls.append(("update_config", config_id, plivo.auth_token))

        async def find_number(config_id, address):
            self.calls.append(("find_number", config_id, address))
            return self.number

        async def create_number(config_id, plivo, label):
            self._maybe_fail("create_number")
            self.calls.append(("create_number", config_id, label))
            return 22

        async def create_calendar_tool(name, calendar):
            self._maybe_fail("create_calendar_tool")
            self.calls.append(("create_calendar_tool", name))
            return "tool-uuid"

        async def create_transfer_tool(name, phone, message):
            self._maybe_fail("create_transfer_tool")
            self.calls.append(("create_transfer_tool", name, phone, message))
            return "transfer-uuid"

        async def create_workflow(name, definition, settings):
            self._maybe_fail("create_workflow")
            self.calls.append(("create_workflow", name, definition, settings))
            return 33

        async def update_workflow(workflow_id, name, definition, settings):
            self.calls.append(("update_workflow", workflow_id, name, settings))

        async def attach_number(config_id, number_id, workflow_id):
            self._maybe_fail("attach_number")
            self.calls.append(("attach_number", config_id, number_id, workflow_id))

        async def link_number(config_id, number_id):
            self._maybe_fail("link_number")
            self.calls.append(("link_number", config_id, number_id))

        return SetupActions(
            find_config=find_config,
            create_config=create_config,
            update_config=update_config,
            find_number=find_number,
            create_number=create_number,
            create_calendar_tool=create_calendar_tool,
            create_transfer_tool=create_transfer_tool,
            create_workflow=create_workflow,
            update_workflow=update_workflow,
            attach_number=attach_number,
            link_number=link_number,
        )

    def names(self):
        return [c[0] for c in self.calls]


def _request(**kw):
    return SetupRequest(
        business=SmbBusiness("Glow Salon", "salon", "hi"),
        plivo=PlivoAccount("MA123", "token", "+918012345678"),
        **kw,
    )


@pytest.mark.asyncio
async def test_a_new_business_gets_config_number_agent_and_link():
    fake = Fake()
    result = await run_smb_setup(_request(), fake.actions())

    assert result.ok
    assert fake.names() == [
        "find_config",
        "create_config",
        "find_number",
        "create_number",
        "create_workflow",
        "attach_number",
        "link_number",
    ]
    assert (result.telephony_configuration_id, result.phone_number_id) == (11, 22)
    assert result.workflow_id == 33
    assert ("attach_number", 11, 22, 33) in fake.calls
    assert [s.key for s in result.steps] == [
        "telephony",
        "number",
        "agent",
        "attach",
        "link",
    ]
    assert all(s.ok for s in result.steps)


@pytest.mark.asyncio
async def test_nothing_is_left_to_do_in_the_plivo_console():
    result = await run_smb_setup(_request(), Fake().actions())

    assert result.ok
    assert not hasattr(result, "exotel_dashboard")


@pytest.mark.asyncio
async def test_the_number_is_linked_to_plivo_after_it_is_attached():
    fake = Fake()
    await run_smb_setup(_request(), fake.actions())

    assert fake.names().index("attach_number") < fake.names().index("link_number")
    assert ("link_number", 11, 22) in fake.calls


@pytest.mark.asyncio
async def test_a_failed_link_is_reported_and_the_rest_stays_done():
    fake = Fake(fail_on="link_number")
    result = await run_smb_setup(_request(), fake.actions())

    assert not result.ok
    assert [s.key for s in result.steps if s.ok] == [
        "telephony",
        "number",
        "agent",
        "attach",
    ]
    assert (
        result.steps[-1].key == "link"
        and "link_number failed" in result.steps[-1].message
    )


@pytest.mark.asyncio
async def test_running_again_updates_the_same_agent_and_creates_nothing_new():
    fake = Fake(
        config_id=11,
        number=ExistingNumber(
            id=22,
            inbound_workflow_id=33,
            inbound_workflow_name="Glow Salon - booking (inbound)",
        ),
    )
    result = await run_smb_setup(_request(), fake.actions())

    assert result.ok and result.workflow_id == 33
    assert fake.names() == [
        "find_config",
        "update_config",
        "find_number",
        "update_workflow",
        "link_number",
    ]


@pytest.mark.asyncio
async def test_a_hand_built_agent_on_the_number_is_never_overwritten():
    """A number already routed to a custom agent must not be silently replaced."""
    fake = Fake(
        config_id=11,
        number=ExistingNumber(
            id=22,
            inbound_workflow_id=99,
            inbound_workflow_name="My custom support agent",
        ),
    )
    result = await run_smb_setup(_request(), fake.actions())

    assert not result.ok
    assert result.steps[-1].key == "agent" and not result.steps[-1].ok
    assert "My custom support agent" in result.steps[-1].message
    assert "update_workflow" not in fake.names()


@pytest.mark.asyncio
async def test_corrected_credentials_replace_the_ones_from_a_failed_attempt():
    """The first try had a wrong token and stopped at the number; the retry must
    use the new token, not the stored one."""
    fake = Fake(config_id=11)
    request = SetupRequest(
        business=SmbBusiness("Glow Salon", "salon", "hi"),
        plivo=PlivoAccount("MA123", "the-fixed-token", "+918012345678"),
    )
    await run_smb_setup(request, fake.actions())

    assert ("update_config", 11, "the-fixed-token") in fake.calls
    assert "create_config" not in fake.names()


@pytest.mark.asyncio
async def test_a_known_number_without_an_agent_gets_one_attached():
    fake = Fake(config_id=11, number=ExistingNumber(id=22, inbound_workflow_id=None))
    result = await run_smb_setup(_request(), fake.actions())

    assert result.ok
    assert "create_number" not in fake.names()
    assert ("attach_number", 11, 22, 33) in fake.calls


@pytest.mark.asyncio
async def test_a_failing_step_stops_the_rest_and_reports_why():
    fake = Fake(fail_on="create_number")
    result = await run_smb_setup(_request(), fake.actions())

    assert not result.ok
    assert result.steps[-1].key == "number" and not result.steps[-1].ok
    assert "create_number failed" in result.steps[-1].message
    assert "create_workflow" not in fake.names()


@pytest.mark.asyncio
async def test_calendar_and_whatsapp_end_up_in_the_agent():
    fake = Fake()
    request = _request(
        calendar=CalendarAccount(api_key="k", event_type_id=5),
        whatsapp=WhatsAppConfirmation("1", "t", "booking"),
    )
    result = await run_smb_setup(request, fake.actions())

    assert result.ok
    assert ("create_calendar_tool", CALENDAR_TOOL_NAME) in fake.calls
    definition = next(c for c in fake.calls if c[0] == "create_workflow")[2]
    types = {n["type"] for n in definition["nodes"]}
    assert "whatsapp_followup" in types
    tool_nodes = [n for n in definition["nodes"] if n["data"].get("tool_uuids")]
    assert [n["data"]["tool_uuids"] for n in tool_nodes] == [["tool-uuid"]] * 2
    assert "Glow Salon" in result.whatsapp_template_text


@pytest.mark.asyncio
async def test_owner_phone_gives_the_opening_step_a_transfer_tool():
    fake = Fake()
    result = await run_smb_setup(_request(owner_phone="+919876543210"), fake.actions())

    assert result.ok
    tool_call = next(c for c in fake.calls if c[0] == "create_transfer_tool")
    assert tool_call[1:3] == ("Call the Owner", "+919876543210")
    assert tool_call[3]  # the line spoken before the transfer
    assert [s.key for s in result.steps][2] == "transfer"
    definition = next(c for c in fake.calls if c[0] == "create_workflow")[2]
    start = next(n for n in definition["nodes"] if n["type"] == "startCall")
    assert start["data"]["tool_uuids"] == ["transfer-uuid"]
    assert "speak to the owner" in start["data"]["prompt"]


@pytest.mark.asyncio
async def test_without_owner_phone_there_is_no_transfer():
    fake = Fake()
    result = await run_smb_setup(_request(), fake.actions())

    assert "create_transfer_tool" not in fake.names()
    definition = next(c for c in fake.calls if c[0] == "create_workflow")[2]
    start = next(n for n in definition["nodes"] if n["type"] == "startCall")
    assert (
        "tool_uuids" not in start["data"] and "transfer" not in start["data"]["prompt"]
    )
    assert "transfer" not in [s.key for s in result.steps]


@pytest.mark.asyncio
async def test_a_failed_transfer_tool_stops_before_the_agent():
    fake = Fake(fail_on="create_transfer_tool")
    result = await run_smb_setup(_request(owner_phone="+919876543210"), fake.actions())

    assert not result.ok
    assert result.steps[-1].key == "transfer" and not result.steps[-1].ok
    assert "create_workflow" not in fake.names()


@pytest.mark.asyncio
async def test_a_renamed_business_still_updates_its_own_generated_agent():
    fake = Fake(
        config_id=11,
        number=ExistingNumber(
            id=22,
            inbound_workflow_id=33,
            inbound_workflow_name="Old Name - booking (inbound)",
            generated=True,
        ),
    )
    result = await run_smb_setup(_request(), fake.actions())

    assert result.ok and result.workflow_id == 33
    renamed = next(c for c in fake.calls if c[0] == "update_workflow")
    assert renamed[2] == "Glow Salon - booking (inbound)"
    assert "create_workflow" not in fake.names()


@pytest.mark.asyncio
async def test_a_hand_built_agent_is_still_refused_even_with_a_similar_name():
    fake = Fake(
        config_id=11,
        number=ExistingNumber(
            id=22, inbound_workflow_id=33, inbound_workflow_name="Glow Salon agent"
        ),
    )
    result = await run_smb_setup(_request(), fake.actions())

    assert not result.ok and result.steps[-1].key == "agent"
    assert "update_workflow" not in fake.names()
