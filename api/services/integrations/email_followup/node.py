from __future__ import annotations

import re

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

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@node_spec(
    name="email_followup",
    display_name="Email Follow-up",
    description="After the call, email the call details (for example a new booking) to you or your team",
    llm_hint=(
        "Email Follow-up is a post-call action. It emails the call's details "
        "(who called, the values gathered during the call, the outcome) to a fixed "
        "address, typically the business owner. It does not participate in the "
        "conversation graph and should not be connected to other nodes."
    ),
    docs_url="https://docs.ringent.in/integrations/email",
    category=NodeCategory.integration,
    icon="Mail",
    examples=[
        NodeExample(
            name="booking_alert",
            data={
                "name": "Booking alert",
                "email_enabled": True,
                "email_recipient": "owner@example.com",
                "email_subject": "New booking: {{gathered_context.customer_name}}",
                "email_dispositions": "qualified",
            },
        )
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0, max_incoming=0, min_outgoing=0, max_outgoing=0, max_instances=5
    ),
    property_order=(
        "name",
        "email_enabled",
        "email_recipient",
        "email_subject",
        "email_only_connected",
        "email_dispositions",
    ),
    field_overrides={
        "name": {
            "spec_default": "Email Follow-up",
            "description": "Short identifier for this email.",
        },
    },
)
class EmailFollowupNodeData(BaseNodeData):
    email_enabled: bool = spec_field(
        default=True,
        ui_type=PropertyType.boolean,
        display_name="Enabled",
        description="When false, no email is sent.",
    )
    email_recipient: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Send to",
        description="The email address that receives the call details.",
    )
    email_subject: str = spec_field(
        default="New call: {{customer_name}}",
        ui_type=PropertyType.string,
        display_name="Subject",
        description=(
            "Email subject. Call values such as {{customer_name}}, {{disposition}} "
            "or {{gathered_context.<variable>}} are filled in."
        ),
    )
    email_only_connected: bool = spec_field(
        default=True,
        ui_type=PropertyType.boolean,
        display_name="Only connected calls",
        description="Skip calls that were not answered (busy, no answer, failed).",
    )
    email_dispositions: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Only these outcomes",
        description=(
            "Comma-separated dispositions that trigger the email, e.g. qualified. "
            "Leave empty to send after every call."
        ),
    )

    @model_validator(mode="after")
    def _validate_enabled_config(self):
        if not self.email_enabled:
            return self
        if not (self.email_recipient or "").strip():
            raise ValueError("Email Follow-up is enabled but has no recipient")
        if not _EMAIL.match(self.email_recipient.strip()):
            raise ValueError("Email Follow-up recipient is not a valid email address")
        return self


SPEC = build_spec(EmailFollowupNodeData)

NODE = IntegrationNodeRegistration(
    type_name="email_followup",
    data_model=EmailFollowupNodeData,
    node_spec=SPEC,
)
