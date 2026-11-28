"""Quick setup lists the call outcomes the owner mail and WhatsApp confirmation need."""

from api.routes import onboarding
from api.services.onboarding.smb_agent import settings_dict
from api.services.workflow_generator.smb_template import (
    CALL_DISPOSITIONS,
    SmbBusiness,
    build_smb_workflow,
)


async def _make_user(db_session, slug: str):
    user, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", user.id
    )
    await db_session.update_user_selected_organization(user.id, org.id)
    return await db_session.get_user_by_id(user.id)


def _codes(workflow) -> list[str]:
    return [d["code"] for d in workflow.workflow_configurations["call_dispositions"]]


async def test_setup_saves_the_outcomes_and_keeps_other_settings_on_rerun(db_session):
    user = await _make_user(db_session, "smb_dispositions")
    actions = onboarding._actions(user)
    built = build_smb_workflow(SmbBusiness("Glow Salon"), owner_email="o@example.com")

    settings = settings_dict(SmbBusiness("Glow Salon"))
    workflow_id = await actions.create_workflow(
        built["name"], built["workflow_definition"], settings
    )
    workflow = await db_session.get_workflow(
        workflow_id, organization_id=user.selected_organization_id
    )
    assert _codes(workflow) == [d["code"] for d in CALL_DISPOSITIONS]

    # The owner changes another setting by hand; running Quick setup again keeps it.
    configurations = {**workflow.workflow_configurations, "max_call_duration": 111}
    await db_session.update_workflow(
        workflow_id=workflow_id,
        name=None,
        workflow_definition=None,
        template_context_variables=None,
        workflow_configurations=configurations,
        organization_id=user.selected_organization_id,
    )
    await actions.update_workflow(
        workflow_id, built["name"], built["workflow_definition"], settings
    )

    workflow = await db_session.get_workflow(
        workflow_id, organization_id=user.selected_organization_id
    )
    assert _codes(workflow) == [d["code"] for d in CALL_DISPOSITIONS]
    assert workflow.workflow_configurations["max_call_duration"] == 111
