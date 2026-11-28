"""A month replayed on the virtual business clock (October 2026, entirely in the host's past): attendance,
expiry, freezes and the agent's date answers follow the virtual day. The host clock is never touched and no
row is edited by hand."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from api.services import clock
from api.tests.gym_sim.fixfix import api, fx, gym  # noqa: F401

pytestmark = pytest.mark.real_permissions
IST = ZoneInfo("Asia/Kolkata")
D1 = date(2026, 10, 1)  # virtual day 1; the host date is later than all 30 days


def at(n, hour=9):
    return datetime.combine(D1 + timedelta(days=n), time(hour), tzinfo=IST)


def test_the_clock_is_real_unless_pinned_and_never_pinned_in_production(monkeypatch):
    before = clock.now()
    assert not clock.is_virtual() and abs((clock.now() - before).total_seconds()) < 5
    with clock.virtual_time(at(3)):
        assert clock.is_virtual() and clock.today(IST) == D1 + timedelta(days=3)
    assert not clock.is_virtual()
    with pytest.raises(ValueError):
        with clock.virtual_time(datetime(2026, 10, 1)):
            pass
    monkeypatch.setattr("api.constants.ENVIRONMENT", "production")
    with pytest.raises(RuntimeError):
        with clock.virtual_time(at(0)):
            pass


async def test_a_gym_month_runs_on_virtual_days(gym):
    owner = gym.owner
    with clock.virtual_time(at(0)):
        r = await owner.post(
            "/crm/gym/members",
            json={
                "name": "Asha Rao",
                "phone": "9876540100",
                "plan_id": gym.monthly["id"],
            },
        )
        assert r.status_code == 201, r.text
        member = r.json()
        card = (await owner.get(f"/crm/gym/members/{member['contact_id']}")).json()[
            "memberships"
        ][0]
        assert (
            card["starts_on"] == "2026-10-01"
            and card["ends_on"] == "2026-10-30"
            and card["state"] == "active"
        )
    cid, mid = member["contact_id"], member["membership_id"]

    # attend on 20 of the 30 days (skip every third), checking out each time
    visits = []
    for n in range(30):
        if n % 3 == 2:
            continue
        with clock.virtual_time(at(n, 7)):
            ci = await owner.post("/crm/gym/attendance", json={"contact_id": cid})
            assert ci.status_code in (200, 201), (n, ci.text)
            visits.append(n)
        with clock.virtual_time(at(n, 8)):
            assert (
                await owner.post(f"/crm/gym/attendance/{ci.json()['id']}/check-out")
            ).status_code == 200

    # a second check-in on the same virtual day is refused only while the first is open
    with clock.virtual_time(at(0, 18)):
        again = await owner.post("/crm/gym/attendance", json={"contact_id": cid})
        assert again.status_code in (200, 201)  # the earlier visit was closed
        dup = await owner.post("/crm/gym/attendance", json={"contact_id": cid})
        assert dup.status_code == 409

    with clock.virtual_time(at(29)):
        summary = (
            await owner.get("/crm/gym/attendance/summary?from=2026-10-01&to=2026-10-30")
        ).json()
        per_day = {
            d["day"]: d["visits"] if "visits" in d else d.get("count")
            for d in summary["days"]
        }
        assert sum(v or 0 for v in per_day.values()) == len(visits) + 1
        assert (
            per_day["2026-10-01"] == 2 and per_day.get("2026-10-03", 0) == 0
        )  # day 3 (n=2) skipped
        day = (await owner.get("/crm/gym/attendance/day?day=2026-10-04")).json()
        assert [v["checked_in_at"][:10] for v in day["visits"]] == ["2026-10-04"]

    # expiry follows the virtual day: expiring on day 25, expired on day 31
    with clock.virtual_time(at(25)):
        assert (await owner.get(f"/crm/gym/members/{cid}")).json()["memberships"][0][
            "state"
        ] == "expiring_soon"
    with clock.virtual_time(at(31)):
        detail = (await owner.get(f"/crm/gym/members/{cid}")).json()["memberships"][0]
        assert detail["state"] == "expired"
        expired = (await owner.get("/crm/gym/members?state=expired")).json()
        assert [i["name"] for i in expired["items"]] == ["Asha Rao"]

    # a freeze asked for on virtual day 10 for days 12-15 is valid (the host date is already past all of it),
    # a freeze starting before the virtual day is refused, and approval moves the expiry by its length
    with clock.virtual_time(at(10)):
        past = await owner.post(
            f"/crm/gym/memberships/{mid}/freezes",
            json={"starts_on": "2026-10-05", "ends_on": "2026-10-07"},
        )
        assert past.status_code in (400, 409, 422)
        ok = await owner.post(
            f"/crm/gym/memberships/{mid}/freezes",
            json={
                "starts_on": "2026-10-12",
                "ends_on": "2026-10-15",
                "reason": "travel",
            },
        )
        assert ok.status_code == 201, ok.text
        # asking does not move the expiry; approving does
        assert (await owner.get(f"/crm/gym/memberships/{mid}")).json()[
            "ends_on"
        ] == "2026-10-30"
        assert (
            await owner.post(f"/crm/gym/freezes/{ok.json()['id']}/approve")
        ).status_code == 200
        cur = (await owner.get(f"/crm/gym/memberships/{mid}")).json()
        assert (
            cur["ends_on"] == "2026-11-03" and cur["freeze_allowance"]["used_days"] == 4
        )  # 30 Oct + 4 days
    # on a frozen day the member is on hold; absence is not counted as a freeze
    with clock.virtual_time(at(13)):
        assert (await owner.get(f"/crm/gym/members/{cid}")).json()["memberships"][0][
            "state"
        ] == "on_hold"
