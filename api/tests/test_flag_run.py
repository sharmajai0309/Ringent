"""Flagging a call that went wrong: stored on the run, scoped to the company."""

import pytest
from fastapi import HTTPException

from api.routes import workflow as workflow_routes


async def _make_user(db_session, slug: str):
    user, _ = await db_session.get_or_create_user_by_provider_id(f"{slug}_user")
    org, _ = await db_session.get_or_create_organization_by_provider_id(
        f"{slug}_org", user.id
    )
    await db_session.update_user_selected_organization(user.id, org.id)
    return await db_session.get_user_by_id(user.id)


async def _make_run(db_session, user):
    workflow = await db_session.create_workflow(
        "wf", {"nodes": [], "edges": []}, user.id, user.selected_organization_id
    )
    run = await db_session.create_workflow_run("r", workflow.id, "plivo", user.id)
    return workflow.id, run.id


async def _flag(workflow_id, run_id, user, **body):
    return await workflow_routes.flag_workflow_run(
        workflow_id, run_id, workflow_routes.FlagRunRequest(**body), user=user
    )


async def _stored(db_session, user, run_id):
    async with db_session.async_session() as session:
        session.expunge_all()
    run = await db_session.get_workflow_run(
        run_id, organization_id=user.selected_organization_id
    )
    return run.annotations.get("flag")


async def test_flag_stores_the_note_and_who_flagged(db_session):
    user = await _make_user(db_session, "flag_a")
    workflow_id, run_id = await _make_run(db_session, user)

    out = await _flag(workflow_id, run_id, user, note="  asked  for\nthe price twice ")

    assert out.flagged and out.note == "asked for the price twice"
    flag = await _stored(db_session, user, run_id)
    assert flag["note"] == "asked for the price twice" and flag["by"] == user.id
    assert flag["flagged_at"]


async def test_unflag_clears_it_and_flag_again_works(db_session):
    user = await _make_user(db_session, "flag_b")
    workflow_id, run_id = await _make_run(db_session, user)
    await _flag(workflow_id, run_id, user, note="bad")

    out = await _flag(workflow_id, run_id, user, flagged=False)
    assert not out.flagged
    assert await _stored(db_session, user, run_id) is None

    await _flag(workflow_id, run_id, user, note="again")
    assert (await _stored(db_session, user, run_id))["note"] == "again"


async def test_another_company_or_wrong_workflow_gets_404(db_session):
    mine = await _make_user(db_session, "flag_mine")
    other = await _make_user(db_session, "flag_other")
    workflow_id, run_id = await _make_run(db_session, mine)

    with pytest.raises(HTTPException) as e:
        await _flag(workflow_id, run_id, other, note="x")
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        await _flag(workflow_id + 999, run_id, mine, note="x")
    assert e.value.status_code == 404
    assert await _stored(db_session, mine, run_id) is None


def test_note_length_is_limited():
    from pydantic import ValidationError

    workflow_routes.FlagRunRequest(note="x" * 500)
    with pytest.raises(ValidationError):
        workflow_routes.FlagRunRequest(note="x" * 501)


async def test_a_teammate_in_the_same_company_can_flag_too(db_session):
    owner = await _make_user(db_session, "flag_team")
    workflow_id, run_id = await _make_run(db_session, owner)
    mate, _ = await db_session.get_or_create_user_by_provider_id("flag_team_mate")
    await db_session.update_user_selected_organization(
        mate.id, owner.selected_organization_id
    )
    mate = await db_session.get_user_by_id(mate.id)

    out = await _flag(workflow_id, run_id, mate, note="checked by a teammate")

    assert out.flagged
    assert (await _stored(db_session, owner, run_id))["by"] == mate.id
