"""One-call setup for a small business on Ringent-managed models.

``POST /onboarding/smb-setup`` takes the business's details and Plivo account
and does what is otherwise a dozen steps across the Telephony, Tools and Agents
pages. The work is done by the existing handlers, so their checks all apply; see
``api.services.onboarding.smb_setup`` for the sequence.
"""

from __future__ import annotations

import copy
import re
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from loguru import logger
from pydantic import BaseModel, Field, field_validator, model_validator

from api.db import db_client
from api.db.models import UserModel
from api.enums import WebhookCredentialType
from api.routes import credentials as credential_routes
from api.routes import organization as organization_routes
from api.routes import tool as tool_routes
from api.routes import workflow as workflow_routes
from api.schemas.ai_model_configuration import (
    MANAGED_DEFAULT_MALE_VOICE,
    MANAGED_DEFAULT_VOICE,
    OrganizationAIModelConfigurationV2,
)
from api.schemas.onboarding_profile import BusinessType, ProfileResponse, ProfileUpdate
from api.schemas.telephony_config import (
    TelephonyConfigurationCreateRequest,
    TelephonyConfigurationUpdateRequest,
)
from api.schemas.telephony_phone_number import (
    PhoneNumberCreateRequest,
    PhoneNumberUpdateRequest,
)
from api.schemas.tool import CreateToolRequest, UpdateToolRequest
from api.services.auth.depends import get_user
from api.services.auth.permissions import Permission as P
from api.services.auth.permissions import check_permission, get_role, permissions_for
from api.services.configuration.ai_model_configuration import (
    WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY,
    get_resolved_ai_model_configuration,
)
from api.services.configuration.managed import default_managed_configuration
from api.services.configuration.options.sarvam import SARVAM_V3_VOICES
from api.services.crm import templates as crm_templates
from api.services.knowledge_base_text import MAX_KB_CHARS
from api.services.onboarding import checklist as checklist_service
from api.services.onboarding import health as health_service
from api.services.onboarding import preflight as preflight_service
from api.services.onboarding import profile as profile_service
from api.services.onboarding.baseline import (
    CALL_MINUTES,
    REPLY_SPEED,
    apply_baseline,
    call_minutes_of,
    reply_speed_of,
)
from api.services.onboarding.smb_agent import (
    SETTINGS_KEY,
    read_settings,
    settings_dict,
    whatsapp_from_definition,
)
from api.services.onboarding.smb_setup import (
    CALENDAR_TOOL_NAME,
    CRM_TOOL_NAME,
    DEFAULT_CRM_OPERATIONS,
    TRANSFER_TOOL_NAME,
    CalendarAccount,
    ExistingNumber,
    PlivoAccount,
    SetupActions,
    SetupRequest,
    SetupStepError,
    run_smb_setup,
)
from api.services.security import audit
from api.services.telephony.factory import get_telephony_provider_by_id
from api.services.telephony.inbound_routing import canonical_address
from api.services.telephony.providers.plivo.config import PlivoConfigurationRequest
from api.services.workflow_generator.smb_languages import VOICE_LANGUAGE
from api.services.workflow_generator.smb_template import (
    MAX_FAQ_TOTAL,
    BusinessHours,
    CalendarBooking,
    CrmTools,
    Faq,
    OwnerTransfer,
    SmbBusiness,
    WhatsAppConfirmation,
    booking_wait_message,
    build_smb_workflow,
    confirmed_facts_block,
    transfer_message,
)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])

LanguageCode = Literal["hi", "hinglish", "en", "mr", "ta", "te", "bn", "kn"]

MAX_AGENTS_SCANNED = 50


class PlivoIn(BaseModel):
    auth_id: str = Field(min_length=1, max_length=128)
    auth_token: str = Field(min_length=1, max_length=256)
    phone_number: str = Field(
        min_length=3, max_length=32, description="Your Plivo number, with country code"
    )
    country_code: str = Field(default="IN", min_length=2, max_length=2)


class CalendarIn(BaseModel):
    api_key: str = Field(min_length=1, max_length=256, description="Cal.com API key")
    event_type_id: int = Field(gt=0)
    timezone: str = "Asia/Kolkata"
    fallback_email: str = Field(default="", max_length=320)


class WhatsAppIn(BaseModel):
    phone_number_id: str = Field(min_length=1, max_length=64)
    access_token: str = Field(min_length=1, max_length=1024)
    template_name: str = Field(min_length=1, max_length=128)
    template_language: str = Field(default="", max_length=16)


class HoursIn(BaseModel):
    days: list[int] = Field(min_length=1, max_length=7, description="0 = Monday")
    open_time: str = "10:00"
    close_time: str = "19:00"
    closed_dates: list[str] = Field(default_factory=list, max_length=60)
    timezone: str = "Asia/Kolkata"

    @model_validator(mode="after")
    def _valid_hours(self) -> "HoursIn":
        BusinessHours(**self.model_dump())  # raises ValueError -> 422
        return self


class FaqIn(BaseModel):
    question: str = Field(min_length=1, max_length=200)
    answer: str = Field(min_length=1, max_length=600)


# Room for a real business's rules (the gym sample is about 6500 characters). It sits in
# every request's system prompt, which the provider's prompt cache serves cheaply.
MAX_DETAILS = MAX_KB_CHARS


