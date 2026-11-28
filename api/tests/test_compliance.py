"""Do-not-call list, calling hours and phone normalization."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import do_not_call as dnc_routes
from api.schemas.organization_preferences import OrganizationPreferences
from api.services.auth.depends import get_user_with_selected_organization
from api.services.compliance import calling_hours as calling_hours_module
from api.services.compliance import do_not_call as dnc
from api.services.compliance.calling_hours import (
    calling_hours_open,
    is_within_calling_hours,
)
from api.services.compliance.phone import customer_phone_number, normalize_phone_number


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("+91 98765 43210", "+919876543210"),
        ("9876543210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("0091-98765-43210", "+919876543210"),
        ("+1 (415) 555-0100", "+14155550100"),
        ("sip:+919876543210@pbx.example.com", "+919876543210"),
        ("tel:+919876543210", "+919876543210"),
        ("12345", None),
        ("", None),
        (None, None),
        ("not a number", None),
        ("+1234567890123456", None),
    ],
)
def test_normalize_phone_number(raw, expected):
    assert normalize_phone_number(raw) == expected


def test_customer_number_depends_on_direction():
    assert (
        customer_phone_number(
            {
                "provider": "exotel",
                "direction": "inbound",
                "caller_number": "9876543210",
                "called_number": "+911140000000",
            }
        )
        == "+919876543210"
    )
    assert (
        customer_phone_number(
            {
                "provider": "twilio",
                "direction": "outbound",
                "caller_number": "+911140000000",
                "called_number": "9876543210",
            }
        )
        == "+919876543210"
    )
    assert (
        customer_phone_number({"provider": "plivo", "phone_number": "9876543210"})
        == "+919876543210"
    )
    assert customer_phone_number({}) is None


@pytest.mark.parametrize("provider", [None, "smallwebrtc", "webrtc", "textchat"])
def test_web_and_chat_numbers_are_never_trusted(provider):
    """Widget and chat visitors set their own context; a number there is
    unverified and must not receive messages or land on the DND list."""
    context = {
        "direction": "outbound",
        "called_number": "9876543210",
        "caller_number": "9876543210",
        "phone_number": "9876543210",
    }
    if provider:
        context["provider"] = provider
    assert customer_phone_number(context) is None


IST_10AM = datetime(2026, 10, 7, 4, 30, tzinfo=timezone.utc)  # 10:00 IST
IST_9PM = datetime(2026, 10, 7, 15, 30, tzinfo=timezone.utc)  # 21:00 IST
IST_8_59AM = datetime(2026, 10, 7, 3, 29, tzinfo=timezone.utc)  # 08:59 IST


@pytest.mark.parametrize(
    "now,inside",
    [(IST_10AM, True), (IST_9PM, False), (IST_8_59AM, False)],
)
def test_trai_window_in_ist(now, inside):
    assert (
        is_within_calling_hours(
            now, start="09:00", end="21:00", timezone="Asia/Kolkata"
        )
        is inside
    )


def test_window_crossing_midnight():
    late = datetime(2026, 10, 7, 17, 0, tzinfo=timezone.utc)  # 22:30 IST
    assert is_within_calling_hours(
        late, start="22:00", end="06:00", timezone="Asia/Kolkata"
    )
    assert not is_within_calling_hours(
        IST_10AM, start="22:00", end="06:00", timezone="Asia/Kolkata"
    )


def test_invalid_timezone_falls_back_to_ist():
    assert is_within_calling_hours(
        IST_10AM, start="09:00", end="21:00", timezone="Mars/Base"
    )


@pytest.mark.asyncio
async def test_calling_hours_follow_preferences(monkeypatch):
    prefs = OrganizationPreferences(timezone="Asia/Kolkata")
    monkeypatch.setattr(
        calling_hours_module,
        "get_organization_preferences",
        AsyncMock(return_value=prefs),
    )
    assert await calling_hours_open(1, now=IST_10AM) is True
    assert await calling_hours_open(1, now=IST_9PM) is False

    prefs.calling_hours_enabled = False
    assert await calling_hours_open(1, now=IST_9PM) is True


def test_calling_hours_default_on_with_trai_window():
    prefs = OrganizationPreferences()
    assert prefs.calling_hours_enabled is True
    assert (prefs.calling_hours_start, prefs.calling_hours_end) == ("09:00", "21:00")


def test_calling_hours_reject_bad_times():
    with pytest.raises(ValueError):
        OrganizationPreferences(calling_hours_start="9am")


@pytest.mark.asyncio
async def test_is_do_not_call_normalizes_before_lookup(monkeypatch):
    lookup = AsyncMock(return_value=True)
    monkeypatch.setattr(dnc.db_client, "is_do_not_call_number", lookup)

    assert await dnc.is_do_not_call(42, "098765 43210") is True
    lookup.assert_awaited_once_with(42, "+919876543210")


@pytest.mark.asyncio
async def test_invalid_number_is_never_on_the_list(monkeypatch):
    lookup = AsyncMock(return_value=True)
    monkeypatch.setattr(dnc.db_client, "is_do_not_call_number", lookup)
    assert await dnc.is_do_not_call(42, "abc") is False
    lookup.assert_not_awaited()


@pytest.mark.asyncio
async def test_add_reports_invalid_numbers(monkeypatch):
    add = AsyncMock(return_value=1)
    monkeypatch.setattr(dnc.db_client, "add_do_not_call_numbers", add)

    added, invalid = await dnc.add_to_do_not_call(
        42, ["9876543210", "oops"], source="manual"
    )

    assert (added, invalid) == (1, ["oops"])
    assert add.await_args.args == (42, ["+919876543210"])


def _run(gathered, initial=None):
    return SimpleNamespace(
        gathered_context=gathered,
        initial_context=initial
        or {
            "provider": "twilio",
            "direction": "outbound",
            "called_number": "9876543210",
        },
    )


@pytest.mark.parametrize(
    "gathered,expect_added",
    [
        ({"call_disposition": "do_not_call"}, True),
        ({"call_disposition": "Do_Not_Call"}, True),
        ({"call_disposition": "x", "mapped_call_disposition": "DNC"}, True),
        ({"call_disposition": "interested"}, False),
        ({}, False),
    ],
)
@pytest.mark.asyncio
async def test_opt_out_disposition_adds_the_customer(
    monkeypatch, gathered, expect_added
):
    monkeypatch.setattr(
        dnc.db_client,
        "get_workflow_run_with_context",
        AsyncMock(return_value=(_run(gathered), 42)),
    )
    add = AsyncMock(return_value=1)
    monkeypatch.setattr(dnc.db_client, "add_do_not_call_numbers", add)

    assert await dnc.record_opt_out_from_run(7) is expect_added
    if expect_added:
        assert add.await_args.args == (42, ["+919876543210"])
        assert add.await_args.kwargs["source"] == "call"
        assert add.await_args.kwargs["workflow_run_id"] == 7
    else:
        add.assert_not_awaited()


@pytest.mark.asyncio
async def test_opt_out_on_inbound_call_uses_the_caller(monkeypatch):
    run = _run(
        {"call_disposition": "do_not_call"},
        {
            "provider": "exotel",
            "direction": "inbound",
            "caller_number": "+14155550100",
            "called_number": "+911140000000",
        },
    )
    monkeypatch.setattr(
        dnc.db_client,
        "get_workflow_run_with_context",
        AsyncMock(return_value=(run, 42)),
    )
    add = AsyncMock(return_value=1)
    monkeypatch.setattr(dnc.db_client, "add_do_not_call_numbers", add)

    await dnc.record_opt_out_from_run(7)
    assert add.await_args.args == (42, ["+14155550100"])


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(dnc_routes.router)
    app.dependency_overrides[get_user_with_selected_organization] = lambda: (
        SimpleNamespace(id=1, selected_organization_id=42)
    )
    return TestClient(app)


def test_csv_import_reads_phone_number_column(monkeypatch, client):
    add = AsyncMock(return_value=2)
    monkeypatch.setattr(dnc.db_client, "add_do_not_call_numbers", add)
    csv = "name,phone_number\nAsha,9876543210\nRavi,+91 98765 43211\nBad,xyz\n"

    response = client.post(
        "/organizations/do-not-call/import",
        files={"file": ("dnc.csv", csv.encode(), "text/csv")},
    )

    assert response.status_code == 200
    assert response.json() == {"added": 2, "invalid": ["xyz"]}
    assert add.await_args.args == (42, ["+919876543210", "+919876543211"])
    assert add.await_args.kwargs["source"] == "import"


def test_csv_import_without_header_uses_first_column(monkeypatch, client):
    add = AsyncMock(return_value=2)
    monkeypatch.setattr(dnc.db_client, "add_do_not_call_numbers", add)

    response = client.post(
        "/organizations/do-not-call/import",
        files={"file": ("dnc.csv", b"9876543210,x\n9876543211,y\n", "text/csv")},
    )

    assert response.status_code == 200
    assert add.await_args.args[1] == ["+919876543210", "+919876543211"]


def test_csv_import_rejects_empty_file(client):
    response = client.post(
        "/organizations/do-not-call/import",
        files={"file": ("dnc.csv", b"phone_number\n", "text/csv")},
    )
    assert response.status_code == 400


def test_delete_is_scoped_to_the_organization(monkeypatch, client):
    delete = AsyncMock(return_value=False)
    monkeypatch.setattr(dnc_routes.db_client, "delete_do_not_call_number", delete)

    response = client.delete("/organizations/do-not-call/5")

    assert response.status_code == 404
    delete.assert_awaited_once_with(42, 5)


def test_list_searches_by_digits(monkeypatch, client):
    listing = AsyncMock(return_value=([], 0))
    monkeypatch.setattr(dnc_routes.db_client, "list_do_not_call_numbers", listing)

    response = client.get("/organizations/do-not-call", params={"search": "+91 987"})

    assert response.status_code == 200
    assert listing.await_args.kwargs["search"] == "91987"


@pytest.mark.real_calling_hours
@pytest.mark.asyncio
async def test_campaign_batches_wait_for_calling_hours(monkeypatch):
    from api.services.campaign import campaign_orchestrator

    orchestrator = campaign_orchestrator.CampaignOrchestrator(AsyncMock())
    campaign = SimpleNamespace(
        id=5, organization_id=42, state="running", orchestrator_metadata=None
    )
    monkeypatch.setattr(
        campaign_orchestrator.db_client,
        "get_campaign_by_id",
        AsyncMock(return_value=campaign),
    )
    hours = AsyncMock(return_value=False)
    monkeypatch.setattr(campaign_orchestrator, "calling_hours_open", hours)
    enqueue = AsyncMock()
    monkeypatch.setattr(campaign_orchestrator, "enqueue_job", enqueue)

    await orchestrator._schedule_next_batch(5)

    hours.assert_awaited_once_with(42)
    enqueue.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_lookup_normalizes_and_drops_invalid(monkeypatch):
    lookup = AsyncMock(return_value={"+919876543210"})
    monkeypatch.setattr(dnc.db_client, "get_do_not_call_numbers", lookup)

    blocked = await dnc.do_not_call_numbers(
        42, ["9876543210", None, "bad", "+1 415 555 0100"]
    )

    assert blocked == {"+919876543210"}
    lookup.assert_awaited_once_with(42, ["+919876543210", "+14155550100"])
