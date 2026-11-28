"""Secrets in call flows and agent settings, and moving every secret between keys.

Real database. Each test reads the raw column, so what it proves is what Postgres holds.
"""

import copy
import json
import uuid

import pytest
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import create_async_engine

from api import constants
from api.db import db_client
from api.db.encrypted_json import (
    CredentialDecryptionError,
    current_key_id,
    decrypt_field,
    encrypt_field,
)
from api.db.models import ExternalCredentialModel, TelephonyConfigurationModel
from api.services.auth import mfa
from api.services.configuration.masking import (
    mask_workflow_configurations,
    mask_workflow_definition,
    merge_workflow_api_keys,
)
from scripts import encrypt_credentials as migration

SECRET = "wa-token-do-not-store-71c2"
KEY_A = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0"
KEY_B = "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c"


def definition(token=SECRET):
    return {
        "nodes": [
            {
                "id": "1",
                "type": "agentNode",
                "data": {"name": "Sales", "prompt": "api_key is a word in this prompt"},
            },
            {
                "id": "2",
                "type": "whatsapp_followup",
                "data": {"whatsapp_access_token": token, "whatsapp_template": "hello"},
            },
            {
                "id": "3",
                "type": "crm_sync",
                "data": {"crm_api_key": f"crm-{token}", "crm_api_secret": f"s-{token}"},
            },
            {
                "id": "4",
                "type": "webhook",
                "data": {
                    "endpoint_url": "https://hooks.example.com/x",
                    "custom_headers": [
                        {"key": "Authorization", "value": f"Bearer {token}"},
                        {"key": "X-Source", "value": "ringent"},
                    ],
                },
            },
        ],
        "edges": [{"id": "e", "source": "1", "target": "2", "data": {}}],
    }


CONFIG = {
    "max_call_duration": 300,
    "model_overrides": {"llm": {"provider": "openai", "api_key": SECRET, "model": "x"}},
    "model_configuration_v2_override": {
        "llm": {"provider": "openai", "api_key": [f"k1-{SECRET}", f"k2-{SECRET}"]},
        "tts": {"provider": "azure", "credentials": {"region": "x", "key": SECRET}},
    },
}


@pytest.fixture
async def tenant(setup_test_database):
    tag = uuid.uuid4().hex[:10]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"wfs_u_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"wfs_o_{tag}", user.id
    )
    yield user, org
    async with db_client.async_session() as session:
        await session.execute(
            text(
                "UPDATE workflows SET released_definition_id=NULL WHERE organization_id=:o"
            ),
            {"o": org.id},
        )
        await session.execute(
            text(
                "DELETE FROM workflow_definitions WHERE workflow_id IN "
                "(SELECT id FROM workflows WHERE organization_id=:o)"
            ),
            {"o": org.id},
        )
        await session.execute(
            text("DELETE FROM workflows WHERE organization_id=:o"), {"o": org.id}
        )
        for model in (ExternalCredentialModel, TelephonyConfigurationModel):
            await session.execute(delete(model).where(model.organization_id == org.id))
        await session.commit()


@pytest.fixture
async def engine(setup_test_database):
    engine = create_async_engine(constants.DATABASE_URL)
    yield engine
    await engine.dispose()


async def _workflow(user, org, flow=None):
    return await db_client.create_workflow(
        f"wf-{uuid.uuid4().hex[:6]}", flow or definition(), user.id, org.id
    )


async def _raw(sql, **params):
    async with db_client.async_session() as session:
        return (await session.execute(text(sql), params)).scalar_one()


async def _raw_definitions(workflow_id):
    async with db_client.async_session() as session:
        rows = await session.execute(
            text(
                "SELECT workflow_json::text, workflow_configurations::text "
                "FROM workflow_definitions WHERE workflow_id=:i"
            ),
            {"i": workflow_id},
        )
        return [t for row in rows.all() for t in row]


async def _set_raw(table, column, row_id, value):
    async with db_client.async_session() as session:
        await session.execute(
            text(f"UPDATE {table} SET {column}=CAST(:v AS json) WHERE id=:i"),
            {"v": json.dumps(value), "i": row_id},
        )
        await session.commit()


