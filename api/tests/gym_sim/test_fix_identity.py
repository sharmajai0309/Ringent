"""Caller identity for the phone agent: a one-time code to the registered mobile, checked by the backend,
bound to the call and the contact. Names, caller ids and the model's word prove nothing."""

import logging
from datetime import timedelta

import pytest
from sqlalchemy import text

from api.db import db_client
from api.services import clock
from api.services.crm import verification
from api.services.workflow.tools import crm as crm_tool
from api.tests.gym_sim.fixfix import RUN_ID, api, fx, gym  # noqa: F401
from api.tests.gym_sim.otp import enable_test_sender
from api.tests.gym_sim.test_fix_tools import agent, tool  # noqa: F401

pytestmark = pytest.mark.real_permissions
PRIYA_PHONE = "+919876500101"


async def op(a, name, ctx=None, **args):
    return await crm_tool.run_crm_operation(tool(*ALL), name, args, ctx or a.ctx)


ALL = [
    "send_verification_code",
    "verify_code",
    "membership_status",
    "freeze_status",
    "my_appointments",
    "business_info",
    "cancel_appointment",
]


@pytest.fixture(autouse=True)
def _sender(monkeypatch):
    enable_test_sender(monkeypatch)


def cid(a, who):
    return a.members[who]["contact_id"]


async def _send(a, who, ctx=None):
    return await op(a, "send_verification_code", ctx, contact_id=cid(a, who))


def code():
    return verification.TestOtpSender.outbox[PRIYA_PHONE]


async def test_private_details_need_a_verified_code_not_a_name_or_caller_id(agent):
    a = agent
    priya = cid(a, "priya")
    # the caller id matches Priya's number and the agent knows her name: still nothing private
    for name in ("membership_status", "freeze_status", "my_appointments"):
        assert (await op(a, name, contact_id=priya))["status"] == "not_verified"
    assert (await _send(a, "priya"))["status"] == "sent_if_registered"
    assert (await op(a, "verify_code", contact_id=priya, code=code()))[
        "status"
    ] == "verified"
    status = await op(a, "membership_status", contact_id=priya)
    assert status["plan"] == "Monthly" and "ends_on" in status
    assert (await op(a, "freeze_status", contact_id=priya))["status"] == "ok"


async def test_public_information_needs_no_verification(agent):
    assert (await op(agent, "business_info"))["plans"][0]["name"] == "Monthly"


async def test_wrong_code_then_lock_after_too_many_tries(agent, monkeypatch):
    a = agent
    priya = cid(a, "priya")
    await _send(a, "priya")
    right = code()
    wrong = "000000" if right != "000000" else "111111"
    results = [
        (await op(a, "verify_code", contact_id=priya, code=wrong))["status"]
        for _ in range(verification.OTP_MAX_ATTEMPTS)
    ]
    assert (
        results[:-1] == ["wrong"] * (verification.OTP_MAX_ATTEMPTS - 1)
        and results[-1] == "locked"
    )
    # even the right code is refused once locked
    assert (await op(a, "verify_code", contact_id=priya, code=right))[
        "status"
    ] == "locked"
    assert (await op(a, "membership_status", contact_id=priya))[
        "status"
    ] == "not_verified"


async def test_a_code_expires_and_cannot_be_reused(agent):
    a = agent
    priya = cid(a, "priya")
    with clock.virtual_time(clock.now()):
        await _send(a, "priya")
    first = code()
    with clock.virtual_time(
        clock.now() + timedelta(seconds=verification.OTP_TTL_SECONDS + 1)
    ):
        assert (await op(a, "verify_code", contact_id=priya, code=first))[
            "status"
        ] == "expired"
    # a new code (after the resend wait) works once, and only once
    with clock.virtual_time(
        clock.now() + timedelta(seconds=verification.OTP_RESEND_SECONDS + 1)
    ):
        await _send(a, "priya")
        second = code()
        assert (await op(a, "verify_code", contact_id=priya, code=second))[
            "status"
        ] == "verified"
        assert (await op(a, "verify_code", contact_id=priya, code=second))[
            "status"
        ] == "no_code"
        assert (await op(a, "verify_code", contact_id=priya, code=first))[
            "status"
        ] == "no_code"


