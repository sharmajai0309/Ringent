"""The business clock beyond the gym: plan periods and the renewal sweep, a campaign's calling window across
time zones and midnight, and overdue follow-ups. The host clock is never changed; payment and provider
timestamps are not touched (the ledger keeps its real created_at)."""

import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from api.db import db_client
from api.services import clock
from api.services.campaign.campaign_orchestrator import CampaignOrchestrator
from api.services.platform import plans
from api.tests.gym_sim.fixfix import api, fx, gym  # noqa: F401

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


@pytest.fixture
async def org(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    user, _ = await db_client.get_or_create_user_by_provider_id(
        f"gymsim-fix-clk-u{tag}"
    )
    o, _ = await db_client.get_or_create_organization_by_provider_id(
        f"gymsim-fix-clk-o{tag}", user.id
    )
    made = SimpleNamespace(id=o.id, code=f"clk{tag}")
    yield made
    async with db_client.async_session() as s:
        for t in ("subscription_events", "organization_subscriptions", "usage_events"):
            await s.execute(
                text(f"DELETE FROM {t} WHERE organization_id=:o"), {"o": made.id}
            )
        await s.execute(
            text("DELETE FROM billing_plans WHERE code=:c"), {"c": made.code}
        )
        await s.commit()


async def test_a_plan_period_starts_ends_and_renews_on_the_virtual_clock(org):
    await db_client.save_plan(
        org.code, name="Clock", price_minor=None, limits={"included_minutes": 10}
    )
    jan31 = datetime(
        2026, 1, 31, 23, 30, tzinfo=IST
    )  # month end, late evening in India (18:00 UTC)
    with clock.virtual_time(jan31):
        sub = await plans.change_plan(org.id, org.code, None, as_platform=True)
    assert sub.current_period_start == jan31.astimezone(UTC)
    assert sub.current_period_end == jan31.astimezone(UTC) + timedelta(
        days=30
    )  # 2 Mar, not "31 Feb"
    end = sub.current_period_end
    with clock.virtual_time(end - timedelta(minutes=1)):
        assert (
            plans.in_force(sub)
            and plans.period_bounds(sub)[0] == sub.current_period_start
        )
        assert (await plans.process_due_subscriptions())["renewed"] == 0  # not due yet
    with clock.virtual_time(end + timedelta(minutes=1)):
        counts = await plans.process_due_subscriptions()
    assert counts["renewed"] == 1
    renewed, _ = await plans.entitlement(org.id)
    assert (
        renewed.current_period_start == end
        and renewed.current_period_end == end + timedelta(days=30)
    )
    with clock.virtual_time(end + timedelta(minutes=2)):
        assert (await plans.process_due_subscriptions())[
            "renewed"
        ] == 0  # the sweep is safe to run twice


async def test_grace_ends_on_the_virtual_clock(org):
    await db_client.save_plan(org.code, name="Clock", price_minor=None, limits={})
    start = datetime(2026, 3, 1, 9, tzinfo=IST)
    with clock.virtual_time(start):
        sub = await plans.change_plan(org.id, org.code, None, as_platform=True)
    sub.status = plans.PAST_DUE
    edge = sub.current_period_end + timedelta(days=plans.GRACE_DAYS)
    with clock.virtual_time(edge - timedelta(seconds=1)):
        assert plans.in_force(sub)
    with clock.virtual_time(edge):
        assert not plans.in_force(sub)


def _campaign(slots, tz="Asia/Kolkata"):
    return SimpleNamespace(
        id=1,
        orchestrator_metadata={
            "schedule_config": {"enabled": True, "timezone": tz, "slots": slots}
        },
    )


def test_a_campaign_calls_only_inside_its_window_in_its_own_time_zone():
    orch = CampaignOrchestrator(redis_client=None)
    weekdays = _campaign(
        [
            {"day_of_week": d, "start_time": "09:00", "end_time": "18:00"}
            for d in range(5)
        ]
    )
    monday = datetime(2026, 11, 2, tzinfo=IST)  # a Monday
    cases = [
        (monday.replace(hour=9), True),
        (monday.replace(hour=17, minute=59), True),
        (monday.replace(hour=18), False),  # the end is exclusive
        (monday.replace(hour=8, minute=59), False),
        (monday - timedelta(hours=1), False),  # Sunday 23:00
        # 03:45 UTC on Monday is 09:15 in India: the business's day and hour decide, not the server's
        (datetime(2026, 11, 2, 3, 45, tzinfo=UTC), True),
        # 20:00 UTC on Sunday is already Monday 01:30 in India: outside the window
        (datetime(2026, 11, 1, 20, 0, tzinfo=UTC), False),
    ]
    for moment, expected in cases:
        with clock.virtual_time(moment):
            assert orch._is_within_schedule(weekdays) is expected, moment
    # the same instant in a campaign set to London time
    london = _campaign(
        [{"day_of_week": 0, "start_time": "09:00", "end_time": "18:00"}],
        tz="Europe/London",
    )
    with clock.virtual_time(datetime(2026, 11, 2, 3, 45, tzinfo=UTC)):
        assert orch._is_within_schedule(london) is False
    with clock.virtual_time(datetime(2026, 11, 2, 9, 30, tzinfo=UTC)):
        assert orch._is_within_schedule(london) is True


@pytest.mark.real_permissions
async def test_follow_ups_become_overdue_on_the_virtual_clock(gym):
    contact = (
        await gym.owner.post(
            "/crm/contacts",
            json={"name": "Remind Me", "phone": "9876540301", "lifecycle": "lead"},
        )
    ).json()["id"]
    due = datetime(2026, 12, 31, 18, tzinfo=IST)
    r = await gym.owner.post(
        "/crm/tasks",
        json={
            "title": "Call back about renewal",
            "contact_id": contact,
            "due_at": due.isoformat(),
        },
    )
    assert r.status_code in (200, 201), r.text
    with clock.virtual_time(due - timedelta(minutes=1)):
        assert (await gym.owner.get("/crm/tasks?overdue=true")).json()["total"] == 0
    with clock.virtual_time(due + timedelta(minutes=1)):
        assert [
            t["title"]
            for t in (await gym.owner.get("/crm/tasks?overdue=true")).json()["items"]
        ] == ["Call back about renewal"]
    # across the year boundary in UTC (31 Dec 18:00 IST = 12:30 UTC) nothing shifts by a day
    with clock.virtual_time(datetime(2027, 1, 1, 0, 0, tzinfo=IST)):
        assert (await gym.owner.get("/crm/tasks?overdue=true")).json()["total"] == 1


def test_real_time_is_used_when_nothing_is_pinned():
    a = clock.now()
    assert abs((datetime.now(UTC) - a).total_seconds()) < 5 and not clock.is_virtual()
