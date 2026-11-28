"""GENERATED — do not edit by hand.

Regenerate with `python -m ringent_sdk.codegen` against the target
Ringent backend. Source of truth: the backend's model-backed node-spec
catalog served from `/api/v1/node-types`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal, Optional

from ringent_sdk.typed._base import TypedNode


@dataclass(kw_only=True)
class Whatsapp_followup(TypedNode):
    """
    After the call, send the customer an approved WhatsApp template message
    LLM hint: WhatsApp Follow-up is a post-call action. It sends an approved
    WhatsApp Business template to the customer's phone number through the
    WhatsApp Cloud API, filling the template's body variables from the call.
    It does not participate in the conversation graph and should not be
    connected to other nodes.
    """

    type: ClassVar[str] = 'whatsapp_followup'

    name: str = 'WhatsApp Follow-up'
    """
    Short identifier for this follow-up message.
    """

    whatsapp_enabled: bool = True
    """
    When false, no message is sent.
    """

    whatsapp_phone_number_id: Optional[str] = None
    """
    The WhatsApp Business phone number ID from Meta's WhatsApp Manager.
    """

    whatsapp_access_token: Optional[str] = None
    """
    A permanent system-user access token with whatsapp_business_messaging.
    """

    whatsapp_template_name: Optional[str] = None
    """
    Name of an approved message template.
    """

    whatsapp_language: str = 'en'
    """
    Language code the template was approved in, e.g. en, en_US, hi.
    """

    whatsapp_body_parameters: Optional[str] = None
    """
    One line per template variable, in order ({{1}}, {{2}}, ...). Use call
    values such as {{customer_name}}, {{disposition}}, {{summary}},
    {{recording_url}} or {{gathered_context.<variable>}}.
    """

    whatsapp_only_connected: bool = True
    """
    Skip calls that were not answered (busy, no answer, failed).
    """

    whatsapp_dispositions: Optional[str] = None
    """
    Comma-separated dispositions that trigger the message, e.g.
    appointment_booked,interested. Leave empty to send after every call.
    """

