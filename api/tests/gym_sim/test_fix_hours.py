"""Opening hours and holidays: saved through the screen's API, validated, and answered by the agent from the
same settings (no second schedule)."""

from datetime import date, timedelta

import pytest

from api.services.workflow.tools import crm as crm_tool
from api.tests.gym_sim.fixfix import api, fx, gym  # noqa: F401
from api.tests.gym_sim.test_fix_tools import agent, tool  # noqa: F401

pytestmark = pytest.mark.real_permissions

WEEK = {
    "mon": "05:00-11:00,16:00-23:00",
    "tue": "05:00-23:00",
    "wed": "05:00-23:00",
    "thu": "05:00-23:00",
    "fri": "05:00-23:00",
    "sat": "05:00-23:00",
    "sun": "06:00-12:00",
}


def next_weekday(n):
    d = date.today() + timedelta(days=1)
    while d.weekday() != n:
        d += timedelta(days=1)
    return d


async def test_hours_round_trip_and_the_agent_answers_from_them(agent):
    a = agent
    owner, url = a.gym.owner, f"/businesses/{a.fx.gym}/hours"
    empty = (await owner.get(url)).json()
    assert empty["hours"] == {} and empty["holidays"] == [] and empty["timezone"]

    diwali = next_weekday(2)
    closure = next_weekday(4)
    body = {
        "hours": WEEK,
        "holidays": [
            {"day": diwali.isoformat(), "hours": "closed", "note": "Diwali"},
            {
                "day": closure.isoformat(),
                "until": (closure + timedelta(days=2)).isoformat(),
                "hours": "08:00-10:00",
                "note": "Renovation",
            },
        ],
    }
    saved = await owner.put(url, json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["hours"]["mon"] == "05:00-11:00,16:00-23:00"
    assert (
        await owner.get(url)
    ).json() == saved.json()  # what the screen reloads is what was stored

    run = lambda d: crm_tool.run_crm_operation(
        tool(), "business_info", {"date": d.isoformat()}, a.ctx
    )  # noqa: E731
    assert (await run(next_weekday(0)))[
        "hours"
    ] == "05:00-11:00,16:00-23:00"  # two shifts on Monday
    assert (await run(next_weekday(6) + timedelta(days=7)))[
        "hours"
    ] == "06:00-12:00"  # a Sunday outside the closure
    off = await run(diwali)
    assert off["hours"] == "closed" and off["holiday"] == "Diwali"
    for i in range(3):  # every day of the closure, not just the first
        got = await run(closure + timedelta(days=i))
        assert got["hours"] == "08:00-10:00" and got["holiday"] == "Renovation"
    assert (await run(closure + timedelta(days=3)))["hours"] != "08:00-10:00"


@pytest.mark.parametrize(
    "hours",
    [
        {"mon": "11:00-05:00"},  # closes before it opens
        {"mon": "05:00-12:00,11:00-14:00"},  # overlapping shifts
        {"mon": "5-11"},  # not HH:MM
        {"funday": "05:00-06:00"},  # not a day
        {"mon": "05:00-24:30"},
    ],
)
async def test_bad_hours_are_refused(gym, hours):
    r = await gym.owner.put(
        f"/businesses/{gym.fx.gym}/hours", json={"hours": hours, "holidays": []}
    )
    assert r.status_code == 422


async def test_bad_holidays_are_refused(gym):
    url = f"/businesses/{gym.fx.gym}/hours"
    d = date.today() + timedelta(days=5)
    for holidays in (
        [{"day": d.isoformat(), "until": (d - timedelta(days=1)).isoformat()}],
        [
            {"day": d.isoformat()},
            {"day": (d - timedelta(days=1)).isoformat(), "until": d.isoformat()},
        ],
        [{"day": d.isoformat(), "hours": "10:00-09:00"}],
    ):
        assert (
            await gym.owner.put(url, json={"hours": {}, "holidays": holidays})
        ).status_code == 422, holidays


async def test_only_settings_managers_change_hours_and_others_can_read(gym):
    url = f"/businesses/{gym.fx.gym}/hours"
    for c in (gym.desk, gym.sales, gym.manager):
        assert (
            await c.put(url, json={"hours": {"mon": "closed"}, "holidays": []})
        ).status_code == 403
    assert (await gym.desk.get(url)).status_code == 200
    # the other business's hours are separate
    await gym.owner.put(url, json={"hours": {"mon": "05:00-23:00"}, "holidays": []})
    other = gym.api(gym.fx.owner, gym.fx.estate)
    assert (await other.get(f"/businesses/{gym.fx.estate}/hours")).json()["hours"] == {}
