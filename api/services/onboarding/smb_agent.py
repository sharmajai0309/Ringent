"""The settings behind a ready-made agent, so they can be edited later.

Quick setup stores what the owner typed under ``smb_settings`` in the agent's
``workflow_configurations``. Editing rebuilds the agent from those settings with
the same template (see ``smb_template.build_smb_workflow``). Only values are
stored here; secrets stay where they already live (the Cal.com key in a
credential, the WhatsApp token in its node).
"""

from __future__ import annotations

from typing import Any

from api.services.workflow_generator.smb_template import (
    BusinessHours,
    Faq,
    SmbBusiness,
    WhatsAppConfirmation,
)

SETTINGS_KEY = "smb_settings"
SETTINGS_VERSION = 1
WHATSAPP_NODE_TYPE = "whatsapp_followup"


def settings_dict(
    business: SmbBusiness,
    *,
    owner_email: str = "",
    owner_phone: str = "",
    calendar_tool_uuid: str = "",
    transfer_tool_uuid: str = "",
    crm_tool_uuid: str = "",
    max_call_minutes: int | None = None,
    reply_speed: str | None = None,
    voice: str | None = None,
) -> dict[str, Any]:
    hours = business.hours
    return {
        "version": SETTINGS_VERSION,
        "business_name": business.business_name,
        "business_type": business.business_type,
        "language": business.language,
        "agent_gender": business.agent_gender,
        "agent_name": business.agent_name,
        "details": business.details,
        "hours": {
            "days": list(hours.days),
            "open_time": hours.open_time,
            "close_time": hours.close_time,
            "closed_dates": list(hours.closed_dates),
            "timezone": hours.timezone,
        }
        if hours
        else None,
        "faqs": [{"question": f.question, "answer": f.answer} for f in business.faqs],
        "document_uuids": list(business.document_uuids),
        "calculator_tool_uuid": business.calculator_tool_uuid,
        "confirmed_facts": list(business.confirmed_facts),
        "owner_email": owner_email,
        "owner_phone": owner_phone,
        "calendar_tool_uuid": calendar_tool_uuid,
        "transfer_tool_uuid": transfer_tool_uuid,
        "crm_tool_uuid": crm_tool_uuid,
        "use_crm": bool(crm_tool_uuid),
        # The owner's own choices; None keeps whatever the agent already has.
        "max_call_minutes": max_call_minutes,
        "reply_speed": reply_speed,
        "voice": voice,
    }


def read_settings(configurations: dict | None) -> dict[str, Any] | None:
    """The saved settings, or ``None`` when this is not a generated agent."""
    raw = (configurations or {}).get(SETTINGS_KEY)
    if not isinstance(raw, dict) or raw.get("version") != SETTINGS_VERSION:
        return None
    return raw


def business_from_settings(settings: dict[str, Any]) -> SmbBusiness:
    hours = settings.get("hours")
    return SmbBusiness(
        business_name=settings["business_name"],
        business_type=settings.get("business_type", "other"),
        language=settings.get("language", "hi"),
        agent_name=settings.get("agent_name", ""),
        agent_gender=settings.get("agent_gender", "female"),
        details=settings.get("details", ""),
        hours=BusinessHours(**hours) if hours else None,
        faqs=tuple(Faq(**f) for f in settings.get("faqs") or []),
        document_uuids=tuple(settings.get("document_uuids") or []),
        calculator_tool_uuid=settings.get("calculator_tool_uuid", ""),
        confirmed_facts=tuple(settings.get("confirmed_facts") or []),
    )


def whatsapp_from_definition(definition: dict | None) -> WhatsAppConfirmation | None:
    """The WhatsApp confirmation already in an agent, so an edit keeps it."""
    for node in (definition or {}).get("nodes", []):
        if node.get("type") != WHATSAPP_NODE_TYPE:
            continue
        data = node.get("data") or {}
        try:
            return WhatsAppConfirmation(
                phone_number_id=data.get("whatsapp_phone_number_id", ""),
                access_token=data.get("whatsapp_access_token", ""),
                template_name=data.get("whatsapp_template_name", ""),
                template_language=data.get("whatsapp_language", ""),
            )
        except ValueError:
            return None  # the node was emptied by hand: nothing to keep
    return None