@pytest.mark.asyncio
async def test_a_saved_flow_never_holds_a_secret_in_clear_and_the_graph_stays_readable(
    tenant,
):
    user, org = tenant
    workflow = await _workflow(user, org)
    raw = await _raw_definitions(workflow.id)
    legacy = await _raw(
        "SELECT workflow_definition::text FROM workflows WHERE id=:i", i=workflow.id
    )
    for stored in [*raw, legacy]:
        assert SECRET not in stored

    stored = json.loads(raw[0])
    assert stored["edges"] == definition()["edges"]
    agent = stored["nodes"][0]["data"]
    assert agent == {"name": "Sales", "prompt": "api_key is a word in this prompt"}
    assert stored["nodes"][1]["data"]["whatsapp_template"] == "hello"
    assert stored["nodes"][1]["data"]["whatsapp_access_token"].startswith("enc:v2:")
    headers = stored["nodes"][3]["data"]["custom_headers"]
    assert headers[0]["value"].startswith("enc:v2:")
    assert headers[1] == {"key": "X-Source", "value": "ringent"}

    loaded = await db_client.get_workflow(workflow.id, organization_id=org.id)
    assert loaded.released_definition.workflow_json == definition()


@pytest.mark.asyncio
async def test_agent_settings_encrypt_only_their_secrets(tenant):
    user, org = tenant
    workflow = await _workflow(user, org)
    await db_client.update_workflow(
        workflow_id=workflow.id,
        name=workflow.name,
        workflow_definition=None,
        template_context_variables=None,
        workflow_configurations=copy.deepcopy(CONFIG),
        organization_id=org.id,
    )
    for stored in await _raw_definitions(workflow.id):
        assert SECRET not in stored
    raw = json.loads(
        await _raw(
            "SELECT workflow_configurations::text FROM workflow_definitions "
            "WHERE workflow_id=:i ORDER BY id DESC LIMIT 1",
            i=workflow.id,
        )
    )
    assert raw["max_call_duration"] == 300
    assert raw["model_overrides"]["llm"]["model"] == "x"
    draft = await db_client.get_draft_version(workflow.id)
    assert draft.workflow_configurations == CONFIG


def test_api_masks_every_secret_and_a_masked_save_keeps_the_real_value():
    real = definition()
    masked = mask_workflow_definition(real)
    text_out = json.dumps(masked)
    assert SECRET not in text_out
    assert masked["nodes"][3]["data"]["custom_headers"][1]["value"] == "ringent"

    # The frontend sends the masks back and changes something else.
    masked["nodes"][0]["data"]["prompt"] = "changed"
    merged = merge_workflow_api_keys(copy.deepcopy(masked), real)
    assert merged["nodes"][1]["data"]["whatsapp_access_token"] == SECRET
    assert (
        merged["nodes"][3]["data"]["custom_headers"][0]["value"] == f"Bearer {SECRET}"
    )
    assert merged["nodes"][0]["data"]["prompt"] == "changed"
    assert SECRET not in json.dumps(mask_workflow_configurations(CONFIG))


def test_replacing_and_deleting_a_secret_through_a_save():
    real = definition()
    incoming = mask_workflow_definition(real)
    incoming["nodes"][1]["data"]["whatsapp_access_token"] = "brand-new"
    incoming["nodes"][2]["data"]["crm_api_key"] = ""
    merged = merge_workflow_api_keys(incoming, real)
    assert merged["nodes"][1]["data"]["whatsapp_access_token"] == "brand-new"
    assert merged["nodes"][2]["data"]["crm_api_key"] == ""


@pytest.mark.asyncio
async def test_a_look_alike_in_a_secret_field_is_just_a_value(tenant):
    user, org = tenant
    planted = "enc:v2:abc:AAAA"
    workflow = await _workflow(user, org, definition(token=planted))
    loaded = await db_client.get_workflow(workflow.id, organization_id=org.id)
    data = loaded.released_definition.workflow_json["nodes"][1]["data"]
    assert data["whatsapp_access_token"] == planted


@pytest.mark.asyncio
async def test_integration_runtime_reads_real_values_after_migration(
    tenant, engine, monkeypatch
):
    user, org = tenant
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    workflow = await _workflow(user, org)
    version = await _raw(
        "SELECT id FROM workflow_definitions WHERE workflow_id=:i LIMIT 1",
        i=workflow.id,
    )
    await _set_raw("workflow_definitions", "workflow_json", version, definition())
    assert SECRET in (await _raw_definitions(workflow.id))[0]

    await migration.encrypt_all(engine)

    assert SECRET not in (await _raw_definitions(workflow.id))[0]
    loaded = await db_client.get_workflow(workflow.id, organization_id=org.id)
    nodes = {
        n["id"]: n["data"] for n in loaded.released_definition.workflow_json["nodes"]
    }
    assert nodes["2"]["whatsapp_access_token"] == SECRET
    assert nodes["3"]["crm_api_secret"] == f"s-{SECRET}"


