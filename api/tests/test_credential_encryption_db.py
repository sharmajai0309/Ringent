"""Credentials on a real database: what is stored, every way it is read, and the migration."""

import json
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from api import constants
from api.db import db_client
from api.db.encrypted_json import (
    CredentialDecryptionError,
    blind_index,
    decrypt_value,
    encrypt_value,
    is_encrypted,
)
from api.db.models import (
    ExternalCredentialModel,
    OrganizationConfigurationModel,
    TelephonyConfigurationModel,
)
from scripts import encrypt_credentials as migration

SECRET = "sekret-value-do-not-store-9f3a"


@pytest.fixture
async def tenant(setup_test_database):
    tag = uuid.uuid4().hex[:10]
    user, _ = await db_client.get_or_create_user_by_provider_id(f"enc_u_{tag}")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"enc_o_{tag}", user.id
    )
    yield user, org
    async with db_client.async_session() as session:
        for model in (ExternalCredentialModel, OrganizationConfigurationModel):
            await session.execute(delete(model).where(model.organization_id == org.id))
        await session.execute(
            delete(TelephonyConfigurationModel).where(
                TelephonyConfigurationModel.organization_id == org.id
            )
        )
        await session.commit()


async def _raw(table: str, column: str, row_id: int):
    async with db_client.async_session() as session:
        value = (
            await session.execute(
                text(f"SELECT {column}::text FROM {table} WHERE id = :id"),
                {"id": row_id},
            )
        ).scalar_one()
    return value


async def _plant_plain(table: str, column: str, row_id: int, value: dict) -> None:
    async with db_client.async_session() as session:
        await session.execute(
            text(f"UPDATE {table} SET {column} = CAST(:v AS json) WHERE id = :id"),
            {"v": json.dumps(value), "id": row_id},
        )
        await session.commit()


async def _credential(user, org):
    return await db_client.create_credential(
        organization_id=org.id,
        user_id=user.id,
        name=f"key-{uuid.uuid4().hex[:6]}",
        credential_type="bearer_token",
        credential_data={"token": SECRET},
    )


@pytest.mark.asyncio
async def test_a_new_credential_never_reaches_the_table_in_clear(tenant):
    user, org = tenant
    row = await _credential(user, org)
    stored = await _raw("external_credentials", "credential_data", row.id)
    assert SECRET not in stored
    assert is_encrypted(json.loads(stored))
    fetched = await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    assert fetched.credential_data == {"token": SECRET}


@pytest.mark.asyncio
async def test_updating_a_credential_stays_encrypted(tenant):
    user, org = tenant
    row = await _credential(user, org)
    new = "second-secret-value-77"
    await db_client.update_credential(
        row.credential_uuid, org.id, credential_data={"token": new}
    )
    stored = await _raw("external_credentials", "credential_data", row.id)
    assert new not in stored and SECRET not in stored
    fetched = await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    assert fetched.credential_data == {"token": new}


@pytest.mark.asyncio
async def test_a_request_cannot_plant_its_own_envelope(tenant):
    user, org = tenant
    planted = {"__enc__": 1, "ct": "AAAA"}
    row = await db_client.create_credential(
        organization_id=org.id,
        user_id=user.id,
        name="planted",
        credential_type="bearer_token",
        credential_data=planted,
    )
    fetched = await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    assert fetched.credential_data == planted