class AgentSettings(BaseModel):
    """What the owner can say about the ready-made agent (set up and edited)."""

    business_name: str = Field(min_length=1, max_length=120)
    business_type: BusinessType = "other"
    language: LanguageCode = "hi"
    agent_gender: Literal["female", "male"] = "female"
    agent_name: str = Field(default="", max_length=60)
    details: str = Field(default="", max_length=MAX_DETAILS)
    # Saved knowledge-base documents the agent may look things up in.
    document_uuids: list[str] = Field(default_factory=list, max_length=20)
    # The owner's answers when the check found two values for a fact.
    confirmed_facts: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=20
    )
    hours: Optional[HoursIn] = None
    faqs: list[FaqIn] = Field(
        default_factory=list,
        max_length=30,
        description="Questions callers ask and the answers to give.",
    )
    owner_email: str = Field(
        default="",
        max_length=320,
        description="Email every booked call and left message to this address (optional).",
    )
    owner_phone: str = Field(
        default="",
        max_length=32,
        description="Callers who ask for the owner are put through to this number (optional).",
    )
    max_call_minutes: Optional[int] = Field(
        default=None,
        description=f"Longest a call may last, one of {CALL_MINUTES}. Empty keeps the current value.",
    )
    reply_speed: Optional[Literal["fast", "normal", "patient"]] = Field(
        default=None,
        description="How long the agent waits after the caller stops talking. Empty keeps the current value.",
    )
    voice: Optional[str] = Field(
        default=None,
        description="The voice the agent speaks with (Ringent-managed voices only). Empty keeps the default for its gender.",
    )
    use_crm: bool = Field(
        default=False,
        description="Save callers as enquiries and their messages as tasks in Ringent's CRM, and book from staff shifts when no calendar is connected.",
    )

    @field_validator("voice")
    @classmethod
    def _known_voice(cls, v: Optional[str]) -> Optional[str]:
        if v and v not in SARVAM_V3_VOICES:
            raise ValueError("voice is not one of the available voices")
        return v or None

    @field_validator("max_call_minutes")
    @classmethod
    def _call_length(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v not in CALL_MINUTES:
            raise ValueError(f"max_call_minutes must be one of {CALL_MINUTES}")
        return v

    @field_validator("owner_phone")
    @classmethod
    def _phone_shape(cls, v: str) -> str:
        digits = re.sub(r"[\s\-()]", "", v)
        if re.fullmatch(r"[6-9]\d{9}", digits):
            digits = "+91" + digits  # a bare Indian mobile number
        if digits and not re.fullmatch(r"\+\d{8,15}", digits):
            raise ValueError(
                "owner_phone must be a phone number with country code, "
                "like +919876543210"
            )
        return digits

    @field_validator("owner_email")
    @classmethod
    def _email_shape(cls, v: str) -> str:
        v = v.strip()
        if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("owner_email is not a valid email address")
        return v

    @field_validator("business_name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("business_name is required")
        return v

    @model_validator(mode="after")
    def _faqs_fit(self) -> "AgentSettings":
        for f in self.faqs:
            if not f.question.strip() or not f.answer.strip():
                raise ValueError("each FAQ needs a question and an answer")
        total = sum(len(f.question) + len(f.answer) for f in self.faqs)
        if total > MAX_FAQ_TOTAL:
            raise ValueError(f"the FAQs can be {MAX_FAQ_TOTAL} characters in all")
        self.to_business()  # whatever the template rejects is a 422, not a crash
        return self

    def to_business(self) -> SmbBusiness:
        return SmbBusiness(
            business_name=self.business_name,
            business_type=self.business_type,
            language=self.language,
            agent_name=self.agent_name,
            agent_gender=self.agent_gender,
            details=self.details,
            hours=BusinessHours(**self.hours.model_dump()) if self.hours else None,
            faqs=tuple(Faq(**f.model_dump()) for f in self.faqs),
            document_uuids=tuple(self.document_uuids),
            confirmed_facts=tuple(self.confirmed_facts),
        )


class SmbSetupRequest(AgentSettings):
    plivo: PlivoIn
    calendar: Optional[CalendarIn] = None
    whatsapp: Optional[WhatsAppIn] = None


class SetupStepOut(BaseModel):
    key: str
    title: str
    ok: bool
    message: str = ""


class SmbSetupResponse(BaseModel):
    ok: bool
    steps: list[SetupStepOut]
    workflow_id: Optional[int] = None
    telephony_configuration_id: Optional[int] = None
    phone_number_id: Optional[int] = None
    whatsapp_template_text: Optional[str] = None


def _detail(error: HTTPException) -> str:
    detail = error.detail
    return detail if isinstance(detail, str) else str(detail)


async def _call(coro) -> Any:
    """Run an existing handler, turning its HTTP error into a step error."""
    try:
        return await coro
    except HTTPException as e:
        raise SetupStepError(_detail(e)) from e
    except SetupStepError:
        raise
    except Exception as e:  # a handler bug must not leak internals to the client
        raise SetupStepError("This step failed unexpectedly. Please try again.") from e


def _voice_for_gender(voice: str, gender: str) -> str:
    """Swap between the two default voices to match the agent. A voice the owner
    picked themselves is never touched."""
    if gender == "male" and voice == MANAGED_DEFAULT_VOICE:
        return MANAGED_DEFAULT_MALE_VOICE
    if gender == "female" and voice == MANAGED_DEFAULT_MALE_VOICE:
        return MANAGED_DEFAULT_VOICE
    return voice


async def _voice_language_override(
    org_id: int,
    language: str,
    existing: dict | None,
    gender: str = "female",
    voice: str | None = None,
) -> tuple[bool, dict | None]:
    """What the agent's voice and transcriber should speak, for Ringent-managed models.

    Returns ``(managed, override)``. ``managed`` is False when the organization
    uses its own keys: its model settings are left alone. Otherwise ``override``
    is the workflow-level managed configuration in the agent's language, or
    ``None`` when the organization's own setting already speaks it and the agent
    has no override of its own.
    """
    code = VOICE_LANGUAGE[language]
    resolved = await get_resolved_ai_model_configuration(organization_id=org_id)
    organization = resolved.organization_configuration
    if organization is not None:
        if organization.mode != "managed" or organization.managed is None:
            return False, None
        managed = organization.managed
    elif resolved.source == "managed_default":
        managed = default_managed_configuration()
    else:
        return False, None
    # Keep the voice, model and speed the owner already chose for this agent.
    has_override = bool(
        existing and existing.get("mode") == "managed" and existing.get("managed")
    )
    if has_override:
        managed = managed.model_validate(existing["managed"])
    # A voice the owner picked wins; otherwise the default that fits the gender.
    voice = voice or _voice_for_gender(managed.voice, gender)
    if not has_override and managed.language == code and voice == managed.voice:
        return True, None  # the organization already speaks it, in a fitting voice
    override = OrganizationAIModelConfigurationV2(
        mode="managed",
        managed=managed.model_copy(update={"language": code, "voice": voice}),
    )
    return True, override.model_dump(mode="json", exclude_none=True)


def _actions(user: UserModel) -> SetupActions:
    org_id = user.selected_organization_id

    async def find_config(name: str, auth_id: str) -> int | None:
        rows = [
            r
            for r in await db_client.list_telephony_configurations(org_id)
            if r.provider == "plivo"
        ]
        # The account decides, not the business name (which can be renamed).
        for row in rows:
            if (row.credentials or {}).get("auth_id") == auth_id:
                return row.id
        for row in rows:
            if row.name == name:
                return row.id
        return None

    def plivo_config(plivo: PlivoAccount) -> PlivoConfigurationRequest:
        try:
            return PlivoConfigurationRequest(
                auth_id=plivo.auth_id, auth_token=plivo.auth_token
            )
        except ValueError as e:
            raise SetupStepError(str(e)) from e

    def bad_plivo_details(e: SetupStepError) -> SetupStepError | None:
        # Plivo answers a wrong Auth ID or token with HTTP 401 when the
        # application is created, and the account lookup repeats it.
        if "HTTP 401" in str(e) or "Plivo API 401" in str(e):
            return SetupStepError(
                "Plivo did not accept these details. Check the Auth ID and Auth "
                "Token (Plivo console, Overview page)."
            )
        return None

    async def update_config(config_id: int, plivo: PlivoAccount) -> None:
        body = TelephonyConfigurationUpdateRequest(config=plivo_config(plivo))
        try:
            await _call(
                organization_routes.update_telephony_configuration(
                    config_id, body, user
                )
            )
        except SetupStepError as e:
            raise bad_plivo_details(e) or e

    async def create_config(name: str, plivo: PlivoAccount) -> int:
        rows = await db_client.list_telephony_configurations(org_id)
        has_default = any(r.is_default_outbound for r in rows)
        body = TelephonyConfigurationCreateRequest(
            name=name, is_default_outbound=not has_default, config=plivo_config(plivo)
        )
        try:
            detail = await _call(
                organization_routes.create_telephony_configuration(body, user)
            )
        except SetupStepError as e:
            raise bad_plivo_details(e) or e
        return detail.id

    async def find_number(config_id: int, address: str) -> ExistingNumber | None:
        try:
            wanted = canonical_address(address, "IN")
        except ValueError as e:
            raise SetupStepError(str(e)) from e
        for row in await db_client.list_phone_numbers_for_config(config_id):
            if row.address_normalized == wanted:
                workflow_name = None
                generated = False
                if row.inbound_workflow_id is not None:
                    existing_workflow = await db_client.get_workflow(
                        row.inbound_workflow_id, organization_id=org_id
                    )
                    if existing_workflow and existing_workflow.status == "archived":
                        # A deleted agent is gone: setup must build a new one and
                        # connect the number to it, not update the deleted one.
                        return ExistingNumber(row.id, None, None, False)
                    workflow_name = (
                        existing_workflow.name if existing_workflow else None
                    )
                    generated = bool(
                        existing_workflow
                        and read_settings(existing_workflow.workflow_configurations)
                    )
                return ExistingNumber(
                    row.id, row.inbound_workflow_id, workflow_name, generated
                )
        return None

    async def create_number(config_id: int, plivo: PlivoAccount, label: str) -> int:
        body = PhoneNumberCreateRequest(
            address=plivo.phone_number,
            country_code=plivo.country_code,
            label=label[:64],
        )
        try:
            row = await _call(
                organization_routes.create_phone_number(config_id, body, user)
            )
        except SetupStepError as e:
            raise bad_plivo_details(e) or e
        return row.id

    async def create_calendar_tool(name: str, calendar: CalendarAccount) -> str:
        existing = await db_client.get_tools_for_organization(
            org_id, status="active", category="calendar"
        )
        current = next((t for t in existing if t.name == name), None)
        old_config = ((current.definition or {}).get("config") or {}) if current else {}

        # Re-running with a new key must replace the saved one, not keep the old.
        credential_uuid = old_config.get("credential_uuid")
        token = {"token": calendar.api_key}
        if credential_uuid:
            try:
                await _call(
                    credential_routes.update_credential(
                        credential_uuid,
                        credential_routes.UpdateCredentialRequest(
                            credential_type=WebhookCredentialType.BEARER_TOKEN,
                            credential_data=token,
                        ),
                        user,
                    )
                )
            except SetupStepError:
                credential_uuid = None  # deleted by hand: make a new one below
        if not credential_uuid:
            created = await _call(
                credential_routes.create_credential(
                    credential_routes.CreateCredentialRequest(
                        name=f"{name} (Cal.com key)",
                        credential_type=WebhookCredentialType.BEARER_TOKEN,
                        credential_data=token,
                    ),
                    user,
                )
            )
            credential_uuid = created.uuid
        config: dict[str, Any] = {
            **old_config,
            "provider": "cal_com",
            "credential_uuid": credential_uuid,
            "event_type_id": calendar.event_type_id,
            "timezone": calendar.timezone,
        }
        if calendar.fallback_email.strip():
            config["fallback_email"] = calendar.fallback_email.strip()
        else:
            config.pop("fallback_email", None)
        definition = {"schema_version": 1, "type": "calendar", "config": config}
        try:
            if current:
                body = UpdateToolRequest(definition=definition)
            else:
                body = CreateToolRequest(
                    name=name,
                    description="a booking",
                    category="calendar",
                    definition=definition,
                )
        except ValueError as e:
            raise SetupStepError(str(e)) from e
        if current:
            await _call(tool_routes.update_tool(current.tool_uuid, body, user))
            return current.tool_uuid
        tool = await _call(tool_routes.create_tool(body, user))
        return tool.tool_uuid

    async def create_transfer_tool(name: str, phone: str, message: str) -> str:
        existing = await db_client.get_tools_for_organization(
            org_id, status="active", category="transfer_call"
        )
        current = next((t for t in existing if t.name == name), None)
        config: dict[str, Any] = {
            **(((current.definition or {}).get("config") or {}) if current else {}),
            "destination_source": "static",
            "destination": phone,
            "messageType": "custom",
            "customMessage": message,
        }
        definition = {"schema_version": 1, "type": "transfer_call", "config": config}
        try:
            if current:
                body = UpdateToolRequest(definition=definition)
            else:
                body = CreateToolRequest(
                    name=name,
                    description=(
                        "Put the caller through to the owner by phone. Use it only "
                        "when the caller asks for the owner, the manager or a real "
                        "person. It fails when nobody answers."
                    ),
                    category="transfer_call",
                    definition=definition,
                )
        except ValueError as e:
            raise SetupStepError(str(e)) from e
        if current:
            await _call(tool_routes.update_tool(current.tool_uuid, body, user))
            return current.tool_uuid
        tool = await _call(tool_routes.create_tool(body, user))
        return tool.tool_uuid

    async def create_crm_tool(name: str, wait_message: str = "") -> str:
        """The organization's Business CRM tool, reused when it exists. Its operations
        come from the installed business template, else a booking set. The line said
        before a booking follows the agent's language."""
        existing = await db_client.get_tools_for_organization(
            org_id, status="active", category="crm"
        )
        current = next((t for t in existing if t.name == name), None)
        if current:
            config = dict(((current.definition or {}).get("config") or {}))
            if wait_message and config.get("wait_message") != wait_message:
                config["wait_message"] = wait_message
                try:
                    body = UpdateToolRequest(
                        definition={
                            "schema_version": 1,
                            "type": "crm",
                            "config": config,
                        }
                    )
                except ValueError as e:
                    raise SetupStepError(str(e)) from e
                await _call(tool_routes.update_tool(current.tool_uuid, body, user))
            return current.tool_uuid
        operations: list[str] = []
        kind = "appointment"
        for installation in await db_client.org_template_installations(org_id):
            template = crm_templates.manifest(installation.template_key)
            if template:
                operations += [
                    o for o in template.agent_operations if o not in operations
                ]
                kind = (
                    template.appointment_kinds[0]
                    if template.appointment_kinds
                    else kind
                )
        definition = {
            "schema_version": 1,
            "type": "crm",
            "config": {
                "operations": operations or list(DEFAULT_CRM_OPERATIONS),
                "appointment_kind": kind,
                **({"wait_message": wait_message} if wait_message else {}),
            },
        }
        try:
            body = CreateToolRequest(
                name=name,
                description="This business's own customer records, bookings and follow-ups.",
                category="crm",
                definition=definition,
            )
        except ValueError as e:
            raise SetupStepError(str(e)) from e
        tool = await _call(tool_routes.create_tool(body, user))
        return tool.tool_uuid

    async def update_workflow(
        workflow_id: int, name: str, definition: dict, settings: dict
    ) -> None:
        # The follow-up mails and the WhatsApp confirmation are keyed on these call
        # outcomes, so the agent must list them. The rest of the settings stay.
        existing = await db_client.get_workflow(workflow_id, organization_id=org_id)
        configurations = apply_baseline(
            (existing.workflow_configurations if existing else None),
            settings,
        )
        configurations[SETTINGS_KEY] = settings
        # The voice and the transcriber follow the agent's language.
        managed, override = await _voice_language_override(
            org_id,
            settings["language"],
            configurations.get(WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY),
            settings.get("agent_gender", "female"),
            settings.get("voice"),
        )
        if override:
            configurations[WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY] = override
        elif managed:
            configurations.pop(WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY, None)
        body = workflow_routes.UpdateWorkflowRequest(
            name=name,
            workflow_definition=definition,
            workflow_configurations=configurations,
        )
        await _call(workflow_routes.update_workflow(workflow_id, body, user))
        await _call(workflow_routes.publish_workflow(workflow_id, user))

    async def create_workflow(name: str, definition: dict, settings: dict) -> int:
        body = workflow_routes.CreateWorkflowRequest(
            name=name, workflow_definition=definition
        )
        created = await _call(workflow_routes.create_workflow(body, user))
        await update_workflow(created["id"], name, definition, settings)
        return created["id"]

    async def attach_number(config_id: int, number_id: int, workflow_id: int) -> None:
        body = PhoneNumberUpdateRequest(inbound_workflow_id=workflow_id)
        await _call(
            organization_routes.update_phone_number(config_id, number_id, body, user)
        )

    async def link_number(config_id: int, number_id: int) -> None:
        number = next(
            (
                n
                for n in await db_client.list_phone_numbers_for_config(config_id)
                if n.id == number_id
            ),
            None,
        )
        if number is None:
            raise SetupStepError("The number could not be found. Please try again.")
        try:
            provider = await get_telephony_provider_by_id(config_id, org_id)
            result = await provider.link_number(number.address)
        except Exception as e:
            raise SetupStepError(f"Plivo could not link the number: {e}") from e
        if not result.ok:
            raise SetupStepError(
                f"Plivo could not link the number to Ringent. {result.message}"
            )

    return SetupActions(
        find_config=find_config,
        create_config=create_config,
        update_config=update_config,
        find_number=find_number,
        create_number=create_number,
        create_calendar_tool=create_calendar_tool,
        create_transfer_tool=create_transfer_tool,
        create_crm_tool=create_crm_tool,
        create_workflow=create_workflow,
        update_workflow=update_workflow,
        attach_number=attach_number,
        link_number=link_number,
    )


@router.post("/smb-setup", response_model=SmbSetupResponse)
async def smb_setup(
    request: SmbSetupRequest, user: UserModel = Depends(get_user)
) -> SmbSetupResponse:
    """Set up a number, an agent and its models in one call.

    A step that fails is reported in ``steps`` with a message and the rest are
    not attempted; running it again continues from where it stopped.
    """
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    # The handlers it reuses are called directly, so their route guards do not
    # run: require every permission the whole sequence needs, here.
    needed = [P.TELEPHONY_MANAGE, P.AGENTS_EDIT]
    if request.calendar or request.owner_phone or request.use_crm:
        needed.append(P.TOOLS_MANAGE)
    for permission in needed:
        await check_permission(user, permission)

    await _check_documents(user.selected_organization_id, request.document_uuids)
    business = request.to_business()
    business.calculator_tool_uuid = await _calculator_tool_uuid(user)
    whatsapp = (
        WhatsAppConfirmation(**request.whatsapp.model_dump())
        if request.whatsapp
        else None
    )
    result = await run_smb_setup(
        SetupRequest(
            business=business,
            plivo=PlivoAccount(**request.plivo.model_dump()),
            calendar=CalendarAccount(**request.calendar.model_dump())
            if request.calendar
            else None,
            whatsapp=whatsapp,
            owner_email=request.owner_email,
            owner_phone=request.owner_phone,
            max_call_minutes=request.max_call_minutes,
            reply_speed=request.reply_speed,
            voice=request.voice,
            use_crm=request.use_crm,
        ),
        _actions(user),
    )
    return SmbSetupResponse(
        ok=result.ok,
        steps=[SetupStepOut(**vars(s)) for s in result.steps],
        workflow_id=result.workflow_id,
        telephony_configuration_id=result.telephony_configuration_id,
        phone_number_id=result.phone_number_id,
        whatsapp_template_text=result.whatsapp_template_text,
    )


class ChecklistItem(BaseModel):
    key: str
    title: str
    hint: str
    href: str
    done: bool
    required: bool


class ChecklistOut(BaseModel):
    items: list[ChecklistItem]
    done: int
    total: int
    required_done: int
    required_total: int
    ready: bool  # every required step is done
    complete: bool  # nothing is left, optional steps included
    percent: int = 0


@router.get("/checklist", response_model=ChecklistOut)
async def get_checklist(user: UserModel = Depends(get_user)) -> ChecklistOut:
    """What the owner still has to do before real callers (for the Overview)."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    facts = await checklist_service.gather_facts(user.selected_organization_id)
    return ChecklistOut(**checklist_service.build_checklist(facts))


@router.get("/preflight/{workflow_id}")
async def get_preflight(workflow_id: int, user: UserModel = Depends(get_user)) -> dict:
    """What would stop this agent from taking real calls, before it is published."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    result = await preflight_service.run(user.selected_organization_id, workflow_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return result


class HealthProblem(BaseModel):
    key: str
    message: str
    href: str


class HealthOut(BaseModel):
    ok: bool
    problems: list[HealthProblem]


@router.get("/health", response_model=HealthOut)
async def get_health(user: UserModel = Depends(get_user)) -> HealthOut:
    """What would stop callers from reaching the agent right now (for the Overview)."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    problems = health_service.evaluate(
        await health_service.gather(user.selected_organization_id)
    )
    return HealthOut(ok=not problems, problems=[HealthProblem(**p) for p in problems])


CALCULATOR_TOOL_NAME = "Calculator"


async def _calculator_tool_uuid(user: UserModel) -> str:
    """The organization's calculator, made once. Without it an agent still answers."""
    org_id = user.selected_organization_id
    try:
        existing = await db_client.get_tools_for_organization(
            org_id, status="active", category="calculator"
        )
        if existing:
            return existing[0].tool_uuid
        tool = await tool_routes.create_tool(
            CreateToolRequest(
                name=CALCULATOR_TOOL_NAME,
                description="Works out what a caller will pay in the end.",
                category="calculator",
                definition={"schema_version": 1, "type": "calculator"},
            ),
            user,
        )
    except Exception as e:
        logger.warning(f"No calculator tool for org {org_id}: {e}")
        return ""
    return tool.tool_uuid


async def _check_documents(organization_id: int, document_uuids: list[str]) -> None:
    for document_uuid in document_uuids:
        if not await db_client.get_document_by_uuid(document_uuid, organization_id):
            raise HTTPException(
                status_code=422, detail="A chosen document was not found."
            )


class SmbAgentOut(BaseModel):
    workflow_id: int
    workflow_name: str
    settings: AgentSettings


async def _generated_agent(
    org_id: int, workflow_id: int | None = None
) -> tuple[Any, dict] | None:
    """The org's Quick setup agent (newest first) and its saved settings."""
    if workflow_id is None:
        rows = await db_client.get_all_workflows_for_listing(
            organization_id=org_id, status="active"
        )
        # The generated agent is one of the newest; do not read hundreds of agents.
        candidates = sorted((r.id for r in rows), reverse=True)[:MAX_AGENTS_SCANNED]
    else:
        candidates = [workflow_id]
    for candidate in candidates:
        workflow = await db_client.get_workflow(candidate, organization_id=org_id)
        if workflow is None or workflow.status != "active":
            continue
        saved = read_settings(workflow.workflow_configurations)
        if saved:
            return workflow, saved
    return None


def _live_voice(configurations: dict | None) -> str | None:
    """The voice the agent really speaks with now (the owner may have changed it)."""
    managed = (
        (configurations or {}).get(WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY) or {}
    ).get("managed")
    return managed.get("voice") if isinstance(managed, dict) else None


def _agent_out(workflow: Any, saved: dict) -> SmbAgentOut:
    try:
        settings = AgentSettings(**saved)
    except ValueError as e:
        raise HTTPException(
            status_code=409,
            detail="The saved settings cannot be read. Run Quick setup again.",
        ) from e
    # What the agent really does now, which can differ from what was typed last
    # (the owner may have changed it in the editor). None means a custom value.
    live = workflow.workflow_configurations
    settings = settings.model_copy(
        update={
            "max_call_minutes": call_minutes_of(live),
            "reply_speed": reply_speed_of(live),
            "voice": _live_voice(live) or settings.voice,
        }
    )
    return SmbAgentOut(
        workflow_id=workflow.id, workflow_name=workflow.name, settings=settings
    )


@router.get("/smb-agent", response_model=SmbAgentOut)
async def get_smb_agent(
    workflow_id: int | None = None, user: UserModel = Depends(get_user)
) -> SmbAgentOut:
    """The ready-made agent Quick setup built, with the settings to edit."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    await check_permission(user, P.AGENTS_EDIT)
    found = await _generated_agent(user.selected_organization_id, workflow_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No ready-made agent found")
    return _agent_out(*found)


@router.put("/smb-agent/{workflow_id}", response_model=SmbAgentOut)
async def update_smb_agent(
    workflow_id: int, body: AgentSettings, user: UserModel = Depends(get_user)
) -> SmbAgentOut:
    """Change the agent's settings and republish it; no Quick setup rerun.

    The Plivo account, the number, the calendar key and the WhatsApp details are
    not changed here: the calendar and WhatsApp node are kept as they are.
    """
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    await check_permission(user, P.AGENTS_EDIT)
    if body.owner_phone or body.use_crm:
        await check_permission(user, P.TOOLS_MANAGE)
    found = await _generated_agent(user.selected_organization_id, workflow_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No ready-made agent found")
    workflow, saved = found
    await _check_documents(user.selected_organization_id, body.document_uuids)

    business = body.to_business()
    business.calculator_tool_uuid = await _calculator_tool_uuid(user)
    calendar_uuid = saved.get("calendar_tool_uuid", "")
    released = workflow.released_definition
    actions = _actions(user)
    try:
        transfer = None
        if body.owner_phone:
            transfer = OwnerTransfer(
                tool_uuid=await actions.create_transfer_tool(
                    TRANSFER_TOOL_NAME,
                    body.owner_phone,
                    transfer_message(business.language),
                )
            )
        crm = (
            CrmTools(
                tool_uuid=await actions.create_crm_tool(
                    CRM_TOOL_NAME, booking_wait_message(business.language)
                ),
                tool_name=CRM_TOOL_NAME,
            )
            if body.use_crm
            else None
        )
        built = build_smb_workflow(
            business,
            calendar=CalendarBooking(
                tool_uuid=calendar_uuid, tool_name=CALENDAR_TOOL_NAME
            )
            if calendar_uuid
            else None,
            whatsapp=whatsapp_from_definition(
                released.workflow_json if released else None
            ),
            owner_email=body.owner_email,
            transfer=transfer,
            crm=crm,
        )
        settings = settings_dict(
            business,
            owner_email=body.owner_email,
            owner_phone=body.owner_phone,
            max_call_minutes=body.max_call_minutes,
            reply_speed=body.reply_speed,
            voice=body.voice,
            calendar_tool_uuid=calendar_uuid,
            transfer_tool_uuid=transfer.tool_uuid if transfer else "",
            crm_tool_uuid=crm.tool_uuid if crm else "",
        )
        # The name stays: Quick setup recognises its own agent by it.
        await actions.update_workflow(
            workflow.id, workflow.name, built["workflow_definition"], settings
        )
    except SetupStepError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return SmbAgentOut(
        workflow_id=workflow.id, workflow_name=workflow.name, settings=body
    )


async def _can_edit_company(user: UserModel) -> bool:
    return P.SETTINGS_MANAGE in permissions_for(await get_role(user))


@router.get("/profile", response_model=ProfileResponse)
async def get_profile(user: UserModel = Depends(get_user)) -> ProfileResponse:
    """The first-run profile, for pre-filling the steps and the Settings card."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    return await profile_service.get_profile(
        user, can_edit_company=await _can_edit_company(user)
    )


@router.put("/profile", response_model=ProfileResponse)
async def save_profile(
    request: ProfileUpdate,
    http_request: Request,
    user: UserModel = Depends(get_user),
) -> ProfileResponse:
    """Save any subset of the profile fields (one step at a time).

    Everyone may change their own name, phone and role; the company's details need
    ``settings.manage``. The first time name, company name and business type are all
    set the profile counts as complete, and a business account gets its trial credit.
    """
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    try:
        profile, changes = await profile_service.save_profile(
            user, request, can_edit_company=await _can_edit_company(user)
        )
    except profile_service.CompanyEditNotAllowed:
        raise HTTPException(
            status_code=403,
            detail="Only an owner or admin can change the company details.",
        )
    await audit.record(
        audit.PROFILE_UPDATED, user=user, details=changes, request=http_request
    )
    return profile


# ---------------------------------------------------------------------------
# Agent essentials: the Quick setup choices, for any agent, without a rebuild
# ---------------------------------------------------------------------------

ESSENTIALS_KEY = "agent_essentials"
_OWNER_EMAIL_NODE = "owner-email"
_TALKING_NODES = ("startCall", "agentNode")


class AgentEssentialsIn(BaseModel):
    language: Optional[LanguageCode] = None
    agent_gender: Literal["female", "male"] = "female"
    voice: Optional[str] = None
    reply_speed: Optional[Literal["fast", "normal", "patient"]] = None
    max_call_minutes: Optional[int] = None
    document_uuids: list[str] = Field(default_factory=list, max_length=20)
    confirmed_facts: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list, max_length=20
    )
    owner_email: str = Field(default="", max_length=320)
    owner_phone: str = Field(default="", max_length=32)
    # True adds the built-in calculator for totals, False removes it, None keeps it.
    calculator: Optional[bool] = None
    # A new calendar replaces the saved one; none keeps it unless remove_calendar.
    calendar: Optional[CalendarIn] = None
    remove_calendar: bool = False

    _known_voice = field_validator("voice")(AgentSettings._known_voice.__func__)
    _call_length = field_validator("max_call_minutes")(
        AgentSettings._call_length.__func__
    )
    _phone_shape = field_validator("owner_phone")(AgentSettings._phone_shape.__func__)
    _email_shape = field_validator("owner_email")(AgentSettings._email_shape.__func__)


