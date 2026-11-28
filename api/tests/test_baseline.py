"""Every ready-made agent keeps its baseline settings; the owner may tune a few."""

import pytest
from pydantic import ValidationError

from api.routes import onboarding
from api.services.onboarding.baseline import (
    CALL_MINUTES,
    REPLY_SPEED,
    apply_baseline,
    call_minutes_of,
    reply_speed_of,
)
from api.services.workflow_generator.smb_template import CALL_DISPOSITIONS

from .test_smb_agent import _body, _definition, _make_user, _setup_agent


def test_an_empty_configuration_gets_the_whole_baseline():
    out = apply_baseline(None, {})

    assert out["max_call_duration"] == 300
    assert out["user_speech_timeout"] == 0.6
    assert out["max_user_idle_timeout"] == 10.0
    assert out["call_dispositions"] == CALL_DISPOSITIONS


def test_an_owner_value_that_is_valid_is_kept_and_other_keys_are_untouched():
    current = {
        "max_call_duration": 111,
        "user_speech_timeout": 0.9,
        "dictionary": "Glow",
        "custom": 1,
    }
    out = apply_baseline(current, {})
    assert (out["max_call_duration"], out["user_speech_timeout"]) == (111, 0.9)
    assert out["dictionary"] == "Glow" and out["custom"] == 1
    assert current == {
        "max_call_duration": 111,
        "user_speech_timeout": 0.9,
        "dictionary": "Glow",
        "custom": 1,
    }


@pytest.mark.parametrize(
    "bad",
    [0, -5, 99999, None, "300", True, float("nan")],
)
def test_broken_call_length_is_put_back(bad):
    assert apply_baseline({"max_call_duration": bad}, {})["max_call_duration"] == 300


@pytest.mark.parametrize("bad", [0, -1, 60, None, "0.6", False])
def test_broken_reply_wait_is_put_back(bad):
    assert (
        apply_baseline({"user_speech_timeout": bad}, {})["user_speech_timeout"] == 0.6
    )


def test_emptied_call_outcomes_are_always_restored():
    for gone in ([], None, [{"code": "other", "description": "x"}]):
        out = apply_baseline({"call_dispositions": gone}, {})
        assert [d["code"] for d in out["call_dispositions"]] == [
            "appointment_booked",
            "message_left",
        ]


def test_the_owners_choices_win_over_what_was_there():
    out = apply_baseline(
        {"max_call_duration": 300, "user_speech_timeout": 0.6},
        {"max_call_minutes": 10, "reply_speed": "fast"},
    )
    assert (out["max_call_duration"], out["user_speech_timeout"]) == (
        600,
        REPLY_SPEED["fast"],
    )


@pytest.mark.parametrize(
    "settings",
    [
        {"max_call_minutes": 7},
        {"max_call_minutes": 0},
        {"reply_speed": "instant"},
        {"max_call_minutes": None, "reply_speed": None},
    ],
)
def test_unknown_choices_are_ignored(settings):
    out = apply_baseline({"max_call_duration": 111}, settings)
    assert out["max_call_duration"] == 111 and out["user_speech_timeout"] == 0.6


def test_choices_are_read_back_from_the_live_settings():
    assert call_minutes_of({"max_call_duration": 600}) == 10
    assert call_minutes_of({}) == 5
    assert call_minutes_of({"max_call_duration": 111}) is None
    assert reply_speed_of({"user_speech_timeout": 0.4}) == "fast"
    assert reply_speed_of({}) == "normal"
    assert reply_speed_of({"user_speech_timeout": 0.77}) is None
    assert all(
        call_minutes_of({"max_call_duration": m * 60}) == m for m in CALL_MINUTES
    )
    assert all(
        reply_speed_of({"user_speech_timeout": v}) == k for k, v in REPLY_SPEED.items()
    )


def test_the_api_only_accepts_the_offered_choices():
    assert _body(max_call_minutes=10, reply_speed="patient")
    for bad in (
        {"max_call_minutes": 7},
        {"max_call_minutes": 60},
        {"reply_speed": "instant"},
    ):
        with pytest.raises(ValidationError):
            _body(**bad)


