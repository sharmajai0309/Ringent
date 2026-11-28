"""SaaS platform on a real database: plans and limits, subscription lifecycle, usage events,
organization isolation, platform admin access, support, dashboard, pilots and preflight.

Mocked: the card provider (there is none; the ``test`` provider moves no money) and email. Real:
the database, the routes, permissions and the enforcement code paths.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from api.app import app
from api.db import db_client
from api.services.auth.depends import get_user
from api.services.onboarding import checklist as onboarding_checklist
from api.services.platform import pilot, plans, support, usage_events

pytestmark = pytest.mark.real_permissions

DEFINITION = {
    "nodes": [
        {
            "id": "start",
            "type": "startCall",
            "position": {"x": 0, "y": 0},
            "data": {
                "name": "Start",
                "prompt": "Help the caller.",
                "is_start": True,
                "allow_interrupt": True,
                "add_global_prompt": False,
            },
        },
        {
            "id": "end",
            "type": "endCall",
            "position": {"x": 0, "y": 200},
            "data": {
                "name": "End",
                "prompt": "Goodbye.",
                "is_end": True,
                "allow_interrupt": False,
                "add_global_prompt": False,
            },
        },
    ],
    "edges": [
        {
            "id": "e",
            "source": "start",
            "target": "end",
            "data": {"label": "Done", "condition": "Caller is done."},
        }
    ],
}


async def _member(tag: str, org_id: int, role: str = "owner", **extra):
    user, _ = await db_client.get_or_create_user_by_provider_id(f"saas_u_{tag}")
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=f"saas_u_{tag}",
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
        platform_role=None,
        **extra,
    )


async def _staff(tag: str, role: str | None, superuser: bool = False):
    user, _ = await db_client.get_or_create_user_by_provider_id(
        f"saas_staff_{role}_{superuser}_{tag}"
    )
    return SimpleNamespace(
        id=user.id,
        provider_id=f"saas_staff_{tag}",
        email="staff@ringent.test",
        selected_organization_id=None,
        is_superuser=superuser,
        platform_role=role,
    )


@pytest.fixture
async def world(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    owner_a, _ = await db_client.get_or_create_user_by_provider_id(f"saas_o_a{tag}")
    org_a, _ = await db_client.get_or_create_organization_by_provider_id(
        f"saas_org_a{tag}", owner_a.id
    )
    owner_b, _ = await db_client.get_or_create_user_by_provider_id(f"saas_o_b{tag}")
    org_b, _ = await db_client.get_or_create_organization_by_provider_id(
        f"saas_org_b{tag}", owner_b.id
    )
    a = await _member(f"a{tag}", org_a.id)
    b = await _member(f"b{tag}", org_b.id)
    plan_codes = [f"p{tag}_small", f"p{tag}_big", f"p{tag}_trial"]
    await db_client.save_plan(
        plan_codes[0],
        name="Small",
        price_minor=None,
        limits={
            "agents": 1,
            "team_members": 1,
            "call_minutes": 1,
            "storage_mb": 1,
            "integrations": ["cal"],
        },
    )
    await db_client.save_plan(
        plan_codes[1], name="Big", price_minor=None, limits={"agents": 5}
    )
    await db_client.save_plan(
        plan_codes[2],
        name="Trial",
        price_minor=None,
        trial_days=7,
        limits={"agents": 2},
    )
    yield SimpleNamespace(
        a=a,
        b=b,
        org_a=org_a.id,
        org_b=org_b.id,
        small=plan_codes[0],
        big=plan_codes[1],
        trial=plan_codes[2],
        tag=tag,
    )
    async with db_client.async_session() as session:
        for org in (org_a.id, org_b.id):
            for table in (
                "usage_events",
                "support_tickets",
                "pilot_items",
                "pilot_organizations",
                "subscription_events",
                "organization_subscriptions",
                "gym_member_profiles",
                "gym_memberships",
                "gym_plans",
                "organization_template_installations",
                "crm_custom_field_definitions",
                "crm_activities",
                "crm_contacts",
                "crm_lead_sources",
                "crm_pipeline_stages",
                "business_workspace_members",
                "business_workspaces",
            ):
                await session.execute(
                    text(f"DELETE FROM {table} WHERE organization_id = :o"), {"o": org}
                )
        await session.execute(
            text("DELETE FROM billing_plans WHERE code = ANY(:c)"), {"c": plan_codes}
        )
        await session.commit()
    app.dependency_overrides.pop(get_user, None)


def _client(user):
    app.dependency_overrides[get_user] = lambda: user
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t/api/v1")


# ---- plans and limits -------------------------------------------------------------------
async def test_no_plan_means_no_limits(world):
    await plans.assert_can_add_agent(world.org_a)
    assert (await plans.snapshot(world.org_a))["status"] == "no_plan"
    assert await plans.calls_blocked_reason(world.org_a) is None


async def test_agent_limit_is_enforced_on_the_api_route(world):
    await plans.change_plan(world.org_a, world.small, None, as_platform=True)
    async with _client(world.a) as c:
        first = await c.post(
            "/workflow/create/definition",
            json={"name": "one", "workflow_definition": DEFINITION},
        )
        assert first.status_code == 200, first.text
        second = await c.post(
            "/workflow/create/definition",
            json={"name": "two", "workflow_definition": DEFINITION},
        )
        assert second.status_code == 402
        assert second.json()["detail"]["code"] == "plan_limit_agents"
    # Another organization with no plan is untouched.
    async with _client(world.b) as c:
        assert (
            await c.post(
                "/workflow/create/definition",
                json={"name": "b", "workflow_definition": DEFINITION},
            )
        ).status_code == 200


async def test_member_integration_and_storage_limits(world):
    await plans.change_plan(world.org_a, world.small, None, as_platform=True)
    with pytest.raises(plans.PlanError) as e:
        await plans.assert_can_add_member(
            world.org_a
        )  # the owner already fills the one seat
    assert e.value.code == "plan_limit_team"
    await plans.assert_integration_allowed(world.org_a, "cal")
    with pytest.raises(plans.PlanError) as e:
        await plans.assert_integration_allowed(world.org_a, "zoho")
    assert e.value.status_code == 403
    await plans.assert_can_store(world.org_a, 1024)
    with pytest.raises(plans.PlanError):
        await plans.assert_can_store(world.org_a, 5 * 1_048_576)
    async with _client(world.a) as c:
        r = await c.post(
            "/organizations/team/invites",
            json={"email": "new@example.com", "role": "viewer"},
        )
        assert r.status_code == 402


async def test_expired_subscription_cannot_bypass_through_the_api(world):
    await plans.change_plan(world.org_a, world.big, None, as_platform=True)
    await db_client.save_subscription(world.org_a, status="expired")
    async with _client(world.a) as c:
        r = await c.post(
            "/workflow/create/definition",
            json={"name": "x", "workflow_definition": DEFINITION},
        )
        assert (
            r.status_code == 402
            and r.json()["detail"]["code"] == "subscription_inactive"
        )
        # Reading its own billing page still works, so the owner can renew.
        assert (await c.get("/organizations/subscription")).status_code == 200
    reason = await plans.calls_blocked_reason(world.org_a)
    assert reason and reason[0] == "subscription_inactive"


async def test_call_minutes_limit_blocks_new_calls(world):
    await plans.change_plan(
        world.org_a, world.small, None, as_platform=True
    )  # 1 minute
    assert await plans.calls_blocked_reason(world.org_a) is None
    await db_client.add_usage_events(
        [
            {
                "organization_id": world.org_a,
                "event_key": f"t:{world.tag}:secs",
                "kind": "call_seconds",
                "quantity": 61,
                "occurred_at": datetime.now(UTC),
                "meta": {},
            }
        ]
    )
    reason = await plans.calls_blocked_reason(world.org_a)
    assert reason and reason[0] == "plan_limit_minutes"


# ---- lifecycle ------------------------------------------------------------------------------
async def test_trial_then_renewal_sweep_is_idempotent(world):
    with patch.dict("os.environ", {"SUBSCRIPTION_PROVIDER": "test"}):
        await plans.start_trial(world.org_a, world.trial, None)
        with pytest.raises(
            plans.PlanError
        ):  # one trial, and not on top of a subscription
            await plans.start_trial(world.org_a, world.trial, None)
        sub, _ = await db_client.get_subscription(world.org_a)
        assert sub.status == "trialing" and plans.in_force(sub)
        later = datetime.now(UTC) + timedelta(days=8)
        assert not plans.in_force(sub, later + timedelta(days=plans.GRACE_DAYS))
        first = await plans.process_due_subscriptions(later)
        second = await plans.process_due_subscriptions(later)
    assert first["renewed"] >= 1 and second["renewed"] == 0
    sub, _ = await db_client.get_subscription(world.org_a)
    assert sub.status == "active"


async def test_manual_provider_does_not_pretend_a_payment(world):
    await db_client.save_plan(world.big, price_minor=50000)
    with pytest.raises(plans.PlanError) as e:
        await plans.change_plan(world.org_a, world.big, None)  # the customer path
    assert e.value.code == "change_through_platform"
    async with _client(world.a) as c:
        r = await c.post(
            "/organizations/subscription/change", json={"plan_code": world.big}
        )
        assert r.status_code == 202 and r.json()["requested"] is True
        await c.post(
            "/organizations/subscription/change", json={"plan_code": world.big}
        )  # pressed twice
        tickets = (await c.get("/support/tickets")).json()
        assert [t["category"] for t in tickets["items"]] == [
            "billing"
        ]  # one open request, not two
        assert (await plans.entitlement(world.org_a)) is None  # nothing was switched


async def test_cancel_at_period_end_resume_and_downgrade_check(world):
    await plans.change_plan(world.org_a, world.big, None, as_platform=True)
    await plans.cancel(world.org_a, None)
    sub, _ = await db_client.get_subscription(world.org_a)
    assert sub.cancel_at_period_end and plans.in_force(sub)
    await plans.resume(world.org_a, None)
    await plans.cancel(world.org_a, None)
    counts = await plans.process_due_subscriptions(
        datetime.now(UTC) + timedelta(days=40)
    )
    assert counts["cancelled"] >= 1
    sub, _ = await db_client.get_subscription(world.org_a)
    assert sub.status == "cancelled" and not plans.in_force(sub)
    history = [e.kind for e in await db_client.list_subscription_events(world.org_a)]
    assert {"plan_changed", "cancel_scheduled", "resumed", "cancelled"} <= set(history)

    # A plan the organization no longer fits cannot be chosen.
    await db_client.create_workflow("a1", DEFINITION, world.a.id, world.org_a)
    await db_client.create_workflow("a2", DEFINITION, world.a.id, world.org_a)
    await db_client.save_plan(world.small, limits={"agents": 1})
    with pytest.raises(plans.PlanError) as e:
        await plans.change_plan(world.org_a, world.small, None, as_platform=True)
    assert e.value.code == "plan_does_not_fit"


# ---- usage events ---------------------------------------------------------------------------
async def _real_run(world, org_id, user):
    wf = await db_client.create_workflow("uw", DEFINITION, user.id, org_id)
    run = await db_client.create_workflow_run("ur", wf.id, "twilio", user.id)
    return run.id, wf.id


def _run(org_id, run_id, workflow_id=None):
    return SimpleNamespace(
        id=run_id,
        workflow_id=workflow_id,
        workflow=SimpleNamespace(organization_id=org_id),
        usage_info={
            "call_duration_seconds": 90,
            "llm": {
                "OpenAILLMService#0|||deepseek-chat": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 200,
                }
            },
            "stt": {"X|||nova-3": 90},
            "tts": {"Y|||bulbul:v3": 500},
            "mystery": 1,
        },
        created_at=datetime.now(UTC),
        gathered_context={"call_status": "end_call"},
        initial_context={"direction": "inbound", "provider": "plivo"},
    )


async def test_usage_events_are_recorded_once_and_costs_keep_their_source(world):
    run_id, wf_id = await _real_run(world, world.org_a, world.a)
    run = _run(world.org_a, run_id, wf_id)
    info = {"billing_tier": "managed", "telephony_minor": 120.0}
    events = usage_events.build_run_events(run, info)
    assert {e["kind"] for e in events} == {
        "call_seconds",
        "llm_tokens",
        "stt_seconds",
        "tts_chars",
        "telephony",
    }
    assert await db_client.add_usage_events(events) == len(events)
    assert (
        await db_client.add_usage_events(events) == 0
    )  # a retry of the same run writes nothing

    now = datetime.now(UTC)
    rows = {
        r["kind"]: r
        for r in await db_client.usage_totals(
            world.org_a, now - timedelta(hours=1), now + timedelta(hours=1)
        )
    }
    assert (
        rows["telephony"]["provider_cost_minor"] == 120.0
        and rows["telephony"]["estimated_cost_minor"] == 0
    )
    assert (
        rows["llm_tokens"]["estimated_cost_minor"] > 0
        and rows["llm_tokens"]["provider_cost_minor"] == 0
    )
    assert (
        rows["call_seconds"]["quantity"] == 90
        and rows["call_seconds"]["unpriced_events"] == 0
    )
    by_provider = await db_client.usage_totals(
        world.org_a, now - timedelta(hours=1), now + timedelta(hours=1), "provider"
    )
    assert {r["key"] for r in by_provider} >= {"deepseek-chat", "plivo"}
    # Another organization sees none of it.
    assert (
        await db_client.usage_totals(
            world.org_b, now - timedelta(hours=1), now + timedelta(hours=1)
        )
        == []
    )


async def test_own_keys_and_unknown_rates_are_never_recorded_as_free(world):
    own = usage_events.build_run_events(_run(world.org_a, 1), {"billing_tier": "byok"})
    assert all(e["cost_minor"] is None for e in own if e["kind"] == "llm_tokens")
    run = _run(world.org_a, 2)
    run.usage_info["llm"] = {
        "Z|||some-new-model": {"prompt_tokens": 10, "completion_tokens": 5}
    }
    unknown = [
        e
        for e in usage_events.build_run_events(run, {"billing_tier": "managed"})
        if e["kind"] == "llm_tokens"
    ]
    assert unknown[0]["cost_minor"] is None and unknown[0]["cost_source"] is None


async def test_the_same_key_cannot_exist_twice(world):
    row = {
        "organization_id": world.org_a,
        "event_key": "dup",
        "kind": "call_seconds",
        "quantity": 1,
        "occurred_at": datetime.now(UTC),
        "meta": {},
    }
    await db_client.add_usage_events([row])
    async with db_client.async_session() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO usage_events (organization_id, event_key, kind, quantity, occurred_at, meta) "
                    "VALUES (:o, 'dup', 'call_seconds', 1, now(), '{}')"
                ),
                {"o": world.org_a},
            )


# ---- support ----------------------------------------------------------------------------------
def test_ticket_text_is_redacted():
    cleaned = support.redact(
        "my key is sk-abcdefghijklmnop1234 and Bearer abcdefghij12345 password: hunter2 card 4111 1111 1111 1111"
    )
    assert (
        "sk-abc" not in cleaned
        and "hunter2" not in cleaned
        and "4111" not in cleaned
        and "Bearer abc" not in cleaned
    )


async def test_support_isolation_internal_notes_and_staff_flow(world):
    async with _client(world.a) as c:
        t = (
            await c.post(
                "/support/tickets",
                json={
                    "subject": "Call dropped",
                    "body": "token=abc123secret it broke",
                    "category": "call_quality",
                },
            )
        ).json()
        assert "abc123secret" not in t["body"]
    async with _client(world.b) as c:  # another organization
        assert (await c.get(f"/support/tickets/{t['id']}")).status_code == 404
        assert (await c.get("/support/tickets")).json()["total"] == 0
        assert (
            await c.post(f"/support/tickets/{t['id']}/replies", json={"body": "hi"})
        ).status_code == 404
    async with _client(await _staff(world.tag, "support")) as s:
        r = await s.post(
            f"/superuser/platform/support/tickets/{t['id']}/notes",
            json={"body": "check provider logs", "internal": True},
        )
        assert r.status_code == 201
        r = await s.post(
            f"/superuser/platform/support/tickets/{t['id']}/notes",
            json={"body": "We are looking into it", "internal": False},
        )
        assert r.status_code == 201
        detail = (await s.get(f"/superuser/platform/support/tickets/{t['id']}")).json()
        assert len(detail["notes"]) == 2
        assert (
            await s.patch(
                f"/superuser/platform/support/tickets/{t['id']}",
                json={"status": "resolved"},
            )
        ).status_code == 200
    async with _client(world.a) as c:
        mine = (await c.get(f"/support/tickets/{t['id']}")).json()
        assert [n["body"] for n in mine["notes"]] == [
            "We are looking into it"
        ]  # the internal note never shows
        assert mine["status"] == "resolved"


async def test_a_ticket_attaches_only_its_own_organizations_call(world):
    wf = await db_client.create_workflow("w", DEFINITION, world.a.id, world.org_a)
    run = await db_client.create_workflow_run(
        "r", wf.id, "twilio", world.a.id, initial_context={"direction": "inbound"}
    )
    await db_client.update_workflow_run(
        run.id,
        gathered_context={"call_status": "pipeline_error"},
        usage_info={"call_duration_seconds": 3},
    )
    own = await support.open_ticket(
        world.org_a,
        world.a.id,
        subject="bad call",
        body="please look",
        workflow_run_id=run.id,
    )
    assert own.context["call"][
        "call_status"
    ] == "pipeline_error" and "transcript" not in str(own.context)
    other = await support.open_ticket(
        world.org_b, world.b.id, subject="spy", body="try", workflow_run_id=run.id
    )
    assert other.workflow_run_id is None and other.context == {}


# ---- platform admin authorization ----------------------------------------------------------
async def test_organization_members_cannot_reach_the_platform_area(world):
    async with _client(world.a) as c:  # an organization owner is not platform staff
        for path in (
            "/superuser/platform/overview",
            "/superuser/platform/organizations",
            "/superuser/platform/plans",
            "/superuser/platform/failures",
            "/superuser/platform/support/tickets",
            "/superuser/platform/pilots",
        ):
            assert (await c.get(path)).status_code == 403, path
        assert (
            await c.put("/superuser/platform/plans/x", json={"name": "x"})
        ).status_code == 403


async def test_platform_roles_are_enforced_on_the_server(world):
    body = {"name": "Gold", "limits": {"agents": 3}}
    async with _client(await _staff(world.tag, "viewer")) as v:
        assert (await v.get("/superuser/platform/overview")).status_code == 200
        assert (
            await v.put(f"/superuser/platform/plans/{world.big}", json=body)
        ).status_code == 403
        assert (
            await v.patch(
                "/superuser/platform/support/tickets/1", json={"status": "closed"}
            )
        ).status_code == 403
    async with _client(await _staff(world.tag, "support")) as s:
        assert (await s.get("/superuser/platform/organizations")).status_code == 200
        assert (
            await s.put(f"/superuser/platform/plans/{world.big}", json=body)
        ).status_code == 403
        assert (
            await s.post(
                f"/superuser/platform/organizations/{world.org_a}/subscription",
                json={"plan_code": world.big},
            )
        ).status_code == 403
    async with _client(await _staff(world.tag, None, superuser=True)) as admin:
        assert (
            await admin.put(f"/superuser/platform/plans/{world.big}", json=body)
        ).status_code == 200
        bad = await admin.put(
            f"/superuser/platform/plans/{world.big}",
            json={"name": "x", "limits": {"agents": -1}},
        )
        assert bad.status_code == 422
        assert (
            await admin.put(
                f"/superuser/platform/plans/{world.big}",
                json={"name": "x", "limits": {"surprise": 1}},
            )
        ).status_code == 422
        r = await admin.post(
            f"/superuser/platform/organizations/{world.org_a}/subscription",
            json={"plan_code": world.big},
        )
        assert r.status_code == 200 and r.json()["plan"]["code"] == world.big
        page = (
            await admin.get(
                "/superuser/platform/organizations",
                params={"search": f"saas_org_a{world.tag}"},
            )
        ).json()
        assert page["total"] == 1 and page["items"][0]["plan_code"] == world.big
    async with db_client.async_session() as session:
        actions = (
            (
                await session.execute(
                    text(
                        "SELECT action FROM audit_events WHERE action LIKE 'platform.%' ORDER BY id DESC LIMIT 20"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert (
        "platform.plan_saved" in actions and "platform.subscription_assigned" in actions
    )


# ---- dashboard and org isolation ------------------------------------------------------------
async def test_dashboard_counts_only_this_organization_and_respects_dates(world):
    from api.db.business_context import use_business
    from api.db.crm_models import CrmContactModel

    for org, name, phone, via in (
        (world.org_a, "Lead A", "+919800000001", "agent"),
        (world.org_b, "Lead B", "+919800000002", "user"),
    ):
        business = await db_client.create_business_workspace(org, f"Biz {org}")
        with use_business(business.id):
            await db_client.crm_create(
                CrmContactModel,
                org,
                name=name,
                phone=phone,
                phone_normalized=phone,
                lifecycle="lead",
                created_via=via,
            )
    wf = await db_client.create_workflow("w", DEFINITION, world.a.id, world.org_a)
    for secs in (60, 0):
        run = await db_client.create_workflow_run("r", wf.id, "twilio", world.a.id)
        await db_client.update_workflow_run(
            run.id, usage_info={"call_duration_seconds": secs}, is_completed=True
        )
    async with _client(world.a) as c:
        d = (await c.get("/organizations/dashboard")).json()
        assert d["crm"]["leads"] == 1 and d["crm"]["leads_by_agent"] == 1
        assert (
            d["calls"]["total"] == 2
            and d["calls"]["answered"] == 1
            and d["calls"]["missed"] == 1
        )
        assert d["calls"]["agents"][0]["calls"] == 2
        future = (datetime.now(UTC) + timedelta(days=5)).isoformat()
        far = (datetime.now(UTC) + timedelta(days=9)).isoformat()
        empty = (
            await c.get(
                "/organizations/dashboard", params={"start": future, "end": far}
            )
        ).json()
        assert empty["calls"]["total"] == 0 and empty["crm"]["leads"] == 0
        assert (
            await c.get(
                "/organizations/dashboard", params={"start": far, "end": future}
            )
        ).status_code == 422
    async with _client(world.b) as c:
        d = (await c.get("/organizations/dashboard")).json()
        assert d["crm"]["leads"] == 1 and d["calls"]["total"] == 0


# ---- pilots, onboarding, preflight ----------------------------------------------------------
async def test_pilot_tracking_feedback_and_export(world):
    async with _client(await _staff(world.tag, None, superuser=True)) as admin:
        assert (
            await admin.put(
                f"/superuser/platform/pilots/{world.org_a}",
                json={"template": "gym", "stage": "onboarding"},
            )
        ).status_code == 200
        check = (
            await admin.get(f"/superuser/platform/pilots/{world.org_a}/gym-checklist")
        ).json()
        assert (
            check["total"] >= 10 and check["done"] < check["total"]
        )  # nothing is pre-ticked
        assert (
            await admin.get(f"/superuser/platform/pilots/{world.org_b}/gym-checklist")
        ).status_code == 404
    async with _client(world.a) as c:
        r = await c.post(
            "/support/feedback",
            json={"kind": "issue", "title": "Slots missing", "severity": "high"},
        )
        assert r.status_code == 201
    async with _client(await _staff(world.tag, None, superuser=True)) as admin:
        items = (
            await admin.get(
                "/superuser/platform/pilot-items",
                params={"organization_id": world.org_a},
            )
        ).json()
        assert items[0]["status"] == "open"
        done = await admin.patch(
            f"/superuser/platform/pilot-items/{items[0]['id']}",
            json={"status": "resolved", "resolution": "fixed"},
        )
        assert done.status_code == 200
        rows = (await admin.get("/superuser/platform/pilots")).json()
        mine = next(r for r in rows if r["organization_id"] == world.org_a)
        assert (
            mine["resolved_issues"] == 1
            and mine["open_issues"] == 0
            and mine["calls"] == 0
        )
        csv_text = (await admin.get("/superuser/platform/pilots/export.csv")).text
        assert "organization" in csv_text.splitlines()[0]
    assert pilot.to_csv([{"a": "=1+1"}]).splitlines()[1] == "'=1+1"


async def test_onboarding_progress_is_derived_and_resumable(world):
    before = onboarding_checklist.build_checklist(
        await onboarding_checklist.gather_facts(world.org_a)
    )
    assert before["percent"] < 100 and any(
        i["key"] == "template" and not i["done"] for i in before["items"]
    )
    from api.db.business_context import use_business
    from api.services.crm import templates

    business = await db_client.create_business_workspace(world.org_a, "Gym Biz")
    with use_business(business.id):
        await templates.install(world.org_a, "gym", world.a.id)
        await templates.install(
            world.org_a, "gym", world.a.id
        )  # installing twice adds nothing new
    after = onboarding_checklist.build_checklist(
        await onboarding_checklist.gather_facts(world.org_a)
    )
    assert next(i for i in after["items"] if i["key"] == "template")["done"]
    assert after["percent"] > before["percent"]
    other = onboarding_checklist.build_checklist(
        await onboarding_checklist.gather_facts(world.org_b)
    )
    assert not next(i for i in other["items"] if i["key"] == "template")[
        "done"
    ]  # not shared across organizations


async def test_preflight_lists_what_is_missing_and_is_organization_scoped(world):
    wf = await db_client.create_workflow("w", DEFINITION, world.a.id, world.org_a)
    async with _client(world.a) as c:
        r = (await c.get(f"/onboarding/preflight/{wf.id}")).json()
        assert r["ready"] is False
        failing = {c_["key"] for c_ in r["checks"] if c_["required"] and not c_["ok"]}
        assert {"number", "tested"} <= failing  # no number routed and never tried
        assert next(c_ for c_ in r["checks"] if c_["key"] == "published")["ok"]
    async with _client(world.b) as c:
        assert (await c.get(f"/onboarding/preflight/{wf.id}")).status_code == 404