class AgentEssentialsOut(AgentEssentialsIn):
    # Ringent-managed voices; False means the organization uses its own keys.
    managed: bool
    # A Quick setup agent is edited on its own page, which rebuilds it from settings.
    generated: bool
    has_calendar: bool


async def _editable(workflow_id: int, org_id: int) -> tuple[dict, dict]:
    """The definition and configurations being edited: the draft, else what is live."""
    workflow = await db_client.get_workflow(workflow_id, organization_id=org_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    draft = await db_client.get_draft_version(workflow_id)
    version = draft or workflow.released_definition
    return copy.deepcopy(version.workflow_json or {}), copy.deepcopy(
        version.workflow_configurations or {}
    )


def _talking_nodes(definition: dict) -> list[dict]:
    return [n for n in definition.get("nodes", []) if n.get("type") in _TALKING_NODES]


_CONFIRMED_BLOCK = re.compile(
    r"\n*THE OWNER HAS CONFIRMED THESE, AND THEY OVERRIDE.*?(?=\Z)", re.DOTALL
)


def apply_essentials_to_definition(
    definition: dict,
    document_uuids: list[str],
    previous_documents: list[str],
    owner_email: str,
    add_tools: list[str],
    drop_tools: list[str],
    confirmed_facts: list[str] | None = None,
) -> dict:
    """Documents, tools and the owner email on the agent; every other edit stays."""
    # On the global prompt if the agent has one, else on each step that talks. The
    # block goes last in that prompt, so it can be replaced without touching the rest.
    global_nodes = [
        n for n in definition.get("nodes", []) if n.get("type") == "globalNode"
    ]
    for node in global_nodes or _talking_nodes(definition):
        data = node.setdefault("data", {})
        prompt = _CONFIRMED_BLOCK.sub("", data.get("prompt") or "")
        data["prompt"] = prompt + confirmed_facts_block(confirmed_facts or [])
    for node in _talking_nodes(definition):
        data = node.setdefault("data", {})
        # A document the owner put on one step by hand stays; this panel owns only its list.
        documents = [
            d for d in data.get("document_uuids") or [] if d not in previous_documents
        ]
        documents += [d for d in document_uuids if d not in documents]
        if documents:
            data["document_uuids"] = documents
        else:
            data.pop("document_uuids", None)
        tools = [t for t in data.get("tool_uuids") or [] if t not in drop_tools]
        tools += [t for t in add_tools if t not in tools]
        if tools:
            data["tool_uuids"] = tools
        else:
            data.pop("tool_uuids", None)
    nodes = [n for n in definition.get("nodes", []) if n.get("id") != _OWNER_EMAIL_NODE]
    if owner_email:
        nodes.append(
            {
                "id": _OWNER_EMAIL_NODE,
                "type": "email_followup",
                "position": {"x": 700, "y": 700},
                "data": {
                    "name": "Email the owner",
                    "email_enabled": True,
                    "email_recipient": owner_email,
                    "email_subject": "New call on your agent",
                    "email_only_connected": True,
                },
            }
        )
    definition["nodes"] = nodes
    return definition


async def _essentials_out(workflow_id: int, org_id: int) -> AgentEssentialsOut:
    _, configurations = await _editable(workflow_id, org_id)
    saved = configurations.get(ESSENTIALS_KEY) or {}
    override = configurations.get(WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY) or {}
    code = (override.get("managed") or {}).get("language")
    managed, _ = await _voice_language_override(org_id, "hi", None)
    return AgentEssentialsOut(
        language=saved.get("language")
        or next((k for k, v in VOICE_LANGUAGE.items() if v == code), None),
        agent_gender=saved.get("agent_gender", "female"),
        voice=_live_voice(configurations),
        reply_speed=reply_speed_of(configurations),
        max_call_minutes=call_minutes_of(configurations),
        document_uuids=saved.get("document_uuids") or [],
        confirmed_facts=saved.get("confirmed_facts") or [],
        owner_email=saved.get("owner_email", ""),
        owner_phone=saved.get("owner_phone", ""),
        managed=managed,
        generated=read_settings(configurations) is not None,
        has_calendar=bool(saved.get("calendar_tool_uuid")),
        calculator=bool(saved.get("calculator_tool_uuid")),
    )


@router.get("/agent-essentials/{workflow_id}", response_model=AgentEssentialsOut)
async def get_agent_essentials(
    workflow_id: int, user: UserModel = Depends(get_user)
) -> AgentEssentialsOut:
    """The Quick setup choices as they stand on any agent."""
    if not user.selected_organization_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    await check_permission(user, P.AGENTS_EDIT)
    return await _essentials_out(workflow_id, user.selected_organization_id)


@router.put("/agent-essentials/{workflow_id}", response_model=AgentEssentialsOut)
async def put_agent_essentials(
    workflow_id: int, body: AgentEssentialsIn, user: UserModel = Depends(get_user)
) -> AgentEssentialsOut:
    """Save the Quick setup choices on any agent, as a draft.

    Nothing else in the agent changes, so work done in the editor is kept. It
    goes live with Publish, like every other change in the editor.
    """
    org_id = user.selected_organization_id
    if not org_id:
        raise HTTPException(status_code=400, detail="No organization selected")
    await check_permission(user, P.AGENTS_EDIT)
    if body.owner_phone or body.calendar:
        await check_permission(user, P.TOOLS_MANAGE)
    await _check_documents(org_id, body.document_uuids)
    definition, configurations = await _editable(workflow_id, org_id)
    if read_settings(configurations) is not None:
        raise HTTPException(
            status_code=409,
            detail="This agent was made with Quick setup. Change it on its Edit agent page.",
        )

    saved = dict(configurations.get(ESSENTIALS_KEY) or {})
    actions = _actions(user)
    language = body.language or saved.get("language") or "hi"
    transfer_uuid = saved.get("transfer_tool_uuid", "")
    calendar_uuid = saved.get("calendar_tool_uuid", "")
    calculator_uuid = saved.get("calculator_tool_uuid", "")
    add_tools: list[str] = []
    drop_tools: list[str] = []
    if body.calculator:
        calculator_uuid = await _calculator_tool_uuid(user)
        if calculator_uuid:
            add_tools.append(calculator_uuid)
    elif body.calculator is False and calculator_uuid:
        drop_tools.append(calculator_uuid)
        calculator_uuid = ""
    try:
        if body.owner_phone:
            transfer_uuid = await actions.create_transfer_tool(
                TRANSFER_TOOL_NAME, body.owner_phone, transfer_message(language)
            )
            add_tools.append(transfer_uuid)
        elif transfer_uuid:
            drop_tools.append(transfer_uuid)
            transfer_uuid = ""
        if body.calendar:
            calendar_uuid = await actions.create_calendar_tool(
                CALENDAR_TOOL_NAME, CalendarAccount(**body.calendar.model_dump())
            )
            add_tools.append(calendar_uuid)
        elif body.remove_calendar and calendar_uuid:
            drop_tools.append(calendar_uuid)
            calendar_uuid = ""
    except (SetupStepError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if body.max_call_minutes:
        configurations["max_call_duration"] = body.max_call_minutes * 60
    if body.reply_speed:
        configurations["user_speech_timeout"] = REPLY_SPEED[body.reply_speed]
    if body.language or body.voice:
        _, override = await _voice_language_override(
            org_id,
            language,
            configurations.get(WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY),
            body.agent_gender,
            body.voice,
        )
        if override:
            configurations[WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY] = override
    configurations[ESSENTIALS_KEY] = {
        "document_uuids": body.document_uuids,
        "confirmed_facts": body.confirmed_facts,
        "language": body.language or saved.get("language"),
        "agent_gender": body.agent_gender,
        "owner_email": body.owner_email,
        "owner_phone": body.owner_phone,
        "transfer_tool_uuid": transfer_uuid,
        "calendar_tool_uuid": calendar_uuid,
        "calculator_tool_uuid": calculator_uuid,
    }
    request = workflow_routes.UpdateWorkflowRequest(
        workflow_definition=apply_essentials_to_definition(
            definition,
            body.document_uuids,
            saved.get("document_uuids") or [],
            body.owner_email,
            add_tools,
            drop_tools,
            body.confirmed_facts,
        ),
        workflow_configurations=configurations,
    )
    try:
        await _call(workflow_routes.update_workflow(workflow_id, request, user))
    except SetupStepError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return await _essentials_out(workflow_id, org_id)
