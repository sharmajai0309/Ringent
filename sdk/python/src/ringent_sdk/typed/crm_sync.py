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
class Crm_sync(TypedNode):
    """
    After each call, create or update the customer in your CRM and log the
    call on it  LLM hint: CRM Sync is a post-call export. It finds the
    customer by phone number in HubSpot, LeadSquared or Zoho CRM (creating
    them if missing) and adds a note with the outcome, summary, extracted
    variables and recording link. It does not participate in the
    conversation graph and should not be connected to other nodes.
    """

    type: ClassVar[str] = 'crm_sync'

    name: str = 'CRM Sync'
    """
    Short identifier for this CRM export.
    """

    crm_enabled: bool = True
    """
    When false, calls are not sent to the CRM.
    """

    crm_provider: Literal['hubspot', 'leadsquared', 'zoho'] = 'hubspot'
    """
    Which CRM to update.
    """

    crm_api_key: Optional[str] = None
    """
    HubSpot: private app access token (scopes
    crm.objects.contacts.read/write). LeadSquared: access key. Zoho: refresh
    token from a Self Client (scope ZohoCRM.modules.ALL).
    """

    crm_api_secret: Optional[str] = None
    """
    LeadSquared: secret key. Zoho: client secret.
    """

    crm_client_id: Optional[str] = None
    """
    Zoho: client ID of the Self Client.
    """

    crm_region: Optional[str] = None
    """
    LeadSquared: your API host, e.g. api-in21.leadsquared.com. Zoho: data
    center domain, e.g. in, com, eu (default in).
    """

    crm_only_connected: bool = True
    """
    Skip calls that were not answered (busy, no answer, failed).
    """

    crm_dispositions: Optional[str] = None
    """
    Comma-separated dispositions to sync, e.g.
    interested,callback_requested. Leave empty to sync every call.
    """

