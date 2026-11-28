"""Which agent answers a call to a business number, and what the caller hears when none can.

Goes through the real ``/inbound/run`` dispatcher and the real database; only the
signature check, the stream hand-over and the Redis call counter are replaced.
"""

import pytest
from fastapi import Response

from api.errors.telephony_errors import TelephonyError, spoken_message
from api.routes import onboarding
from api.routes import telephony as telephony_routes
from api.services.billing.service import CallAuthorization
from api.services.onboarding.smb_agent import settings_dict
from api.services.telephony.providers.plivo.provider import PlivoProvider
from api.services.workflow_generator.smb_template import SmbBusiness, build_smb_workflow
from api.tests.test_smb_agent import _make_user

AUTH_ID = "MAROUTE00001"
HEADERS = {"x-plivo-signature-v3": "sig", "x-plivo-signature-v3-nonce": "n"}


@pytest.fixture(autouse=True)
def fake_edges(monkeypatch):
    """No Plivo signature, no Redis; remember which run the call was handed to."""
    handed = []

    async def valid(self, *a, **k):
        return True

    async def stream(self, *, websocket_url, workflow_run_id, **k):
        handed.append(workflow_run_id)
        return Response(
            content=f"STREAM run={workflow_run_id}", media_type="application/xml"
        )

    async def slot(*a, **k):
        return "slot"

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(PlivoProvider, "verify_inbound_signature", valid)
    monkeypatch.setattr(PlivoProvider, "start_inbound_stream", stream)
    for name, fn in (
        ("acquire_org_slot", slot),
        ("bind_workflow_run", nothing),
        ("release_slot", nothing),
        ("release_workflow_run_slot", nothing),
    ):
        monkeypatch.setattr(telephony_routes.call_concurrency, name, fn)
    return handed


async def _agent(db_session, user, name="Glow Salon", **kw):
    actions = onboarding._actions(user)
    business = SmbBusiness(name, "salon", "en", **kw)
    built = build_smb_workflow(business)
    return await actions.create_workflow(
        built["name"], built["workflow_definition"], settings_dict(business)
    )


async def _number(
    db_session,
    user,
    address="+918012345678",
    workflow_id=None,
    active=True,
    auth_id=AUTH_ID,
):
    config = await db_session.create_telephony_configuration(
        user.selected_organization_id,
        f"Plivo {address}",
        "plivo",
        {"auth_id": auth_id, "auth_token": "t", "application_id": "app-1"},
    )
    row = await db_session.create_phone_number(
        user.selected_organization_id,
        config.id,
        address,
        "IN",
        inbound_workflow_id=workflow_id,
        is_active=active,
    )
    return config, row


async def _call(client, to, auth_id=AUTH_ID, call_uuid="uuid-1"):
    return await client.post(
        "/api/v1/telephony/inbound/run",
        data={
            "CallUUID": call_uuid,
            "From": "+919999911111",
            "To": to,
            "Direction": "inbound",
            "AuthID": auth_id,
        },
        headers=HEADERS,
    )


def _run_id(response):
    assert response.text.startswith("STREAM run="), response.text
    return int(response.text.removeprefix("STREAM run="))


async def _run_workflow(db_session, user, run_id):
    run = await db_session.get_workflow_run(
        run_id, organization_id=user.selected_organization_id
    )
    return run.workflow_id


async def test_a_call_to_the_number_reaches_its_agent(
    test_client_factory, db_session, fake_edges
):
    user = await _make_user(db_session, "disp_ok")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)

    async with test_client_factory(user) as client:
        response = await _call(client, "+918012345678")

    assert await _run_workflow(db_session, user, _run_id(response)) == workflow_id
    assert fake_edges


@pytest.mark.parametrize(
    "to",
    [
        "+918012345678",
        "918012345678",
        "+91 80123 45678",
        "+91-8012345678",
    ],
)
async def test_every_way_a_carrier_writes_the_number_reaches_the_same_agent(
    test_client_factory, db_session, to
):
    user = await _make_user(db_session, "disp_fmt")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)

    async with test_client_factory(user) as client:
        response = await _call(client, to)

    assert await _run_workflow(db_session, user, _run_id(response)) == workflow_id


async def test_repointing_the_number_sends_the_next_call_to_the_new_agent(
    test_client_factory, db_session
):
    user = await _make_user(db_session, "disp_swap")
    first = await _agent(db_session, user, name="First Salon")
    second = await _agent(db_session, user, name="Second Salon")
    config, row = await _number(db_session, user, workflow_id=first)

    async with test_client_factory(user) as client:
        assert (
            await _run_workflow(
                db_session, user, _run_id(await _call(client, "+918012345678"))
            )
            == first
        )
        await db_session.update_phone_number(
            row.id, config.id, inbound_workflow_id=second
        )
        assert (
            await _run_workflow(
                db_session,
                user,
                # a second, different call: the same call id would be a redelivery
                _run_id(await _call(client, "+918012345678", call_uuid="uuid-2")),
            )
            == second
        )


