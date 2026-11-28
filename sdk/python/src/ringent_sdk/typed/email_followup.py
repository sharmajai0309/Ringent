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
class Email_followup(TypedNode):
    """
    After the call, email the call details (for example a new booking) to
    you or your team  LLM hint: Email Follow-up is a post-call action. It
    emails the call's details (who called, the values gathered during the
    call, the outcome) to a fixed address, typically the business owner. It
    does not participate in the conversation graph and should not be
    connected to other nodes.
    """

    type: ClassVar[str] = 'email_followup'

    name: str = 'Email Follow-up'
    """
    Short identifier for this email.
    """

    email_enabled: bool = True
    """
    When false, no email is sent.
    """

    email_recipient: Optional[str] = None
    """
    The email address that receives the call details.
    """

    email_subject: str = 'New call: {{customer_name}}'
    """
    Email subject. Call values such as {{customer_name}}, {{disposition}} or
    {{gathered_context.<variable>}} are filled in.
    """

    email_only_connected: bool = True
    """
    Skip calls that were not answered (busy, no answer, failed).
    """

    email_dispositions: Optional[str] = None
    """
    Comma-separated dispositions that trigger the email, e.g. qualified.
    Leave empty to send after every call.
    """

