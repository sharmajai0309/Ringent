import pytest

from api.services.billing import costs
from api.services.billing.costs import cost_breakdown

# Real call 101: 115 s on DeepSeek, Deepgram (monolingual) and Sarvam.
CALL_101 = {
    "llm": {
        "OpenAILLMService#0|||deepseek-chat": {
            "prompt_tokens": 21206,
            "completion_tokens": 345,
            "cache_read_input_tokens": 17408,
        }
    },
    "tts": {"SarvamTTSService#0|||bulbul:v3": 707},
    "stt": {"DeepgramSTTService#0|||nova-3-general": 110.8},
    "call_duration_seconds": 115,
}


def test_call_101_costs_about_3_rupees_45():
    c = cost_breakdown(CALL_101)
    assert c["tts"] == pytest.approx(212.1)  # 707 chars at ₹30 per 10k
    assert c["stt"] == pytest.approx(119.4, abs=0.1)  # 1.85 min at $0.0077
    assert c["llm"] == pytest.approx(13.9, abs=0.1)
    assert c["total"] == pytest.approx(c["llm"] + c["stt"] + c["tts"], abs=0.02)
    assert c["unpriced"] == []
    assert "telephony" not in c


def test_cached_tokens_are_priced_at_the_cached_rate():
    def llm(cached):
        usage = {
            "llm": {
                "x|||deepseek-chat": {
                    "prompt_tokens": 1_000_000,
                    "cache_read_input_tokens": cached,
                }
            }
        }
        return cost_breakdown(usage)["llm"]

    rate = costs.RATES["llm"]["deepseek-chat"]
    assert llm(0) == pytest.approx(rate["input"], abs=0.01)
    assert llm(1_000_000) == pytest.approx(rate["cached"], abs=0.01)


def test_an_unknown_model_is_listed_not_counted_as_free():
    c = cost_breakdown(
        {
            "llm": {"x|||mystery-model": {"prompt_tokens": 10}},
            "tts": {"y|||new-voice": 50},
        }
    )
    assert c["unpriced"] == ["mystery-model", "new-voice"]
    assert c["total"] == 0


def test_telephony_is_added_when_known():
    c = cost_breakdown({}, telephony_minor=40.0)
    assert c["telephony"] == 40.0 and c["total"] == 40.0


def test_env_override_replaces_a_rate(monkeypatch):
    monkeypatch.setenv("BILLING_PROVIDER_PRICES", '{"tts": {"bulbul:v3": 1500}}')
    assert costs._load_rates()["tts"]["bulbul:v3"] == 1500
    monkeypatch.setenv("BILLING_PROVIDER_PRICES", "not json")
    assert costs._load_rates()["tts"]["bulbul:v3"] == 3000


async def _recorded(run):
    from unittest.mock import AsyncMock, patch

    from api.db import db_client
    from api.services.billing.costs import record_run_cost

    with patch.object(db_client, "update_workflow_run", new=AsyncMock()) as update:
        out = await record_run_cost(run)
    assert update.await_args.kwargs["cost_info"] == out
    return out


def _run(tier, extra=None):
    from types import SimpleNamespace

    return SimpleNamespace(
        id=1,
        usage_info=CALL_101,
        cost_info={"call_duration_seconds": 115},
        extra={"billing_tier": tier, **(extra or {})},
        definition_id=None,
        workflow=SimpleNamespace(organization_id=1),
    )


async def test_a_managed_run_records_our_cost_and_keeps_old_keys():
    out = await _recorded(_run("managed", {"telephony_cost_minor": 20.0}))
    assert out["our_cost_minor"]["total"] == pytest.approx(345.4, abs=0.2)
    assert out["telephony_minor"] == 20.0
    assert "telephony" not in out["our_cost_minor"]  # the number owner pays the line
    assert out["call_duration_seconds"] == 115


async def test_a_byok_run_costs_us_nothing():
    out = await _recorded(_run("byok"))
    assert out["billing_tier"] == "byok" and out["our_cost_minor"] is None


@pytest.mark.parametrize("costed", [False, True])
async def test_plivo_cost_is_kept_whether_it_arrives_before_or_after_costing(costed):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from api.db import db_client
    from api.services.billing.costs import USD_INR, record_telephony_cost

    cost_info = {"billing_tier": "managed"} if costed else {}
    update = AsyncMock(return_value=SimpleNamespace(cost_info=cost_info))
    with patch.object(db_client, "update_workflow_run", new=update):
        await record_telephony_cost(7, 0.00238)
    minor = round(0.00238 * USD_INR * 100, 2)
    assert update.await_args_list[0].kwargs["extra"] == {"telephony_cost_minor": minor}
    assert update.await_count == (2 if costed else 1)
    if costed:
        assert update.await_args.kwargs["cost_info"]["telephony_minor"] == minor