async def test_two_numbers_one_agent_and_each_call_lands_on_the_right_company(
    test_client_factory, db_session
):
    mine = await _make_user(db_session, "disp_mine")
    other = await _make_user(db_session, "disp_other")
    mine_agent = await _agent(db_session, mine, name="Mine")
    other_agent = await _agent(db_session, other, name="Other")
    await _number(db_session, mine, "+918012345678", mine_agent, auth_id="MAMINE")
    await _number(db_session, mine, "+918012345679", mine_agent, auth_id="MAMINE2")
    await _number(db_session, other, "+918012345680", other_agent, auth_id="MAOTHER")

    async with test_client_factory(mine) as client:
        one = await _run_workflow(
            db_session, mine, _run_id(await _call(client, "+918012345678", "MAMINE"))
        )
        two = await _run_workflow(
            db_session, mine, _run_id(await _call(client, "+918012345679", "MAMINE2"))
        )
        theirs = await _call(client, "+918012345680", "MAOTHER")
    assert (one, two) == (mine_agent, mine_agent)
    assert await _run_workflow(db_session, other, _run_id(theirs)) == other_agent


def _spoken(response):
    assert "<Speak>" in response.text, response.text
    return response.text.split("<Speak>")[1].split("</Speak>")[0]


async def test_callers_never_hear_technical_or_billing_words(
    test_client_factory, db_session, monkeypatch
):
    """What the owner's customer hears when the call cannot be taken."""
    user = await _make_user(db_session, "disp_words")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)
    await _number(db_session, user, "+918012345600", None, auth_id=AUTH_ID + "X")
    problems = {}

    async with test_client_factory(user) as client:
        problems["unknown number"] = await _call(client, "+917000000000")
        problems["no agent"] = await _call(client, "+918012345600", AUTH_ID + "X")
        monkeypatch.setattr(
            "api.services.quota_service.authorize_call",
            lambda org: _async(CallAuthorization(allowed=False, message="low balance")),
        )
        problems["empty wallet"] = await _call(client, "+918012345678")

    banned = (
        "workflow",
        "webhook",
        "dashboard",
        "account",
        "credential",
        "quota",
        "limit",
        "plan",
        "administrator",
        "sid",
        "configuration",
        "telephony",
        "balance",
        "credit",
    )
    for what, response in problems.items():
        text = _spoken(response).lower()
        assert not [w for w in banned if w in text], f"{what}: {text}"
        assert "<Hangup/>" in response.text and len(text) < 120, f"{what}: {text}"


async def _async(value):
    return value


async def test_nothing_answers_for_a_number_that_is_off_or_unknown(
    test_client_factory, db_session
):
    user = await _make_user(db_session, "disp_off")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, "+918012345678", workflow_id, active=False)

    async with test_client_factory(user) as client:
        off = await _call(client, "+918012345678")
        unknown = await _call(client, "+918099999999")

    assert "STREAM" not in off.text and "STREAM" not in unknown.text


async def test_a_call_with_another_accounts_id_does_not_reach_this_agent(
    test_client_factory, db_session
):
    user = await _make_user(db_session, "disp_acct")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)

    async with test_client_factory(user) as client:
        stranger = await _call(client, "+918012345678", auth_id="MASOMEONEELSE")

    assert "STREAM" not in stranger.text


async def test_a_number_pointing_at_another_companys_agent_is_refused(
    test_client_factory, db_session
):
    mine = await _make_user(db_session, "disp_x1")
    other = await _make_user(db_session, "disp_x2")
    foreign_agent = await _agent(db_session, other, name="Not Mine")
    await _number(db_session, mine, workflow_id=foreign_agent)

    async with test_client_factory(mine) as client:
        response = await _call(client, "+918012345678")

    assert "STREAM" not in response.text


async def test_an_archived_agent_does_not_take_calls(test_client_factory, db_session):
    user = await _make_user(db_session, "disp_arch")
    workflow_id = await _agent(db_session, user)
    await _number(db_session, user, workflow_id=workflow_id)
    await db_session.update_workflow_status(
        workflow_id, "archived", user.selected_organization_id
    )

    async with test_client_factory(user) as client:
        response = await _call(client, "+918012345678")

    assert "STREAM" not in response.text


@pytest.mark.parametrize("error", list(TelephonyError))
def test_every_failure_has_a_line_a_customer_can_hear(error):
    text = spoken_message(error).lower()
    banned = (
        "workflow",
        "webhook",
        "dashboard",
        "account",
        "credential",
        "quota",
        "limit",
        "plan",
        "administrator",
        "sid",
        "configuration",
        "telephony",
        "balance",
        "credit",
        "signature",
        "provider",
    )
    assert not [w for w in banned if w in text], text
    assert text.startswith("sorry") and len(text) < 100


def test_a_busy_line_says_so_and_the_rest_do_not_promise_anything():
    assert "busy" in spoken_message(TelephonyError.CONCURRENT_CALL_LIMIT).lower()
    assert "busy" not in spoken_message(TelephonyError.QUOTA_EXCEEDED).lower()
    assert spoken_message(TelephonyError.QUOTA_EXCEEDED) == spoken_message(
        TelephonyError.WORKFLOW_NOT_FOUND
    )