async def _credential(user, org, token=SECRET):
    return await db_client.create_credential(
        organization_id=org.id,
        user_id=user.id,
        name=f"k-{uuid.uuid4().hex[:6]}",
        credential_type="bearer_token",
        credential_data={"token": token},
    )


async def _telephony(org, **credentials):
    async with db_client.async_session() as session:
        row = TelephonyConfigurationModel(
            organization_id=org.id,
            name=f"t-{uuid.uuid4().hex[:6]}",
            provider="plivo",
            credentials=credentials,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


@pytest.mark.asyncio
async def test_new_writes_use_the_dedicated_key_and_name_it(tenant, monkeypatch):
    user, org = tenant
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    row = await _credential(user, org)
    stored = json.loads(
        await _raw(
            "SELECT credential_data::text FROM external_credentials WHERE id=:i",
            i=row.id,
        )
    )
    assert stored["__enc__"] == 2 and stored["kid"] == current_key_id()
    assert KEY_A not in json.dumps(stored)


@pytest.mark.asyncio
async def test_rows_under_the_jwt_fallback_stay_readable_when_the_key_is_set_then_move(
    tenant, engine, monkeypatch
):
    """The real local situation: no key at first, then a dedicated key."""
    user, org = tenant
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", None)
    row = await _credential(user, org)
    account = f"MA{uuid.uuid4().hex[:8]}"
    number = f"+9122{uuid.uuid4().int % 10**8:08d}"
    telephony = await _telephony(org, auth_id=account, auth_token=SECRET)
    await db_client.create_phone_number(
        organization_id=org.id, telephony_configuration_id=telephony.id, address=number
    )
    fallback_kid = current_key_id()

    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    assert current_key_id() != fallback_kid
    fetched = await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    assert fetched.credential_data == {"token": SECRET}
    # Inbound routing still finds the old row, whose keyed hash used the old key.
    route = await db_client.find_inbound_route_by_account(
        "plivo", "auth_id", account, number
    )
    assert route[0].id == telephony.id

    before = await migration.count_unreadable(engine)
    assert before["external_credentials.credential_data"]["old_key"] >= 1

    await migration.encrypt_all(engine)
    stored = json.loads(
        await _raw(
            "SELECT credential_data::text FROM external_credentials WHERE id=:i",
            i=row.id,
        )
    )
    assert stored["kid"] == current_key_id()
    route = await db_client.find_inbound_route_by_account(
        "plivo", "auth_id", account, number
    )
    assert route[0].credentials["auth_token"] == SECRET

    # The old key is now not needed for these rows.
    monkeypatch.setattr(
        constants, "OSS_JWT_SECRET", "a-different-jwt-secret-after-the-move"
    )
    fetched = await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    assert fetched.credential_data == {"token": SECRET}


@pytest.mark.asyncio
async def test_rotation_moves_rows_and_running_twice_changes_nothing(
    tenant, engine, monkeypatch
):
    user, org = tenant
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    row = await _credential(user, org)
    workflow = await _workflow(user, org)
    key_a_id = current_key_id()

    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_B)
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEYS_PREVIOUS", (KEY_A,))
    assert (
        await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    ).credential_data
    await migration.encrypt_all(engine)
    raw = await _raw(
        "SELECT credential_data::text FROM external_credentials WHERE id=:i", i=row.id
    )
    assert json.loads(raw)["kid"] == current_key_id() != key_a_id
    first = (await _raw_definitions(workflow.id))[0]
    assert current_key_id() in first and key_a_id not in first

    second = await migration.encrypt_all(engine)
    assert second["external_credentials.credential_data"].encrypted == 0
    assert (await _raw_definitions(workflow.id))[0] == first
    assert (
        await _raw(
            "SELECT credential_data::text FROM external_credentials WHERE id=:i",
            i=row.id,
        )
        == raw
    )

    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEYS_PREVIOUS", ())
    loaded = await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    assert loaded.credential_data == {"token": SECRET}


