"""Audit log of security-relevant actions, shown to the team owner and admins.

Recording never raises: a failed audit write is logged and the action it
describes goes ahead.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from loguru import logger

from api.db import db_client
from api.services.security.rate_limit import client_ip

# Action names, grouped by prefix for filtering.
SIGN_IN = "auth.sign_in"
SIGN_IN_FAILED = "auth.sign_in_failed"
SIGN_IN_LOCKED = "auth.sign_in_locked"
SIGN_UP = "auth.sign_up"
PASSWORD_RESET = "auth.password_reset"
EMAIL_VERIFIED = "auth.email_verified"
SIGNED_OUT_EVERYWHERE = "auth.signed_out_everywhere"
MFA_ENABLED = "auth.mfa_enabled"
MFA_DISABLED = "auth.mfa_disabled"
MFA_FAILED = "auth.mfa_failed"
MFA_RECOVERY_CODE_USED = "auth.mfa_recovery_code_used"
INVITE_SENT = "team.invite_sent"
INVITE_CANCELLED = "team.invite_cancelled"
INVITE_ACCEPTED = "team.invite_accepted"
MEMBER_REMOVED = "team.member_removed"
MEMBER_LEFT = "team.member_left"
ROLE_CHANGED = "team.role_changed"
OWNERSHIP_TRANSFERRED = "team.ownership_transferred"
API_KEY_CREATED = "api_key.created"
API_KEY_ARCHIVED = "api_key.archived"
API_KEY_REACTIVATED = "api_key.reactivated"
SETTINGS_CHANGED = "settings.changed"
TELEPHONY_CHANGED = "telephony.changed"
MODELS_CHANGED = "models.changed"
CREDENTIAL_CREATED = "credential.created"
CREDENTIAL_UPDATED = "credential.updated"
CREDENTIAL_DELETED = "credential.deleted"
TOOL_CREATED = "tool.created"
TOOL_UPDATED = "tool.updated"
TOOL_ARCHIVED = "tool.archived"
TOOL_RESTORED = "tool.restored"
KNOWLEDGE_UPLOADED = "knowledge.uploaded"
KNOWLEDGE_UPDATED = "knowledge.updated"
KNOWLEDGE_DELETED = "knowledge.deleted"
KNOWLEDGE_RESTORED = "knowledge.restored"
KNOWLEDGE_REPROCESSED = "knowledge.reprocessed"
KNOWLEDGE_ASSIGNMENT_CHANGED = "knowledge.assignment_changed"
KNOWLEDGE_QUARANTINED = "knowledge.quarantined"
KNOWLEDGE_APPROVED = "knowledge.approved"
KNOWLEDGE_PURGED = "knowledge.purged"
CRM_CONTACT_DELETED = "crm.contact_deleted"
CRM_CONTACTS_EXPORTED = "crm.contacts_exported"
CRM_RECORD_ASSIGNED = "crm.record_assigned"
CRM_SETTINGS_CHANGED = "crm.settings_changed"
CRM_STAFF_CHANGED = "crm.staff_changed"
CRM_TEMPLATE_INSTALLED = "crm.template_installed"
BUSINESS_CREATED = "business.created"
BUSINESS_CHANGED = "business.changed"
BUSINESS_MEMBERS_CHANGED = "business.members_changed"
BUSINESS_RESOURCE_ASSIGNED = "business.resource_assigned"
CRM_CONNECTED = "crm.connected"
CRM_CONNECTION_CHANGED = "crm.connection_changed"
CRM_DISCONNECTED = "crm.disconnected"
CRM_SYNC_RETRIED = "crm.sync_retried"
KNOWLEDGE_COLLECTION_CHANGED = "knowledge.collection_changed"
ORGANIZATION_STATUS_CHANGED = "platform.organization_status_changed"
PLATFORM_SETTINGS_CHANGED = "platform.settings_changed"
PROFILE_UPDATED = "settings.profile_updated"
ACCOUNT_TYPE_CHANGED = "settings.account_type_changed"
ACCOUNT_TYPE_SET_BY_PLATFORM = "platform.account_type_changed"


SUCCEEDED = "succeeded"
# Stopped on purpose: no permission, wrong password, invalid input.
REJECTED = "rejected"
# It was allowed and something broke.
FAILED = "failed"


async def record(
    action: str,
    *,
    user: Any = None,
    organization_id: int | None = None,
    target: str | None = None,
    details: dict | None = None,
    request: Request | None = None,
    actor_email: str | None = None,
    outcome: str | None = None,
) -> None:
    """``outcome``: when it is left out, the action name says what happened."""
    if outcome is not None:
        details = {**(details or {}), "outcome": outcome}
    try:
        org = organization_id
        if org is None and user is not None:
            org = getattr(user, "selected_organization_id", None)
        await db_client.add_audit_event(
            organization_id=org,
            actor_user_id=getattr(user, "id", None),
            actor_email=actor_email or getattr(user, "email", None),
            action=action,
            target=target,
            details=details or None,
            ip_address=client_ip(request) if request is not None else None,
        )
    except Exception as exc:
        logger.warning(f"Couldn't record audit event {action}: {exc}")