async def test_resend_is_throttled_and_capped(agent):
    a = agent
    t0 = clock.now()
    with clock.virtual_time(t0):
        assert (await _send(a, "priya"))["status"] == "sent_if_registered"
        assert (await _send(a, "priya"))["status"] == "wait"
    statuses = []
    for i in range(1, verification.OTP_MAX_SENDS + 1):
        with clock.virtual_time(
            t0 + timedelta(seconds=(verification.OTP_RESEND_SECONDS + 1) * i)
        ):
            statuses.append((await _send(a, "priya"))["status"])
    assert (
        statuses[:-1] == ["sent_if_registered"] * (verification.OTP_MAX_SENDS - 1)
        and statuses[-1] == "limit"
    )


async def test_one_members_code_does_not_open_another_member(agent):
    a = agent
    priya, rohan = cid(a, "priya"), cid(a, "rohan")
    await _send(a, "priya")
    # Priya's code given for Rohan's record: Rohan has no code waiting, and stays closed
    assert (await op(a, "verify_code", contact_id=rohan, code=code()))[
        "status"
    ] == "no_code"
    assert (await op(a, "verify_code", contact_id=priya, code=code()))[
        "status"
    ] == "verified"
    assert (await op(a, "membership_status", contact_id=rohan))[
        "status"
    ] == "not_verified"
    # the code goes to the number on the record, never to a number in the request
    assert set(verification.TestOtpSender.outbox) == {PRIYA_PHONE}


async def test_verification_belongs_to_one_call_and_expires(agent):
    a = agent
    priya = cid(a, "priya")
    await _send(a, "priya")
    await op(a, "verify_code", contact_id=priya, code=code())
    # another call (a new run of the same agent) is not verified
    async with db_client.async_session() as s:
        wf = (
            await s.execute(
                text("SELECT workflow_id FROM workflow_runs WHERE id=:i"),
                {"i": a.ctx.workflow_run_id},
            )
        ).scalar_one()
    other_run = await db_client.create_workflow_run(
        f"{RUN_ID}-fx-run2", wf, "smstest", a.fx.owner.id, organization_id=a.fx.org
    )
    other = crm_tool.call_context(
        a.fx.org,
        other_run.id,
        {"provider": "twilio", "direction": "inbound", "caller_number": PRIYA_PHONE},
    )
    assert (await op(a, "membership_status", other, contact_id=priya))[
        "status"
    ] == "not_verified"
    # and in the same call it runs out after OTP_VERIFIED_SECONDS
    with clock.virtual_time(
        clock.now() + timedelta(seconds=verification.OTP_VERIFIED_SECONDS + 5)
    ):
        assert (await op(a, "membership_status", contact_id=priya))[
            "status"
        ] == "not_verified"


async def test_unknown_and_foreign_records_look_the_same_as_unverified(agent):
    a = agent
    assert (await op(a, "send_verification_code", contact_id=999999))[
        "status"
    ] == "sent_if_registered"
    assert verification.TestOtpSender.outbox == {}
    estate = (
        await a.gym.api(a.fx.owner, a.fx.estate).post(
            "/crm/contacts", json={"name": "Buyer", "phone": "9876500199"}
        )
    ).json()["id"]
    assert (await op(a, "send_verification_code", contact_id=estate))[
        "status"
    ] == "sent_if_registered"
    assert (
        verification.TestOtpSender.outbox == {}
    )  # nothing sent across the business line
    assert (await op(a, "membership_status", contact_id=estate))[
        "status"
    ] == "not_verified"


async def test_codes_are_stored_hashed_and_never_logged(agent, caplog):
    a = agent
    caplog.set_level(logging.DEBUG)
    await _send(a, "priya")
    c = code()
    await op(a, "verify_code", contact_id=cid(a, "priya"), code="123")
    async with db_client.async_session() as s:
        stored = (
            (
                await s.execute(
                    text(
                        "SELECT code_hash FROM crm_member_verifications WHERE contact_id=:c"
                    ),
                    {"c": cid(a, "priya")},
                )
            )
            .scalars()
            .all()
        )
    assert stored and all(c not in h for h in stored)
    assert c not in caplog.text


async def test_no_sender_in_production_or_when_unset(agent, monkeypatch):
    a = agent
    monkeypatch.setattr(verification, "OTP_SENDER", "")
    assert (await _send(a, "priya"))["status"] == "unavailable"
    monkeypatch.setattr(verification, "OTP_SENDER", "test")
    monkeypatch.setattr("api.constants.ENVIRONMENT", "production")
    assert verification.sender() is None
    assert (await _send(a, "priya"))["status"] == "unavailable"
    assert verification.TestOtpSender.outbox == {}
