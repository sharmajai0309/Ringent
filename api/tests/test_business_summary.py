"""Owner dashboard numbers: calls, bookings, minutes, daily bars, recent calls."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from api.services.reports.business_summary import summarize

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 10, 23, 12, 0, tzinfo=IST)


def _run(
    run_id,
    created_at,
    duration="60",
    name="",
    phone="",
    day="",
    time="",
    flagged_at=None,
    flag_note=None,
):
    return {
        "id": run_id,
        "created_at": created_at,
        "duration": duration,
        "name": name,
        "phone": phone,
        "day": day,
        "time": time,
        "workflow_id": 5,
        "flagged_at": flagged_at,
        "flag_note": flag_note,
    }


def test_empty_gives_a_zero_bar_for_every_day():
    summary = summarize([], 7, IST, NOW)

    assert (summary["calls"], summary["bookings"], summary["minutes"]) == (0, 0, 0)
    assert [d["date"] for d in summary["daily"]][0] == "2026-10-17"
    assert [d["date"] for d in summary["daily"]][-1] == "2026-10-23"
    assert summary["recent"] == []


def test_booking_needs_both_day_and_time():
    runs = [
        _run(3, NOW, day="Saturday", time="5 pm", name="Asha"),
        _run(2, NOW, day="Saturday"),
        _run(1, NOW),
    ]

    summary = summarize(runs, 7, IST, NOW)

    assert (summary["calls"], summary["bookings"]) == (3, 1)
    assert [c["booked"] for c in summary["recent"]] == [True, False, False]


def test_a_late_night_utc_call_lands_on_the_owners_local_day():
    # 20:00 UTC on the 22nd is 01:30 IST on the 23rd.
    runs = [_run(1, datetime(2026, 10, 22, 20, 0, tzinfo=timezone.utc))]

    summary = summarize(runs, 7, IST, NOW)

    assert summary["daily"][-1] == {"date": "2026-10-23", "calls": 1, "bookings": 0}
    assert summary["daily"][-2]["calls"] == 0


def test_minutes_and_caller_label_survive_bad_data():
    runs = [
        _run(3, NOW, duration="90", phone="+911234567890"),
        _run(2, NOW, duration="not a number", name="Ravi", phone="+91999"),
        _run(1, NOW, duration=None),
    ]

    summary = summarize(runs, 7, IST, NOW)

    assert summary["minutes"] == 2
    assert [c["caller"] for c in summary["recent"]] == ["+911234567890", "Ravi", ""]
    assert [c["seconds"] for c in summary["recent"]] == [90, 0, 0]


def test_recent_is_capped():
    summary = summarize([_run(i, NOW) for i in range(20)], 7, IST, NOW)

    assert len(summary["recent"]) == 8
    assert summary["calls"] == 20


async def _make_user(db_session, slug: str):
    user, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", user.id
    )
    await db_session.update_user_selected_organization(user.id, org.id)
    return await db_session.get_user_by_id(user.id)


async def test_route_counts_only_this_organizations_runs(
    test_client_factory, db_session
):
    mine = await _make_user(db_session, "summary_mine")
    other = await _make_user(db_session, "summary_other")
    for user, slug in ((mine, "mine"), (other, "other")):
        workflow = await db_session.create_workflow(
            slug,
            {"nodes": [], "edges": []},
            user.id,
            user.selected_organization_id,
        )
        if slug == "mine":
            workflow_id_of_mine = workflow.id
        run = await db_session.create_workflow_run(
            slug,
            workflow.id,
            "twilio",
            user.id,
            gathered_context={
                "customer_name": "Asha",
                "appointment_day": "Saturday",
                "appointment_time": "5 pm",
            },
        )
        await db_session.update_workflow_run(
            run.id, usage_info={"call_duration_seconds": 120}
        )
        if slug == "mine":
            await db_session.update_workflow_run(
                run.id,
                annotations={
                    "flag": {"note": "rude", "flagged_at": "2026-10-23T05:00:00+00:00"}
                },
            )

    # Browser tests and text chats are not callers.
    for mode in ("smallwebrtc", "textchat"):
        await db_session.create_workflow_run(
            mode, workflow_id_of_mine, mode, mine.id, gathered_context={}
        )

    async with test_client_factory(mine) as client:
        response = await client.get(
            "/api/v1/organizations/reports/business-summary"
            "?days=7&timezone=Asia/Kolkata"
        )
        bad_zone = await client.get(
            "/api/v1/organizations/reports/business-summary?timezone=Nowhere/Land"
        )
        bad_days = await client.get(
            "/api/v1/organizations/reports/business-summary"
            "?days=31&timezone=Asia/Kolkata"
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["calls"], body["bookings"], body["minutes"]) == (1, 1, 2)
    assert body["flagged_count"] == 1 and body["flagged"][0]["note"] == "rude"
    assert body["recent"][0]["caller"] == "Asha"
    assert bad_zone.status_code == 400
    assert bad_days.status_code == 422


def test_flagged_calls_are_counted_and_the_latest_few_listed():
    runs = [
        _run(
            i,
            NOW.replace(hour=12 - i),
            name=f"Caller {i}",
            flagged_at="2026-10-23T05:00:00+00:00",
            flag_note=f"bad {i}",
        )
        for i in range(7)
    ]
    runs.insert(2, _run(99, NOW.replace(hour=1)))  # not flagged

    summary = summarize(runs, 7, IST, NOW)

    assert summary["flagged_count"] == 7
    assert [f["run_id"] for f in summary["flagged"]] == [0, 1, 2, 3, 4]
    assert summary["flagged"][0] == {
        "run_id": 0,
        "workflow_id": 5,
        "created_at": runs[0]["created_at"].isoformat(),
        "caller": "Caller 0",
        "note": "bad 0",
    }


def test_no_flags_means_an_empty_list_and_old_rows_still_work():
    row = _run(1, NOW)
    for key in ("workflow_id", "flagged_at", "flag_note"):
        row.pop(key)  # rows from before flags existed

    summary = summarize([row], 7, IST, NOW)

    assert summary["flagged_count"] == 0 and summary["flagged"] == []