async def test_setup_puts_the_baseline_on_a_new_agent(db_session):
    user = await _make_user(db_session, "base_new")
    workflow_id = await _setup_agent(user)

    workflow, _ = await _definition(db_session, user, workflow_id)

    configs = workflow.workflow_configurations
    assert (configs["max_call_duration"], configs["user_speech_timeout"]) == (300, 0.6)
    assert configs["max_user_idle_timeout"] == 10.0 and configs["call_dispositions"]


async def test_editing_applies_the_choices_and_get_reads_the_live_values(db_session):
    user = await _make_user(db_session, "base_edit")
    workflow_id = await _setup_agent(user)

    await onboarding.update_smb_agent(
        workflow_id, _body(max_call_minutes=10, reply_speed="patient"), user=user
    )
    workflow, _ = await _definition(db_session, user, workflow_id)
    assert workflow.workflow_configurations["max_call_duration"] == 600
    assert (
        workflow.workflow_configurations["user_speech_timeout"]
        == REPLY_SPEED["patient"]
    )
    out = await onboarding.get_smb_agent(user=user)
    assert (out.settings.max_call_minutes, out.settings.reply_speed) == (10, "patient")

    # saving again without a choice keeps what is there
    await onboarding.update_smb_agent(workflow_id, _body(), user=user)
    workflow, _ = await _definition(db_session, user, workflow_id)
    assert workflow.workflow_configurations["max_call_duration"] == 600


async def test_a_custom_value_from_the_editor_survives_and_reads_back_as_custom(
    db_session,
):
    user = await _make_user(db_session, "base_custom")
    workflow_id = await _setup_agent(user)
    workflow, _ = await _definition(db_session, user, workflow_id)
    await db_session.update_workflow(
        workflow_id=workflow_id,
        name=None,
        workflow_definition=None,
        template_context_variables=None,
        workflow_configurations={
            **workflow.workflow_configurations,
            "max_call_duration": 250,
        },
        organization_id=user.selected_organization_id,
    )
    await _definition(db_session, user, workflow_id)

    out = await onboarding.get_smb_agent(user=user)
    assert out.settings.max_call_minutes is None
    await onboarding.update_smb_agent(workflow_id, out.settings, user=user)
    workflow, _ = await _definition(db_session, user, workflow_id)
    assert workflow.workflow_configurations["max_call_duration"] == 250


async def test_an_edit_repairs_what_the_editor_broke(db_session):
    user = await _make_user(db_session, "base_repair")
    workflow_id = await _setup_agent(user)
    workflow, _ = await _definition(db_session, user, workflow_id)
    broken = {
        **workflow.workflow_configurations,
        "call_dispositions": [],
        "max_call_duration": 99999,
        "user_speech_timeout": 0,
    }
    await db_session.update_workflow(
        workflow_id=workflow_id,
        name=None,
        workflow_definition=None,
        template_context_variables=None,
        workflow_configurations=broken,
        organization_id=user.selected_organization_id,
    )
    await _definition(db_session, user, workflow_id)

    await onboarding.update_smb_agent(workflow_id, _body(), user=user)

    workflow, _ = await _definition(db_session, user, workflow_id)
    configs = workflow.workflow_configurations
    assert [d["code"] for d in configs["call_dispositions"]] == [
        "appointment_booked",
        "message_left",
    ]
    assert (configs["max_call_duration"], configs["user_speech_timeout"]) == (300, 0.6)


async def test_get_shows_what_the_agent_does_now_not_what_was_typed_last(db_session):
    user = await _make_user(db_session, "base_live")
    workflow_id = await _setup_agent(user)
    await onboarding.update_smb_agent(
        workflow_id, _body(max_call_minutes=10, reply_speed="fast"), user=user
    )
    workflow, _ = await _definition(db_session, user, workflow_id)

    # the owner shortens the call and changes the wait in the workflow editor
    await db_session.update_workflow(
        workflow_id=workflow_id,
        name=None,
        workflow_definition=None,
        template_context_variables=None,
        workflow_configurations={
            **workflow.workflow_configurations,
            "max_call_duration": 180,
            "user_speech_timeout": 1.0,
        },
        organization_id=user.selected_organization_id,
    )
    await _definition(db_session, user, workflow_id)

    out = await onboarding.get_smb_agent(user=user)
    assert (out.settings.max_call_minutes, out.settings.reply_speed) == (3, "patient")
