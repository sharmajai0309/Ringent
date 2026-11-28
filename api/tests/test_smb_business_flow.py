"""The business module end to end over HTTP: Quick setup, edit, calls on the dashboard, flag.

Only the calls out to Plivo are replaced; the routes, the database and the agent
template are the real ones.
"""

import pytest

from api.services.telephony import registry
from api.services.telephony.base import ProviderSyncResult
from api.services.telephony.providers.plivo.provider import PlivoProvider

PLIVO = {"auth_id": "MAXXXX", "auth_token": "token", "phone_number": "+918012345678"}


@pytest.fixture
def no_plivo_network(monkeypatch):
    spec = registry.get("plivo")
    original = spec.preprocess_credentials_on_save

    async def fake_preprocess(credentials, existing_credentials=None):
        return {**credentials, "application_id": "app-1"}

    object.__setattr__(spec, "preprocess_credentials_on_save", fake_preprocess)

    async def ok(self, *args, **kwargs):
        return ProviderSyncResult(ok=True)

    for name in ("validate_phone_number", "link_number", "configure_inbound"):
        monkeypatch.setattr(PlivoProvider, name, ok)
    yield
    object.__setattr__(spec, "preprocess_credentials_on_save", original)


async def _make_user(db_session, slug: str):
    user, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", user.id
    )
    await db_session.update_user_selected_organization(user.id, org.id)
    return await db_session.get_user_by_id(user.id)


def _setup_body(**extra):
    return {
        "business_name": "Glow Salon",
        "business_type": "salon",
        "language": "en",
        "plivo": PLIVO,
        "owner_email": "owner@example.com",
        "owner_phone": "98765 43210",
        "hours": {
            "days": [0, 1, 2, 3, 4, 5],
            "open_time": "10:00",
            "close_time": "19:00",
        },
        "faqs": [{"question": "Do you take UPI?", "answer": "Yes, cards and UPI."}],
        **extra,
    }


async def test_setup_edit_call_flag_and_dashboard(
    test_client_factory, db_session, no_plivo_network
):
    user = await _make_user(db_session, "flow_a")
    async with test_client_factory(user) as client:
        # 1. Quick setup
        setup = await client.post("/api/v1/onboarding/smb-setup", json=_setup_body())
        assert setup.status_code == 200, setup.text
        body = setup.json()
        assert body["ok"], body["steps"]
        assert [s["key"] for s in body["steps"]] == [
            "telephony",
            "number",
            "transfer",
            "agent",
            "attach",
            "link",
        ]
        workflow_id = body["workflow_id"]

        # 2. The saved settings come back for editing
        saved = (await client.get("/api/v1/onboarding/smb-agent")).json()
        assert saved["workflow_id"] == workflow_id
        assert saved["settings"]["owner_phone"] == "+919876543210"
        assert saved["settings"]["faqs"][0]["question"] == "Do you take UPI?"

        # 3. Edit: new name and FAQ, phone removed
        edited = dict(saved["settings"], agent_name="Riya", owner_phone="")
        edited["faqs"] = [{"question": "Parking?", "answer": "Free at the back."}]
        put = await client.put(
            f"/api/v1/onboarding/smb-agent/{workflow_id}", json=edited
        )
        assert put.status_code == 200, put.text
        again = (await client.get("/api/v1/onboarding/smb-agent")).json()
        assert again["settings"]["agent_name"] == "Riya"
        assert again["settings"]["owner_phone"] == ""
        assert [f["question"] for f in again["settings"]["faqs"]] == ["Parking?"]

        # 4. A phone call, a browser test and a text chat arrive
        calls = {}
        for mode in ("plivo", "smallwebrtc", "textchat"):
            run = await db_session.create_workflow_run(
                mode,
                workflow_id,
                mode,
                user.id,
                gathered_context={
                    "customer_name": "Asha",
                    "appointment_day": "Monday",
                    "appointment_time": "3 pm",
                },
            )
            await db_session.update_workflow_run(
                run.id, usage_info={"call_duration_seconds": 90}
            )
            calls[mode] = run.id
        summary = (
            await client.get(
                "/api/v1/organizations/reports/business-summary"
                "?days=7&timezone=Asia/Kolkata"
            )
        ).json()
        assert (summary["calls"], summary["bookings"]) == (1, 1)
        assert [c["run_id"] for c in summary["recent"]] == [calls["plivo"]]
        assert summary["flagged_count"] == 0

        # 5. Flag the phone call, see it on the dashboard, then clear it
        flag = await client.put(
            f"/api/v1/workflow/{workflow_id}/runs/{calls['plivo']}/flag",
            json={"flagged": True, "note": "asked the name twice"},
        )
        assert flag.status_code == 200, flag.text
        summary = (
            await client.get(
                "/api/v1/organizations/reports/business-summary"
                "?days=7&timezone=Asia/Kolkata"
            )
        ).json()
        assert summary["flagged_count"] == 1
        assert summary["flagged"][0]["note"] == "asked the name twice"
        assert summary["flagged"][0]["workflow_id"] == workflow_id
        run = (
            await client.get(f"/api/v1/workflow/{workflow_id}/runs/{calls['plivo']}")
        ).json()
        assert run["annotations"]["flag"]["note"] == "asked the name twice"

        await client.put(
            f"/api/v1/workflow/{workflow_id}/runs/{calls['plivo']}/flag",
            json={"flagged": False},
        )
        summary = (
            await client.get(
                "/api/v1/organizations/reports/business-summary"
                "?days=7&timezone=Asia/Kolkata"
            )
        ).json()
        assert summary["flagged_count"] == 0

        # 6. Running Quick setup again updates the same agent
        second = await client.post("/api/v1/onboarding/smb-setup", json=_setup_body())
        assert second.json()["ok"] and second.json()["workflow_id"] == workflow_id


async def test_one_company_never_sees_anothers_agent_or_calls(
    test_client_factory, db_session, no_plivo_network
):
    mine = await _make_user(db_session, "flow_mine")
    other = await _make_user(db_session, "flow_other")
    async with test_client_factory(mine) as client:
        setup = await client.post("/api/v1/onboarding/smb-setup", json=_setup_body())
        workflow_id = setup.json()["workflow_id"]
        run = await db_session.create_workflow_run("r", workflow_id, "plivo", mine.id)
    async with test_client_factory(other) as client:
        assert (await client.get("/api/v1/onboarding/smb-agent")).status_code == 404
        edit = await client.put(
            f"/api/v1/onboarding/smb-agent/{workflow_id}",
            json={"business_name": "Hijacked"},
        )
        assert edit.status_code == 404
        flag = await client.put(
            f"/api/v1/workflow/{workflow_id}/runs/{run.id}/flag", json={"note": "x"}
        )
        assert flag.status_code == 404
        summary = (
            await client.get(
                "/api/v1/organizations/reports/business-summary"
                "?days=7&timezone=Asia/Kolkata"
            )
        ).json()
        assert summary["calls"] == 0 and summary["flagged_count"] == 0