async def _telephony(org, provider="plivo", **credentials):
    async with db_client.async_session() as session:
        row = TelephonyConfigurationModel(
            organization_id=org.id,
            name=f"t-{uuid.uuid4().hex[:6]}",
            provider=provider,
            credentials=credentials,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def _number(org, config_id, address):
    return await db_client.create_phone_number(
        organization_id=org.id,
        telephony_configuration_id=config_id,
        address=address,
    )


@pytest.mark.asyncio
async def test_inbound_routing_finds_encrypted_and_old_plain_configs(tenant):
    _, org = tenant
    account = f"MA{uuid.uuid4().hex[:10]}"
    number = f"+9122{uuid.uuid4().int % 10**8:08d}"
    row = await _telephony(org, auth_id=account, auth_token=SECRET)
    await _number(org, row.id, number)

    stored = await _raw("telephony_configurations", "credentials", row.id)
    assert SECRET not in stored and account not in stored

    route = await db_client.find_inbound_route_by_account(
        "plivo", "auth_id", account, number
    )
    assert route[0].id == row.id
    assert route[0].credentials["auth_token"] == SECRET
    assert (
        await db_client.find_inbound_route_by_account(
            "plivo", "auth_id", "someone-else", number
        )
        is None
    )

    # The same config before the migration has run.
    await _plant_plain(
        "telephony_configurations",
        "credentials",
        row.id,
        {"auth_id": account, "auth_token": SECRET},
    )
    route = await db_client.find_inbound_route_by_account(
        "plivo", "auth_id", account, number
    )
    assert route[0].id == row.id


@pytest.mark.asyncio
async def test_vonage_secret_warning_counts_encrypted_configs(tenant):
    _, org = tenant
    await _telephony(org, provider="vonage", api_key="k", signature_secret=SECRET)
    assert await db_client.count_vonage_configs_missing_signature_secret(org.id) == 0
    await _telephony(org, provider="vonage", api_key="k2")
    assert await db_client.count_vonage_configs_missing_signature_secret(org.id) == 1


@pytest.mark.asyncio
async def test_lease_fields_stay_readable_in_sql(tenant):
    _, org = tenant
    token = await db_client.claim_configuration_lease(
        org.id, "ORGANIZATION_BOOTSTRAP", stale_after=timedelta(minutes=5)
    )
    assert token
    await db_client.complete_configuration_lease(
        org.id, "ORGANIZATION_BOOTSTRAP", token
    )
    async with db_client.async_session() as session:
        row = (
            await session.execute(
                select(OrganizationConfigurationModel).where(
                    OrganizationConfigurationModel.organization_id == org.id
                )
            )
        ).scalar_one()
    assert row.value == {"status": "completed"}


@pytest.fixture
async def engine(setup_test_database, monkeypatch):
    monkeypatch.setattr(
        constants, "DATA_ENCRYPTION_KEY", "fedcba9876543210fedcba9876543210fedcba98"
    )
    engine = create_async_engine(constants.DATABASE_URL)
    yield engine
    await engine.dispose()


@pytest.mark.asyncio
async def test_migration_encrypts_old_rows_and_can_run_again(tenant, engine):
    user, org = tenant
    row = await _credential(user, org)
    telephony = await _telephony(org, auth_id="MA1", auth_token=SECRET)
    await _plant_plain(
        "external_credentials", "credential_data", row.id, {"token": SECRET}
    )
    await _plant_plain(
        "telephony_configurations",
        "credentials",
        telephony.id,
        {"auth_id": "MA1", "auth_token": SECRET},
    )

    dry = await migration.encrypt_all(engine, dry_run=True)
    assert dry["external_credentials.credential_data"].encrypted >= 1
    assert SECRET in await _raw("external_credentials", "credential_data", row.id)

    first = await migration.encrypt_all(engine)
    assert first["external_credentials.credential_data"].failed == 0
    assert SECRET not in await _raw("external_credentials", "credential_data", row.id)
    stored = await _raw("telephony_configurations", "credentials", telephony.id)
    assert json.loads(stored)["idx"]["auth_id"] == blind_index("MA1")

    fetched = await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    assert fetched.credential_data == {"token": SECRET}

    before = await _raw("external_credentials", "credential_data", row.id)
    second = await migration.encrypt_all(engine)
    assert second["external_credentials.credential_data"].encrypted == 0
    assert await _raw("external_credentials", "credential_data", row.id) == before
    report = await migration.count_unreadable(engine)
    numbers = report["external_credentials.credential_data"]
    assert numbers["plain"] == 0 and numbers["bad"] == 0


@pytest.mark.asyncio
async def test_failed_row_keeps_its_value_and_the_rest_still_run(
    tenant, engine, capsys
):
    user, org = tenant
    good = await _credential(user, org)
    bad = await _credential(user, org)
    await _plant_plain(
        "external_credentials", "credential_data", good.id, {"token": SECRET}
    )
    await _plant_plain(
        "external_credentials", "credential_data", bad.id, {"token": SECRET}
    )

    column = ExternalCredentialModel.__table__.c.credential_data
    real = column.type.reencrypted
    calls = {"n": 0}

    def fail_on_one(stored):
        if stored == {"token": SECRET}:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError(SECRET)
        return real(stored)

    with patch.object(column.type, "reencrypted", fail_on_one):
        counts = await migration._encrypt_column(engine, column, False)
    assert counts.failed == 1
    assert SECRET not in capsys.readouterr().err
    raws = [
        await _raw("external_credentials", "credential_data", r.id) for r in (good, bad)
    ]
    assert sum(SECRET in r for r in raws) == 1  # the failed one, unchanged and readable


@pytest.mark.asyncio
async def test_wrong_key_fails_closed_and_verify_reports_it(
    tenant, engine, monkeypatch
):
    user, org = tenant
    row = await _credential(user, org)
    monkeypatch.setattr(constants, "OSS_JWT_SECRET", "another-key-" * 4)
    monkeypatch.setattr(
        constants, "DATA_ENCRYPTION_KEY", "yet-another-key-abcdef-0123456789"
    )
    with pytest.raises(CredentialDecryptionError):
        await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    report = await migration.count_unreadable(engine)
    assert report["external_credentials.credential_data"]["bad"] >= 1
    monkeypatch.undo()
    async with db_client.async_session() as session:
        await session.execute(
            delete(ExternalCredentialModel).where(ExternalCredentialModel.id == row.id)
        )
        await session.commit()


@pytest.mark.asyncio
async def test_changed_ciphertext_is_refused(tenant):
    user, org = tenant
    row = await _credential(user, org)
    stored = json.loads(await _raw("external_credentials", "credential_data", row.id))
    flipped = stored["ct"][:-4] + ("AAAA" if stored["ct"][-4:] != "AAAA" else "BBBB")
    await _plant_plain(
        "external_credentials", "credential_data", row.id, {**stored, "ct": flipped}
    )
    with pytest.raises(CredentialDecryptionError):
        await db_client.get_credential_by_uuid(row.credential_uuid, org.id)
    async with db_client.async_session() as session:
        await session.execute(
            delete(ExternalCredentialModel).where(ExternalCredentialModel.id == row.id)
        )
        await session.commit()


def test_plaintext_read_is_refused_once_switched_off(monkeypatch):
    assert decrypt_value({"token": "x"}) == {"token": "x"}
    monkeypatch.setattr(constants, "ALLOW_PLAINTEXT_CREDENTIAL_READS", False)
    with pytest.raises(CredentialDecryptionError):
        decrypt_value({"token": "x"})
    assert decrypt_value(encrypt_value({"token": "x"})) == {"token": "x"}


def test_decryption_error_does_not_carry_the_value():
    stored = encrypt_value({"token": SECRET})
    with pytest.raises(CredentialDecryptionError) as e:
        decrypt_value({**stored, "ct": "not base64 !!"})
    assert SECRET not in str(e.value) and e.value.__cause__ is None
