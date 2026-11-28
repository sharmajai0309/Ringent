"""The health check: what would stop a caller from reaching the agent."""

from api.routes import onboarding
from api.services.billing.service import CallAuthorization
from api.services.onboarding import health
from api.services.onboarding.health import HealthFacts, evaluate

from .test_smb_agent import _body, _definition, _make_user, _setup_agent

GOOD = {
    "address": "+918012345678",
    "active": True,
    "workflow_id": 1,
    "workflow_status": "active",
    "config_active": True,
}


def _keys(**facts):
    return [p["key"] for p in evaluate(HealthFacts(**facts))]


def test_a_healthy_setup_has_no_problems():
    assert _keys(numbers=[GOOD]) == []
    assert _keys() == []  # no number yet is the checklist's business, not a fault


def test_an_empty_wallet_is_named_and_points_to_billing():
    problems = evaluate(HealthFacts(wallet_ok=False))
    assert [p["key"] for p in problems] == ["wallet_empty"]
    assert (
        problems[0]["href"] == "/billing" and "wallet" in problems[0]["message"].lower()
    )


def test_a_number_whose_agent_is_off_is_named_with_the_number():
    for status in ("archived", None):
        problems = evaluate(HealthFacts(numbers=[{**GOOD, "workflow_status": status}]))
        assert [p["key"] for p in problems] == ["agent_off"]
        assert "+918012345678" in problems[0]["message"]


def test_a_switched_off_phone_account_is_reported_once_and_not_as_an_agent_fault():
    problems = _keys(
        numbers=[{**GOOD, "config_active": False, "workflow_status": "archived"}]
    )
    assert problems == ["provider_off"]


def test_numbers_that_are_off_or_not_routed_are_not_a_problem():
    off = {**GOOD, "active": False, "workflow_status": "archived"}
    unrouted = {**GOOD, "workflow_id": None, "workflow_status": None}
    assert _keys(numbers=[off, unrouted]) == []


def test_each_broken_number_is_listed_and_the_worst_come_first():
    problems = _keys(
        wallet_ok=False,
        models_missing=True,
        numbers=[
            {**GOOD, "workflow_status": "archived"},
            {**GOOD, "address": "+918012345679", "config_active": False},
        ],
    )
    assert problems == [
        "voice_unavailable",
        "wallet_empty",
        "agent_off",
        "provider_off",
    ]


def test_lost_call_outcomes_are_reported_only_for_a_ready_made_agent():
    assert _keys(agent_configurations=None) == []
    assert _keys(agent_configurations={"call_dispositions": []}) == ["outcomes_missing"]
    assert _keys(
        agent_configurations={"call_dispositions": [{"code": "message_left"}]}
    ) == ["outcomes_missing"]
    both = [{"code": "appointment_booked"}, {"code": "message_left"}, {"code": "extra"}]
    assert _keys(agent_configurations={"call_dispositions": both}) == []


async def test_facts_come_from_the_database_and_clear_when_fixed(
    db_session, test_client_factory, monkeypatch
):
    async def allowed(org_id):
        return CallAuthorization(allowed=True)

    monkeypatch.setattr(health, "authorize_call", allowed)
    user = await _make_user(db_session, "health_db")
    org = user.selected_organization_id
    workflow_id = await _setup_agent(user)
    config = await db_session.create_telephony_configuration(
        org, "Plivo", "plivo", {"auth_id": "MA1", "auth_token": "t"}
    )
    await db_session.create_phone_number(
        org, config.id, "+918012345678", "IN", inbound_workflow_id=workflow_id
    )

    async with test_client_factory(user) as client:
        assert (await client.get("/api/v1/onboarding/health")).json() == {
            "ok": True,
            "problems": [],
        }

        # the owner removes the call outcomes in the editor
        workflow, _ = await _definition(db_session, user, workflow_id)
        await db_session.update_workflow(
            workflow_id=workflow_id,
            name=None,
            workflow_definition=None,
            template_context_variables=None,
            workflow_configurations={
                **workflow.workflow_configurations,
                "call_dispositions": [],
            },
            organization_id=org,
        )
        await _definition(db_session, user, workflow_id)
        broken = (await client.get("/api/v1/onboarding/health")).json()
        assert [p["key"] for p in broken["problems"]] == [
            "outcomes_missing"
        ] and not broken["ok"]

        # one Save on the edit page repairs it
        await onboarding.update_smb_agent(workflow_id, _body(), user=user)
        await _definition(db_session, user, workflow_id)
        assert (await client.get("/api/v1/onboarding/health")).json()["ok"]

        # the phone account is switched off (for example after Plivo rejected the token)
        await db_session.set_telephony_configuration_inactive(
            config.id, org, "bad token"
        )
        await _definition(db_session, user, workflow_id)
        account_off = (await client.get("/api/v1/onboarding/health")).json()
        assert [p["key"] for p in account_off["problems"]] == ["provider_off"]
        await db_session.set_telephony_configuration_active(config.id, org)
        await _definition(db_session, user, workflow_id)
        assert (await client.get("/api/v1/onboarding/health")).json()["ok"]

        # the agent is switched off
        await db_session.update_workflow_status(workflow_id, "archived", org)
        await _definition(db_session, user, workflow_id)
        off = (await client.get("/api/v1/onboarding/health")).json()
        assert [p["key"] for p in off["problems"]] == ["agent_off"]


async def test_the_route_needs_an_organization(db_session, test_client_factory):
    from types import SimpleNamespace

    user, _ = await db_session.get_or_create_user_by_provider_id("health_noorg_user")
    user = SimpleNamespace(**{**vars(user), "selected_organization_id": None})
    async with test_client_factory(user) as client:
        assert (await client.get("/api/v1/onboarding/health")).status_code == 400
