"""Test helper: prove a caller in a call through the real OTP path (test sender, never in production)."""

from api.services.crm import verification
from api.services.workflow.tools import crm as crm_tool


def enable_test_sender(monkeypatch):
    monkeypatch.setattr(verification, "OTP_SENDER", "test")
    verification.TestOtpSender.outbox.clear()


async def verify(tool, ctx, contact_id, phone_normalized):
    sent = await crm_tool.run_crm_operation(
        tool, "send_verification_code", {"contact_id": contact_id}, ctx
    )
    assert sent["status"] == "sent_if_registered", sent
    code = verification.TestOtpSender.outbox[phone_normalized]
    ok = await crm_tool.run_crm_operation(
        tool, "verify_code", {"contact_id": contact_id, "code": code}, ctx
    )
    assert ok["status"] == "verified", ok
