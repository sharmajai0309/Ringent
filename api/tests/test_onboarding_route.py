"""POST /onboarding/smb-setup: permissions, validation and the response shape."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.routes import onboarding
from api.routes import onboarding as onboarding_route_module
from api.services.auth.depends import get_user
from api.services.auth.permissions import Permission as P
from api.services.onboarding.smb_setup import SetupActions


@pytest.fixture(autouse=True)
def _no_calculator_tool(monkeypatch):
    # The calculator has its own test; these count the tools the owner asked for.
    monkeypatch.setattr(
        onboarding_route_module, "_calculator_tool_uuid", AsyncMock(return_value="")
    )


BODY = {
    "business_name": "Glow Salon",
    "business_type": "salon",
    "language": "hi",
    "plivo": {
        "auth_id": "MA123",
        "auth_token": "token",
        "phone_number": "+918012345678",
    },
}


def _fake_actions(calls: list) -> SetupActions:
    async def find_config(name, auth_id):
        return None

    async def create_config(name, plivo):
        calls.append("create_config")
        return 1

    async def update_config(config_id, plivo):
        calls.append("update_config")

    async def find_number(config_id, address):
        return None

    async def create_number(config_id, plivo, label):
        calls.append("create_number")
        return 2

    async def create_calendar_tool(name, calendar):
        calls.append("create_calendar_tool")
        return "tool-1"

    async def create_transfer_tool(name, phone, message):
        calls.append("create_transfer_tool")
        return "tool-2"

    async def create_workflow(name, definition, settings):
        calls.append("create_workflow")
        return 3

    async def update_workflow(workflow_id, name, definition, settings):
        calls.append("update_workflow")

    async def attach_number(config_id, number_id, workflow_id):
        calls.append("attach_number")

    async def link_number(config_id, number_id):
        calls.append("link_number")

    return SetupActions(
        find_config,
        create_config,
        update_config,
        find_number,
        create_number,
        create_calendar_tool,
        create_transfer_tool,
        create_workflow,
        update_workflow,
        attach_number,
        link_number,
    )


@pytest.fixture
def client(monkeypatch):
    state = SimpleNamespace(calls=[], checked=[], deny=None)
    app = FastAPI()
    app.include_router(onboarding.router, prefix="/api/v1")
    app.dependency_overrides[get_user] = lambda: SimpleNamespace(
        id=1, selected_organization_id=9, provider_id="u1"
    )

    async def check_permission(user, *permissions):
        state.checked.extend(permissions)
        if state.deny in permissions:
            raise HTTPException(status_code=403, detail="no permission")

    monkeypatch.setattr(onboarding, "check_permission", check_permission)
    monkeypatch.setattr(onboarding, "_actions", lambda user: _fake_actions(state.calls))
    return TestClient(app), state


def test_setup_returns_each_step_and_needs_nothing_more_in_plivo(client):
    http, state = client
    response = http.post("/api/v1/onboarding/smb-setup", json=BODY)

    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert [s["key"] for s in data["steps"]] == [
        "telephony",
        "number",
        "agent",
        "attach",
        "link",
    ]
    assert data["workflow_id"] == 3
    assert "exotel_dashboard" not in data
    assert state.calls[-1] == "link_number"
    # The credentials are never sent back.
    assert "token" not in response.text
    assert set(state.checked) == {P.TELEPHONY_MANAGE, P.AGENTS_EDIT}


def test_calendar_also_needs_tool_permission(client):
    http, state = client
    body = {**BODY, "calendar": {"api_key": "k", "event_type_id": 5}}
    response = http.post("/api/v1/onboarding/smb-setup", json=body)

    assert response.status_code == 200
    assert P.TOOLS_MANAGE in state.checked
    assert "create_calendar_tool" in state.calls


def test_a_missing_permission_stops_everything(client):
    http, state = client
    state.deny = P.AGENTS_EDIT
    response = http.post("/api/v1/onboarding/smb-setup", json=BODY)

    assert response.status_code == 403
    assert state.calls == []


@pytest.mark.parametrize(
    "patch",
    [
        {"business_name": "  "},
        {"business_type": "bank"},
        {"language": "fr"},
        {"plivo": {**BODY["plivo"], "auth_token": ""}},
    ],
)
def test_bad_input_is_rejected_before_anything_runs(client, patch):
    http, state = client
    response = http.post("/api/v1/onboarding/smb-setup", json={**BODY, **patch})

    assert response.status_code == 422
    assert state.calls == []


def test_a_bad_owner_email_is_rejected_before_anything_runs(client):
    http, state = client
    response = http.post(
        "/api/v1/onboarding/smb-setup", json={**BODY, "owner_email": "not-an-email"}
    )
    assert response.status_code == 422
    assert state.calls == []


def test_an_owner_email_is_accepted(client):
    http, _ = client
    response = http.post(
        "/api/v1/onboarding/smb-setup",
        json={**BODY, "owner_email": "owner@example.com"},
    )
    assert response.status_code == 200


def test_setup_request_rejects_bad_hours():
    from pydantic import ValidationError

    from api.routes.onboarding import HoursIn

    assert HoursIn(days=[0, 1]).open_time == "10:00"
    with pytest.raises(ValidationError):
        HoursIn(days=[0], open_time="19:00", close_time="10:00")
    with pytest.raises(ValidationError):
        HoursIn(days=[9])


def test_owner_phone_needs_tool_permission_and_makes_the_transfer_tool(client):
    http, state = client
    response = http.post(
        "/api/v1/onboarding/smb-setup", json={**BODY, "owner_phone": "98765 43210"}
    )

    assert response.status_code == 200
    assert P.TOOLS_MANAGE in state.checked
    assert "create_transfer_tool" in state.calls


def test_owner_phone_is_normalised_or_rejected():
    from pydantic import ValidationError

    from api.routes.onboarding import SmbSetupRequest

    def phone(value):
        return SmbSetupRequest(**{**BODY, "owner_phone": value}).owner_phone

    assert phone("98765 43210") == "+919876543210"
    assert phone("+1 (415) 555-0100") == "+14155550100"
    assert phone("") == ""
    for bad in ("12345", "call me", "+91abc"):
        with pytest.raises(ValidationError):
            phone(bad)