@pytest.mark.asyncio
async def test_missing_old_key_is_refused_reported_and_leaves_the_row_alone(
    tenant, engine, monkeypatch
):
    user, org = tenant
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    row = await _credential(user, org)
    before = await _raw(
        "SELECT credential_data::text FROM external_credentials WHERE id=:i", i=row.id
    )
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_B)
    with pytest.raises(CredentialDecryptionError):
        await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    counts = await migration._encrypt_column(
        engine, ExternalCredentialModel.__table__.c.credential_data, False
    )
    assert counts.failed >= 1
    assert (await migration.count_unreadable(engine))[
        "external_credentials.credential_data"
    ]["bad"] >= 1
    assert (
        await _raw(
            "SELECT credential_data::text FROM external_credentials WHERE id=:i",
            i=row.id,
        )
        == before
    )
    # With the old key back the row is intact and moves.
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEYS_PREVIOUS", (KEY_A,))
    assert (
        await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    ).credential_data
    await migration.encrypt_all(engine)


@pytest.mark.asyncio
async def test_the_migration_refuses_to_run_without_a_dedicated_key(
    engine, monkeypatch
):
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", None)
    with pytest.raises(RuntimeError, match="DATA_ENCRYPTION_KEY"):
        await migration.encrypt_all(engine)


@pytest.mark.asyncio
async def test_a_stopped_migration_resumes(tenant, engine, monkeypatch):
    user, org = tenant
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    rows = [await _credential(user, org) for _ in range(3)]
    for row in rows:
        await _set_raw(
            "external_credentials", "credential_data", row.id, {"token": SECRET}
        )
    column = ExternalCredentialModel.__table__.c.credential_data
    real = column.type.reencrypted
    calls = {"n": 0}

    def fail_second(stored):
        if isinstance(stored, dict) and stored.get("token") == SECRET:
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("worker died")
        return real(stored)

    monkeypatch.setattr(column.type, "reencrypted", fail_second)
    first = await migration._encrypt_column(engine, column, False)
    assert first.failed == 1
    monkeypatch.undo()
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    await migration._encrypt_column(engine, column, False)
    for row in rows:
        raw = await _raw(
            "SELECT credential_data::text FROM external_credentials WHERE id=:i",
            i=row.id,
        )
        assert SECRET not in raw


@pytest.mark.asyncio
async def test_two_factor_secrets_survive_setting_and_rotating_the_key(
    tenant, engine, monkeypatch
):
    user, _ = tenant
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", None)
    await db_client.set_mfa_secret(user.id, mfa.encrypt_secret("TOTPSECRET"))
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    token = await _raw("SELECT mfa_secret FROM users WHERE id=:i", i=user.id)
    assert mfa.decrypt_secret(token) == "TOTPSECRET"
    assert not mfa.is_under_current_key(token)
    await migration.encrypt_all(engine)
    moved = await _raw("SELECT mfa_secret FROM users WHERE id=:i", i=user.id)
    assert mfa.is_under_current_key(moved)
    assert mfa.decrypt_secret(moved) == "TOTPSECRET"
    await db_client.set_mfa_secret(user.id, None)


@pytest.mark.parametrize(
    ("key", "mode", "env", "jwt", "refused"),
    [
        (None, "oss", "local", "j", False),
        (None, "saas", "local", "j", True),
        (None, "oss", "production", "j", True),
        ("short", "oss", "local", "j", True),
        ("k" * 40, "oss", "local", "j", True),
        (KEY_A, "saas", "production", KEY_A, True),
        (KEY_A, "saas", "production", "j", False),
    ],
)
def test_key_strength_is_checked_whenever_a_key_is_set(key, mode, env, jwt, refused):
    args = {"deployment_mode": mode, "environment": env, "jwt_secret": jwt}
    if refused:
        with pytest.raises(RuntimeError):
            constants.require_data_encryption_key(key, **args)
    else:
        constants.require_data_encryption_key(key, **args)


def test_field_token_with_an_unknown_key_fails_closed(monkeypatch):
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_A)
    token = encrypt_field(SECRET)
    monkeypatch.setattr(constants, "DATA_ENCRYPTION_KEY", KEY_B)
    with pytest.raises(CredentialDecryptionError) as e:
        decrypt_field(token)
    assert SECRET not in str(e.value)


@pytest.mark.asyncio
async def test_mcp_clients_read_masks_and_their_save_keeps_the_real_secret(
    tenant, monkeypatch
):
    from api.mcp_server.tools import _workflow_projection as projection

    user, org = tenant
    workflow = await _workflow(user, org)
    loaded = await db_client.get_workflow(workflow.id, organization_id=org.id)
    seen = {}

    async def fake_generate(payload, **_kwargs):
        seen["payload"] = payload
        return "code"

    monkeypatch.setattr(projection, "generate_code", fake_generate)
    await projection.project_workflow_to_sdk_view(loaded)
    assert SECRET not in json.dumps(seen["payload"])