async def test_spend_is_grouped_by_tier_and_charged_per_run(db_session):
    import uuid
    from datetime import UTC, datetime, timedelta

    slug = uuid.uuid4().hex
    user, _ = await db_session.get_or_create_user_by_provider_id(f"spend-{slug}")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"spend-org-{slug}", user.id
    )
    workflow = await db_session.create_workflow(
        name=slug,
        workflow_definition={"nodes": [], "edges": []},
        user_id=user.id,
        organization_id=org.id,
    )
    runs = [
        await db_session.create_workflow_run(
            name=f"{slug}-{i}",
            workflow_id=workflow.id,
            mode="twilio",
            user_id=user.id,
            organization_id=org.id,
        )
        for i in range(3)
    ]
    await db_session.ensure_wallet(org.id, signup_credit_minor=10_000)
    for run, tier, amount in zip(runs, ["managed", "managed", "byok"], [400, 200, 100]):
        await db_session.apply_ledger_entry(
            organization_id=org.id,
            entry_type="debit",
            origin="call",
            amount_minor=-amount,
            workflow_run_id=run.id,
            billable_seconds=60,
            meta={"billing_tier": tier},
        )

    spend = await db_session.spend_by_type(
        organization_id=org.id, start_at=datetime.now(UTC) - timedelta(days=1)
    )
    by_tier = {row["billing_tier"]: row for row in spend}
    assert (
        by_tier["managed"]["amount_minor"] == 600 and by_tier["managed"]["count"] == 2
    )
    assert by_tier["managed"]["seconds"] == 120
    assert by_tier["byok"]["amount_minor"] == 100
    assert "signup" not in {row["origin"] for row in spend}  # credits are not spend

    charged = await db_session.charged_minor_by_run(
        [r.id for r in runs] + [999_999_999]
    )
    assert charged == {runs[0].id: 400, runs[1].id: 200, runs[2].id: 100}


async def test_cost_report_adds_up_per_user_organization_and_platform(monkeypatch):
    from unittest.mock import AsyncMock

    from api.db import db_client
    from api.routes.superuser import get_cost_report

    def row(org, user, total, charged, **extra):
        return {
            "organization_id": org,
            "organization_name": f"org {org}",
            "user_id": user,
            "email": None,
            "balance_minor": 5000,
            "runs": 2,
            "text_chats": 1,
            "call_seconds": 120.0,
            "our_llm": 10.0,
            "our_stt": 50.0,
            "our_tts": total - 60.0,
            "our_total": total,
            "telephony": 40.0,
            "managed_runs": 2,
            "unpriced_runs": 0,
            "uncosted_runs": 0,
            "charged": charged,
            **extra,
        }

    monkeypatch.setattr(
        db_client,
        "cost_report",
        AsyncMock(
            return_value=[
                row(1, 10, 300.0, 800),
                row(1, 11, 100.0, 0, uncosted_runs=1),
                row(2, 20, 500.0, 400),
            ]
        ),
    )
    report = await get_cost_report(month="2026-12", _=None)

    assert report.month == "2026-12"
    end = db_client.cost_report.await_args.kwargs["end_at"]
    assert (end.year, end.month) == (2027, 1)
    assert report.platform.our_cost == 9.0 and report.platform.charged == 12.0
    assert report.platform.margin == 3.0 and report.platform.uncosted_runs == 1
    org1, org2 = sorted(report.organizations, key=lambda o: o.organization_id)
    assert (org1.our_cost, org1.charged, org1.margin, org1.balance) == (
        4.0,
        8.0,
        4.0,
        50.0,
    )
    assert [u.user_id for u in org1.users] == [10, 11] and org1.users[1].margin == -1.0
    assert org2.margin == -1.0  # loses money: charged ₹4, cost ₹5
    assert report.organizations[0].organization_id == 2  # most expensive first
    assert org1.call_minutes == 4.0 and org1.telephony == 0.8


def test_backfill_reads_the_last_plivo_charge_from_the_logs():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "backfill_run_costs.py"
    spec = importlib.util.spec_from_file_location("backfill_run_costs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    logs = {
        "telephony_status_callbacks": [
            {"status": "ringing"},
            {"TotalCost": "0.00238"},
            {"TotalCost": "bad"},
        ]
    }
    assert module._plivo_cost_usd(logs) == 0.00238
    assert module._plivo_cost_usd({}) is None


def test_deepseek_costs_half_outside_its_peak_hours():
    from datetime import UTC, datetime

    usage = {"llm": {"x|||deepseek-chat": {"prompt_tokens": 1_000_000}}}
    peak = cost_breakdown(usage, at=datetime(2026, 11, 2, 7, tzinfo=UTC))[
        "llm"
    ]  # Monday 07:00 UTC
    night = cost_breakdown(usage, at=datetime(2026, 11, 2, 18, tzinfo=UTC))["llm"]
    sunday = cost_breakdown(usage, at=datetime(2026, 11, 1, 7, tzinfo=UTC))["llm"]
    assert (
        peak == cost_breakdown(usage)["llm"]
        and night == peak / 2
        and sunday == peak / 2
    )
    groq = {"llm": {"x|||openai/gpt-oss-120b": {"prompt_tokens": 1000}}}
    assert cost_breakdown(
        groq, at=datetime(2026, 11, 2, 18, tzinfo=UTC)
    ) == cost_breakdown(groq)
