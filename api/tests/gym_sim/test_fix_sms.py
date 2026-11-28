"""The production SMS sender for caller verification, against a fake Plivo (no real SMS is sent): DLT fields,
retries only on 5xx/network errors, closed when anything is missing, the code never logged, every step audited."""

import logging

import httpx
import pytest

from api.db import db_client
from api.services.crm import verification
from api.services.workflow.tools import crm as crm_tool
from api.tests.gym_sim.fixfix import api, fx, gym  # noqa: F401
from api.tests.gym_sim.test_fix_tools import OPS, agent, tool  # noqa: F401

CONFIG = {
    "OTP_SMS_AUTH_ID": "MATESTAUTHID",
    "OTP_SMS_AUTH_TOKEN": "test-token",
    "OTP_SMS_SENDER": "FITZON",
    "OTP_SMS_DLT_ENTITY_ID": "1201000000000000001",
    "OTP_SMS_DLT_TEMPLATE_ID": "1207000000000000001",
}


def _plivo(monkeypatch, handler, **env):
    monkeypatch.setattr(verification, "OTP_SENDER", "plivo")
    for k, v in {**CONFIG, **env}.items():
        monkeypatch.setenv(k, v)
    s = verification.sender()
    assert s is not None
    s.transport = httpx.MockTransport(handler)
    return s


async def test_a_code_is_sent_with_the_dlt_fields_to_the_registered_number(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(202, json={"message_uuid": ["x"]})

    s = _plivo(monkeypatch, handler)
    assert await s.send("+919876500101", "123456")
    body = __import__("json").loads(seen[0].content)
    assert seen[0].url.path == "/v1/Account/MATESTAUTHID/Message/"
    assert (
        body["dst"] == "919876500101"
        and body["src"] == "FITZON"
        and "123456" in body["text"]
    )
    assert (
        body["dlt_entity_id"] == CONFIG["OTP_SMS_DLT_ENTITY_ID"]
        and body["dlt_template_id"] == CONFIG["OTP_SMS_DLT_TEMPLATE_ID"]
    )
    assert seen[0].headers["authorization"].startswith("Basic ")


async def test_retries_on_server_errors_but_not_on_refusals(monkeypatch):
    calls = {"n": 0}

    def flaky(request):
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else httpx.Response(202, json={})

    s = _plivo(monkeypatch, flaky)
    assert await s.send("+919876500101", "123456") and calls["n"] == 3

    calls["n"] = 0

    def refused(request):
        calls["n"] += 1
        return httpx.Response(400, json={"error": "invalid dlt template"})

    s = _plivo(monkeypatch, refused)
    assert not await s.send("+919876500101", "123456") and calls["n"] == 1

    def down(request):
        raise httpx.ConnectError("down")

    s = _plivo(monkeypatch, down, OTP_SMS_RETRIES="1")
    assert not await s.send("+919876500101", "123456")


def test_missing_configuration_means_no_sender(monkeypatch):
    monkeypatch.setattr(verification, "OTP_SENDER", "plivo")
    for k, v in CONFIG.items():
        monkeypatch.setenv(k, v)
    assert verification.sender() is not None
    for missing in CONFIG:
        monkeypatch.setenv(missing, "")
        assert verification.sender() is None, missing
        monkeypatch.setenv(missing, CONFIG[missing])
    monkeypatch.setenv(
        "OTP_SMS_TEXT", "Your code is ready"
    )  # a template without the code
    assert verification.sender() is None
    monkeypatch.setattr(verification, "OTP_SENDER", "")
    assert verification.sender() is None


async def test_through_the_agent_the_code_is_not_logged_and_every_step_is_audited(
    agent, monkeypatch, caplog
):
    a = agent
    sent = {}

    def handler(request):
        sent["text"] = __import__("json").loads(request.content)["text"]
        return httpx.Response(202, json={})

    real = verification.sender
    monkeypatch.setattr(verification, "OTP_SENDER", "plivo")
    for k, v in CONFIG.items():
        monkeypatch.setenv(k, v)

    def patched():
        s = real()
        s.transport = httpx.MockTransport(handler)
        return s

    monkeypatch.setattr(verification, "sender", patched)
    caplog.set_level(logging.DEBUG)
    t = tool(*OPS, "membership_status")
    priya = a.members["priya"]["contact_id"]
    assert (
        await crm_tool.run_crm_operation(
            t, "send_verification_code", {"contact_id": priya}, a.ctx
        )
    )["status"] == "sent_if_registered"
    code = "".join(ch for ch in sent["text"] if ch.isdigit())[:6]
    assert (
        await crm_tool.run_crm_operation(
            t,
            "verify_code",
            {"contact_id": priya, "code": "000000" if code != "000000" else "111111"},
            a.ctx,
        )
    )["status"] == "wrong"
    assert (
        await crm_tool.run_crm_operation(
            t, "verify_code", {"contact_id": priya, "code": code}, a.ctx
        )
    )["status"] == "verified"
    assert code not in caplog.text
    events, _ = await db_client.list_audit_events(
        a.fx.org, action_prefix="crm.caller_verification"
    )
    got = sorted((e.action, e.details["result"]) for e in events)
    assert got == [
        ("crm.caller_verification_check", "verified"),
        ("crm.caller_verification_check", "wrong"),
        ("crm.caller_verification_send", "sent"),
    ]
    assert all(code not in str(e.details) for e in events)


async def test_a_provider_failure_tells_the_agent_to_share_nothing(agent, monkeypatch):
    a = agent
    monkeypatch.setattr(verification, "OTP_SENDER", "plivo")
    for k, v in CONFIG.items():
        monkeypatch.setenv(k, v)
    real = verification.sender

    def patched():
        s = real()
        s.transport = httpx.MockTransport(lambda r: httpx.Response(400))
        return s

    monkeypatch.setattr(verification, "sender", patched)
    t = tool(*OPS, "membership_status")
    priya = a.members["priya"]["contact_id"]
    r = await crm_tool.run_crm_operation(
        t, "send_verification_code", {"contact_id": priya}, a.ctx
    )
    assert r["status"] == "unavailable"
    assert (
        await crm_tool.run_crm_operation(
            t, "membership_status", {"contact_id": priya}, a.ctx
        )
    )["status"] == "not_verified"
