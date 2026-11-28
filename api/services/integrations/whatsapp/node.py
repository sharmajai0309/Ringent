from __future__ import annotations

from pydantic import model_validator

from api.services.integrations.base import IntegrationNodeRegistration
from api.services.workflow.node_data import BaseNodeData
from api.services.workflow.node_specs._base import (
    GraphConstraints,
    NodeCategory,
    NodeExample,
    PropertyType,
)
from api.services.workflow.node_specs.model_spec import (
    build_spec,
    node_spec,
    spec_field,
)


@node_spec(
    name="whatsapp_followup",
    display_name="WhatsApp Follow-up",
    description="After the call, send the customer an approved WhatsApp template message",
    llm_hint=(
        "WhatsApp Follow-up is a post-call action. It sends an approved WhatsApp "
        "Business template to the customer's phone number through the WhatsApp "
        "Cloud API, filling the template's body variables from the call. It does "
        "not participate in the conversation graph and should not be connected to "
        "other nodes."
    ),
    docs_url="https://docs.ringent.in/integrations/whatsapp",
    category=NodeCategory.integration,
    icon="MessageCircle",
    examples=[
        NodeExample(
            name="booking_confirmation",
            data={
                "name": "Booking confirmation",
                "whatsapp_enabled": True,
                "whatsapp_phone_number_id": "123456789012345",
                "whatsapp_access_token": "EAAG...",
                "whatsapp_template_name": "booking_confirmation",
                "whatsapp_language": "hi",
                "whatsapp_body_parameters": "{{customer_name}}\n{{gathered_context.appointment_time}}",
                "whatsapp_dispositions": "appointment_booked",
            },
        )
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0, max_incoming=0, min_outgoing=0, max_outgoing=0, max_instances=5
    ),
    property_order=(
        "name",
        "whatsapp_enabled",
        "whatsapp_phone_number_id",
        "whatsapp_access_token",
        "whatsapp_template_name",
        "whatsapp_language",
        "whatsapp_body_parameters",
        "whatsapp_only_connected",
        "whatsapp_dispositions",
    ),
    field_overrides={
        "name": {
            "spec_default": "WhatsApp Follow-up",
            "description": "Short identifier for this follow-up message.",
        },
    },
)
class WhatsAppFollowupNodeData(BaseNodeData):
    whatsapp_enabled: bool = spec_field(
        default=True,
        ui_type=PropertyType.boolean,
        display_name="Enabled",
        description="When false, no message is sent.",
    )
    whatsapp_phone_number_id: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Phone number ID",
        description="The WhatsApp Business phone number ID from Meta's WhatsApp Manager.",
    )
    whatsapp_access_token: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Access token",
        description="A permanent system-user access token with whatsapp_business_messaging.",
    )
    whatsapp_template_name: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Template name",
        description="Name of an approved message template.",
    )
    whatsapp_language: str = spec_field(
        default="en",
        ui_type=PropertyType.string,
        display_name="Template language",
        description="Language code the template was approved in, e.g. en, en_US, hi.",
    )
    whatsapp_body_parameters: str | None = spec_field(
        default=None,
        ui_type=PropertyType.mention_textarea,
        display_name="Body variables",
        description=(
            "One line per template variable, in order ({{1}}, {{2}}, ...). Use call "
            "values such as {{customer_name}}, {{disposition}}, {{summary}}, "
            "{{recording_url}} or {{gathered_context.<variable>}}."
        ),
    )
    whatsapp_only_connected: bool = spec_field(
        default=True,
        ui_type=PropertyType.boolean,
        display_name="Only connected calls",
        description="Skip calls that were not answered (busy, no answer, failed).",
    )
    whatsapp_dispositions: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Only these outcomes",
        description=(
            "Comma-separated dispositions that trigger the message, e.g. "
            "appointment_booked,interested. Leave empty to send after every call."
        ),
    )

    @model_validator(mode="after")
    def _validate_enabled_config(self):
        if not self.whatsapp_enabled:
            return self
        missing = [
            field
            for field in (
                "whatsapp_phone_number_id",
                "whatsapp_access_token",
                "whatsapp_template_name",
            )
            if not (getattr(self, field) or "").strip()
        ]
        if missing:
            raise ValueError(
                "WhatsApp Follow-up is enabled but missing required fields: "
                + ", ".join(missing)
            )
        return self


SPEC = build_spec(WhatsAppFollowupNodeData)

NODE = IntegrationNodeRegistration(
    type_name="whatsapp_followup",
    data_model=WhatsAppFollowupNodeData,
    node_spec=SPEC,
    sensitive_fields=("whatsapp_access_token",),
)
