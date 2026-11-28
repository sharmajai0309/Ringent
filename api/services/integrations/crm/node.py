from __future__ import annotations

from typing import Literal

from pydantic import model_validator

from api.services.integrations.base import IntegrationNodeRegistration
from api.services.workflow.node_data import BaseNodeData
from api.services.workflow.node_specs._base import (
    DisplayOptions,
    GraphConstraints,
    NodeCategory,
    NodeExample,
    PropertyOption,
    PropertyType,
)
from api.services.workflow.node_specs.model_spec import (
    build_spec,
    node_spec,
    spec_field,
)

CrmProvider = Literal["hubspot", "leadsquared", "zoho"]

_ZOHO = DisplayOptions(show={"crm_provider": ["zoho"]})
_SECRET_PROVIDERS = DisplayOptions(show={"crm_provider": ["leadsquared", "zoho"]})


@node_spec(
    name="crm_sync",
    display_name="CRM Sync",
    description="After each call, create or update the customer in your CRM and log the call on it",
    llm_hint=(
        "CRM Sync is a post-call export. It finds the customer by phone number in "
        "HubSpot, LeadSquared or Zoho CRM (creating them if missing) and adds a note "
        "with the outcome, summary, extracted variables and recording link. It does "
        "not participate in the conversation graph and should not be connected to "
        "other nodes."
    ),
    docs_url="https://docs.ringent.in/integrations/crm",
    category=NodeCategory.integration,
    icon="Contact",
    examples=[
        NodeExample(
            name="hubspot_sync",
            data={
                "name": "HubSpot",
                "crm_enabled": True,
                "crm_provider": "hubspot",
                "crm_api_key": "pat-na1-xxxxxxxx",
            },
        )
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0, max_incoming=0, min_outgoing=0, max_outgoing=0, max_instances=3
    ),
    property_order=(
        "name",
        "crm_enabled",
        "crm_provider",
        "crm_api_key",
        "crm_api_secret",
        "crm_client_id",
        "crm_region",
        "crm_only_connected",
        "crm_dispositions",
    ),
    field_overrides={
        "name": {
            "spec_default": "CRM Sync",
            "description": "Short identifier for this CRM export.",
        },
    },
)
class CrmSyncNodeData(BaseNodeData):
    crm_enabled: bool = spec_field(
        default=True,
        ui_type=PropertyType.boolean,
        display_name="Enabled",
        description="When false, calls are not sent to the CRM.",
    )
    crm_provider: CrmProvider = spec_field(
        default="hubspot",
        ui_type=PropertyType.options,
        display_name="CRM",
        description="Which CRM to update.",
        options=[
            PropertyOption(value="hubspot", label="HubSpot"),
            PropertyOption(value="leadsquared", label="LeadSquared"),
            PropertyOption(value="zoho", label="Zoho CRM"),
        ],
    )
    crm_api_key: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="API key / token",
        description=(
            "HubSpot: private app access token (scopes crm.objects.contacts.read/write). "
            "LeadSquared: access key. Zoho: refresh token from a Self Client "
            "(scope ZohoCRM.modules.ALL)."
        ),
    )
    crm_api_secret: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Secret",
        description="LeadSquared: secret key. Zoho: client secret.",
        display_options=_SECRET_PROVIDERS,
    )
    crm_client_id: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Client ID",
        description="Zoho: client ID of the Self Client.",
        display_options=_ZOHO,
    )
    crm_region: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Region / API host",
        description=(
            "LeadSquared: your API host, e.g. api-in21.leadsquared.com. "
            "Zoho: data center domain, e.g. in, com, eu (default in)."
        ),
        display_options=_SECRET_PROVIDERS,
    )
    crm_only_connected: bool = spec_field(
        default=True,
        ui_type=PropertyType.boolean,
        display_name="Only connected calls",
        description="Skip calls that were not answered (busy, no answer, failed).",
    )
    crm_dispositions: str | None = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Only these outcomes",
        description=(
            "Comma-separated dispositions to sync, e.g. interested,callback_requested. "
            "Leave empty to sync every call."
        ),
    )

    @model_validator(mode="after")
    def _validate_enabled_config(self):
        if not self.crm_enabled:
            return self
        missing = []
        if not (self.crm_api_key or "").strip():
            missing.append("crm_api_key")
        if (
            self.crm_provider in ("leadsquared", "zoho")
            and not (self.crm_api_secret or "").strip()
        ):
            missing.append("crm_api_secret")
        if self.crm_provider == "zoho" and not (self.crm_client_id or "").strip():
            missing.append("crm_client_id")
        if self.crm_provider == "leadsquared" and not (self.crm_region or "").strip():
            missing.append("crm_region")
        if missing:
            raise ValueError(
                f"CRM Sync is enabled but missing required fields: {', '.join(missing)}"
            )
        return self


SPEC = build_spec(CrmSyncNodeData)

NODE = IntegrationNodeRegistration(
    type_name="crm_sync",
    data_model=CrmSyncNodeData,
    node_spec=SPEC,
    sensitive_fields=("crm_api_key", "crm_api_secret"),
)
