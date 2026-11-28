"""One-shot setup of a small business on Ringent-managed models.

Given a business's Plivo account and number, this puts everything in place so
the number answers calls: the telephony configuration, the number, a ready-made
booking agent (optionally with a Cal.com calendar and a WhatsApp confirmation)
and the link between the number and the agent.

The steps themselves are done by existing handlers, passed in as ``SetupActions``
so every check they already make (organization scoping, number ownership,
inbound-routing conflicts) still applies and this module stays testable. Running
it again for the same number updates the same agent instead of creating another.

One thing cannot be done from here and is returned as an instruction: the
approval of the WhatsApp message template by Meta.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

from api.services.onboarding.smb_agent import settings_dict
from api.services.workflow_generator.smb_template import (
    CalendarBooking,
    CrmTools,
    OwnerTransfer,
    SmbBusiness,
    WhatsAppConfirmation,
    booking_wait_message,
    build_smb_workflow,
    suggested_template_text,
    transfer_message,
)


class SetupStepError(Exception):
    """A step failed; the message is safe to show to the user."""


@dataclass
class PlivoAccount:
    auth_id: str
    auth_token: str
    phone_number: str
    country_code: str = "IN"


@dataclass
class CalendarAccount:
    api_key: str
    event_type_id: int
    timezone: str = "Asia/Kolkata"
    fallback_email: str = ""


@dataclass
class SetupRequest:
    business: SmbBusiness
    plivo: PlivoAccount
    calendar: CalendarAccount | None = None
    whatsapp: WhatsAppConfirmation | None = None
    owner_email: str = ""
    # Callers who ask for the owner are put through to this number.
    owner_phone: str = ""
    # Optional tuning; None leaves the agent's current value (or the default).
    max_call_minutes: int | None = None
    reply_speed: str | None = None
    voice: str | None = None  # a managed voice the owner picked; None keeps the default
    # Save callers, messages and (with no calendar) bookings in Ringent's CRM.
    use_crm: bool = False


@dataclass
class ExistingNumber:
    id: int
    inbound_workflow_id: int | None
    # Name of the workflow currently on inbound_workflow_id, if any. Used to
    # tell a hand-built agent from one this flow generated, so a re-run never
    # silently overwrites a business's own custom agent.
    inbound_workflow_name: str | None = None
    # True when the agent carries the settings Quick setup saves (``smb_settings``),
    # so it is recognised even after the business was renamed.
    generated: bool = False


@dataclass
class SetupActions:
    """What the setup needs done. Each action raises ``SetupStepError``."""

    # (name, auth_id). The Plivo Auth ID decides, so a renamed business still
    # finds its configuration; the name is only the fallback.
    find_config: Callable[[str, str], Awaitable[int | None]]
    create_config: Callable[[str, PlivoAccount], Awaitable[int]]
    # Called when the configuration already exists, so credentials corrected after
    # a failed attempt replace the old ones instead of being ignored.
    update_config: Callable[[int, PlivoAccount], Awaitable[None]]
    find_number: Callable[[int, str], Awaitable[ExistingNumber | None]]
    create_number: Callable[[int, PlivoAccount, str], Awaitable[int]]
    create_calendar_tool: Callable[[str, CalendarAccount], Awaitable[str]]
    # (tool name, owner phone, line spoken before the transfer) -> tool uuid
    create_transfer_tool: Callable[[str, str, str], Awaitable[str]]
    # The last argument is the saved ``smb_settings`` (see smb_agent), stored with
    # the agent so it can be edited later without running Quick setup again.
    create_workflow: Callable[[str, dict, dict], Awaitable[int]]
    update_workflow: Callable[[int, str, dict, dict], Awaitable[None]]
    attach_number: Callable[[int, int, int], Awaitable[None]]
    # (config id, number id): point the number at the Plivo Application that
    # carries our answer URL, so nothing is left to do in the Plivo console.
    link_number: Callable[[int, int], Awaitable[None]]
    # (tool name, line said before a booking) -> uuid of the organization's Business
    # CRM tool, made once and reused. Needed only when the owner asks for the CRM.
    create_crm_tool: Callable[[str, str], Awaitable[str]] | None = None


@dataclass
class StepResult:
    key: str
    title: str
    ok: bool
    message: str = ""


@dataclass
class SetupResult:
    ok: bool
    steps: list[StepResult] = field(default_factory=list)
    workflow_id: int | None = None
    telephony_configuration_id: int | None = None
    phone_number_id: int | None = None
    whatsapp_template_text: str | None = None


# Fixed and short: the agent's function names are built from it, and models cap
# a function name at 64 characters.
CALENDAR_TOOL_NAME = "Booking Calendar"
TRANSFER_TOOL_NAME = "Call the Owner"
CRM_TOOL_NAME = "Business CRM"
# What a Quick setup agent may do when no business template says otherwise.
DEFAULT_CRM_OPERATIONS = (
    "find_customer",
    "create_lead",
    "check_availability",
    "book_appointment",
    "create_follow_up",
)


async def run_smb_setup(request: SetupRequest, actions: SetupActions) -> SetupResult:
    result = SetupResult(ok=False)
    business = request.business

    def done(key: str, title: str, message: str = "") -> None:
        result.steps.append(StepResult(key, title, True, message))

    def failed(key: str, title: str, error: SetupStepError) -> SetupResult:
        result.steps.append(StepResult(key, title, False, str(error)))
        return result

    # 1. Telephony configuration (credentials are validated when the number is added).
    config_name = f"Plivo - {business.business_name}"[:64]
    title = "Plivo account saved"
    try:
        config_id = await actions.find_config(config_name, request.plivo.auth_id)
        reused = config_id is not None
        if config_id is None:
            config_id = await actions.create_config(config_name, request.plivo)
        else:
            await actions.update_config(config_id, request.plivo)
    except SetupStepError as e:
        return failed("telephony", title, e)
    result.telephony_configuration_id = config_id
    done("telephony", title, "Already saved, details refreshed." if reused else "")

    # 2. The number (the provider checks the account really owns it).
    title = "Phone number added"
    try:
        number = await actions.find_number(config_id, request.plivo.phone_number)
        if number is None:
            number_id = await actions.create_number(
                config_id, request.plivo, business.business_name
            )
            number = ExistingNumber(id=number_id, inbound_workflow_id=None)
            message = ""
        else:
            message = "Already added, reused."
    except SetupStepError as e:
        return failed("number", title, e)
    result.phone_number_id = number.id
    done("number", title, message)

    # 3. Calendar tool (optional).
    calendar: CalendarBooking | None = None
    if request.calendar:
        title = "Calendar connected"
        try:
            tool_uuid = await actions.create_calendar_tool(
                CALENDAR_TOOL_NAME, request.calendar
            )
        except SetupStepError as e:
            return failed("calendar", title, e)
        calendar = CalendarBooking(tool_uuid=tool_uuid, tool_name=CALENDAR_TOOL_NAME)
        done("calendar", title)

    # 3b. Transfer to the owner (optional).
    transfer: OwnerTransfer | None = None
    if request.owner_phone:
        title = "Owner phone ready"
        try:
            transfer = OwnerTransfer(
                tool_uuid=await actions.create_transfer_tool(
                    TRANSFER_TOOL_NAME,
                    request.owner_phone,
                    transfer_message(business.language),
                )
            )
        except SetupStepError as e:
            return failed("transfer", title, e)
        done("transfer", title)

    # 3c. The business's own CRM (optional).
    crm: CrmTools | None = None
    if request.use_crm:
        title = "CRM connected to the agent"
        try:
            if actions.create_crm_tool is None:
                raise SetupStepError("The CRM cannot be connected from here.")
            crm = CrmTools(
                tool_uuid=await actions.create_crm_tool(
                    CRM_TOOL_NAME, booking_wait_message(business.language)
                ),
                tool_name=CRM_TOOL_NAME,
            )
        except SetupStepError as e:
            return failed("crm", title, e)
        done("crm", title)

    settings = settings_dict(
        business,
        owner_email=request.owner_email,
        owner_phone=request.owner_phone,
        max_call_minutes=request.max_call_minutes,
        reply_speed=request.reply_speed,
        voice=request.voice,
        calendar_tool_uuid=calendar.tool_uuid if calendar else "",
        transfer_tool_uuid=transfer.tool_uuid if transfer else "",
        crm_tool_uuid=crm.tool_uuid if crm else "",
    )

    # 4. The agent: update the one already on this number, else create it.
    built = build_smb_workflow(
        business,
        calendar=calendar,
        whatsapp=request.whatsapp,
        owner_email=request.owner_email,
        transfer=transfer,
        crm=crm,
    )
    title = "Agent ready"
    try:
        if number.inbound_workflow_id is not None:
            # An agent this flow generated carries its saved settings (or, if it
            # was made before they were saved, is named like `built["name"]`).
            # Anything else is a hand-built agent the business already has on
            # this number, and quick setup must not silently replace it.
            if not number.generated and number.inbound_workflow_name != built["name"]:
                return failed(
                    "agent",
                    title,
                    SetupStepError(
                        f"This number is already connected to the agent "
                        f'"{number.inbound_workflow_name}". Quick setup will not '
                        "replace an existing agent — disconnect it from this "
                        "number first, or use a different number."
                    ),
                )
            workflow_id = number.inbound_workflow_id
            await actions.update_workflow(
                workflow_id, built["name"], built["workflow_definition"], settings
            )
            message = "Updated the agent already on this number."
        else:
            workflow_id = await actions.create_workflow(
                built["name"], built["workflow_definition"], settings
            )
            message = ""
    except SetupStepError as e:
        return failed("agent", title, e)
    result.workflow_id = workflow_id
    done("agent", title, message)

    # 5. Send the number's calls to the agent.
    title = "Number connected to the agent"
    try:
        if number.inbound_workflow_id != workflow_id:
            await actions.attach_number(config_id, number.id, workflow_id)
    except SetupStepError as e:
        return failed("attach", title, e)
    done("attach", title)

    # 6. Point the number at Plivo's application (every run: it is idempotent and
    # repairs a number that was moved to another application in the Plivo console).
    title = "Number linked in Plivo"
    try:
        await actions.link_number(config_id, number.id)
    except SetupStepError as e:
        return failed("link", title, e)
    done("link", title)

    if request.whatsapp:
        result.whatsapp_template_text = suggested_template_text(business)
    result.ok = True
    return result
