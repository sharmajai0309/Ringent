"""Shared fixtures for the post-simulation fix tests (run id ``gymsim-fix``): one FitZone organization
with owner, manager, front desk and two sales users, the gym template, two plans, through the real routes."""

import os
import uuid
from types import SimpleNamespace

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from api.app import app
from api.db import db_client
from api.services.auth.depends import get_user

os.environ.setdefault("GYM_SIM_RUN_ID", "gymsim-fix")
from api.tests.gym_sim.common import RUN_ID  # noqa: E402

TABLES = (
    "gym_session_bookings",
    "gym_sessions",
    "gym_payments",
    "gym_membership_events",
    "gym_membership_freezes",
    "gym_attendance",
    "gym_memberships",
    "gym_member_profiles",
    "gym_plans",
    "organization_template_installations",
    "crm_custom_field_definitions",
    "crm_appointments",
    "crm_tasks",
    "crm_staff_time_off",
    "crm_staff_shifts",
    "crm_staff",
    "crm_activities",
    "crm_contacts",
    "crm_lead_sources",
    "crm_pipeline_stages",
    "business_workspace_members",
    "business_workspaces",
    "audit_events",
)


async def make_user(tag, org_id, role):
    pid = f"{RUN_ID}-fx-u-{tag}"
    user, _ = await db_client.get_or_create_user_by_provider_id(pid)
    await db_client.add_user_to_organization(user.id, org_id, role=role)
    await db_client.set_organization_member_role(user.id, org_id, role)
    return SimpleNamespace(
        id=user.id,
        provider_id=pid,
        email=f"{tag}@example.com",
        selected_organization_id=org_id,
        is_superuser=False,
    )


@pytest.fixture
async def fx(setup_test_database):
    tag = uuid.uuid4().hex[:8]
    owner, _ = await db_client.get_or_create_user_by_provider_id(
        f"{RUN_ID}-fx-u-o{tag}"
    )
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{RUN_ID}-fx-o{tag}", owner.id
    )
    f = SimpleNamespace(org=org.id)
    f.owner = await make_user(f"o{tag}", org.id, "owner")
    f.manager = await make_user(f"m{tag}", org.id, "manager")
    f.desk = await make_user(f"d{tag}", org.id, "front_desk")
    f.sales = await make_user(f"s{tag}", org.id, "sales")
    f.gym = (
        await db_client.create_business_workspace(
            org.id, "FitZone Fitness Club", user_id=f.owner.id
        )
    ).id
    f.estate = (
        await db_client.create_business_workspace(
            org.id, "Prime Estate", user_id=f.owner.id
        )
    ).id
    for u in (f.manager, f.desk, f.sales):
        await db_client.add_business_member(org.id, f.gym, u.id)
    yield f
    async with db_client.async_session() as session:
        # runs and agents first: the agents point at the businesses
        await session.execute(
            text(
                "DELETE FROM workflow_runs WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = :o)"
            ),
            {"o": org.id},
        )
        await session.execute(
            text(
                "UPDATE workflows SET released_definition_id = NULL WHERE organization_id = :o"
            ),
            {"o": org.id},
        )
        await session.execute(
            text(
                "DELETE FROM workflow_definitions WHERE workflow_id IN (SELECT id FROM workflows WHERE organization_id = :o)"
            ),
            {"o": org.id},
        )
        await session.execute(
            text("DELETE FROM workflows WHERE organization_id = :o"), {"o": org.id}
        )
        for table in TABLES:
            await session.execute(
                text(f"DELETE FROM {table} WHERE organization_id = :o"), {"o": org.id}
            )
        await session.commit()


@pytest.fixture
async def api():
    clients, users = [], {}

    def current_user(request: Request):
        return users[request.headers["x-test-user"]]

    app.dependency_overrides[get_user] = current_user

    def as_user(user, business=None):
        users[str(user.id)] = user
        headers = {"X-Test-User": str(user.id)}
        if business is not None:
            headers["X-Business-Id"] = str(business)
        c = AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://t/api/v1",
            headers=headers,
        )
        clients.append(c)
        return c

    yield as_user
    app.dependency_overrides.pop(get_user, None)
    for c in clients:
        await c.aclose()


@pytest.fixture
async def gym(fx, api):
    owner = api(fx.owner, fx.gym)
    assert (
        await owner.post(f"/businesses/{fx.gym}/template", json={"template_key": "gym"})
    ).status_code == 200
    monthly = (
        await owner.post(
            "/crm/gym/plans",
            json={
                "name": "Monthly",
                "duration_days": 30,
                "price": "2000.00",
                "plan_type": "monthly",
                "freeze_days_allowed": 10,
            },
        )
    ).json()
    return SimpleNamespace(
        fx=fx,
        owner=owner,
        desk=api(fx.desk, fx.gym),
        sales=api(fx.sales, fx.gym),
        manager=api(fx.manager, fx.gym),
        monthly=monthly,
        api=api,
    )
