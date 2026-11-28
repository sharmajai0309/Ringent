"""Move every stored secret to the current DATA_ENCRYPTION_KEY.

Covers values still in plain JSON, values under the old OSS_JWT_SECRET fallback, and values
under a key listed in DATA_ENCRYPTION_KEYS_PREVIOUS. Take a database backup and keep a copy of
every key first: without its key an encrypted value cannot be read by anyone.

    python -m scripts.encrypt_credentials --verify      (reads only; needs no new key)
    python -m scripts.encrypt_credentials --dry-run
    python -m scripts.encrypt_credentials
    python -m scripts.encrypt_credentials --verify

Safe to stop and run again: each row commits alone and rows already under the current key are
skipped. A row is written only if it decrypts back to the same value and nobody changed it in the
meantime, so a failure leaves that row as it was and still readable. Prints counts only, never
values. After --verify passes everywhere, remove old keys from DATA_ENCRYPTION_KEYS_PREVIOUS and
set ALLOW_PLAINTEXT_CREDENTIAL_READS=false.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass

from sqlalchemy import JSON, select, text, type_coerce, update
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from api import constants
from api.db.encrypted_json import has_dedicated_key
from api.db.models import (
    ExternalCredentialModel,
    ExternalOperationModel,
    OrganizationConfigurationModel,
    TelephonyConfigurationModel,
    UserConfigurationModel,
    UserModel,
    WebhookDeliveryModel,
    WorkflowDefinitionModel,
    WorkflowModel,
)
from api.db.crm_models import CrmConnectionModel
from api.services.auth import mfa

COLUMNS = (
    ExternalCredentialModel.__table__.c.credential_data,
    TelephonyConfigurationModel.__table__.c.credentials,
    UserConfigurationModel.__table__.c.configuration,
    OrganizationConfigurationModel.__table__.c.value,
    WebhookDeliveryModel.__table__.c.custom_headers,
    ExternalOperationModel.__table__.c.result,
    WorkflowDefinitionModel.__table__.c.workflow_json,
    WorkflowDefinitionModel.__table__.c.workflow_configurations,
    WorkflowModel.__table__.c.workflow_definition,
    WorkflowModel.__table__.c.workflow_configurations,
    CrmConnectionModel.__table__.c.tokens,
)
MFA_COLUMN = UserModel.__table__.c.mfa_secret


@dataclass
class Counts:
    encrypted: int = 0
    already: int = 0
    changed_meanwhile: int = 0
    failed: int = 0


async def _encrypt_column(engine: AsyncEngine, column, dry_run: bool) -> Counts:
    table = column.table
    counts = Counts()
    # Raw JSON on both sides, so this script sees exactly what is stored.
    raw = type_coerce(column, JSON)
    column_type = column.type
    async with engine.connect() as conn:
        ids = (
            (
                await conn.execute(
                    select(table.c.id).where(column.is_not(None)).order_by(table.c.id)
                )
            )
            .scalars()
            .all()
        )
    for row_id in ids:
        try:
            async with engine.begin() as conn:
                stored = (
                    await conn.execute(select(raw).where(table.c.id == row_id))
                ).scalar_one_or_none()
                if stored is None:
                    continue
                if column_type.is_current(stored):
                    counts.already += 1
                    continue
                new_value = column_type.reencrypted(stored)
                if new_value == stored:
                    counts.already += 1
                    continue
                if dry_run:
                    counts.encrypted += 1
                    continue
                result = await conn.execute(
                    update(table)
                    .where(
                        table.c.id == row_id,
                        text(f"{column.name}::jsonb = CAST(:old AS jsonb)"),
                    )
                    .values({column.name: type_coerce(new_value, JSON)}),
                    {"old": json.dumps(stored)},
                )
                if result.rowcount:
                    counts.encrypted += 1
                else:
                    counts.changed_meanwhile += 1
        except Exception as e:  # noqa: BLE001 - one row must not stop the rest
            counts.failed += 1
            # The type name only: an error message could quote the row.
            print(f"{table.name} row {row_id}: failed ({type(e).__name__})", file=sys.stderr)
    return counts


async def _encrypt_mfa(engine: AsyncEngine, dry_run: bool) -> Counts:
    counts = Counts()
    table = MFA_COLUMN.table
    async with engine.connect() as conn:
        ids = (
            (await conn.execute(select(table.c.id).where(MFA_COLUMN.is_not(None))))
            .scalars()
            .all()
        )
    for row_id in ids:
        async with engine.begin() as conn:
            token = (
                await conn.execute(select(MFA_COLUMN).where(table.c.id == row_id))
            ).scalar_one_or_none()
            if not token:
                continue
            if mfa.is_under_current_key(token):
                counts.already += 1
                continue
            secret = mfa.decrypt_secret(token)
            if secret is None:
                counts.failed += 1
                print(f"{table.name} row {row_id}: failed (no key opens it)", file=sys.stderr)
                continue
            if dry_run:
                counts.encrypted += 1
                continue
            result = await conn.execute(
                update(table)
                .where(table.c.id == row_id, MFA_COLUMN == token)
                .values(mfa_secret=mfa.encrypt_secret(secret))
            )
            if result.rowcount:
                counts.encrypted += 1
            else:
                counts.changed_meanwhile += 1
    return counts


async def encrypt_all(engine: AsyncEngine, *, dry_run: bool = False) -> dict[str, Counts]:
    if not has_dedicated_key():
        raise RuntimeError(
            "DATA_ENCRYPTION_KEY is not set. Set a dedicated key first: rows are not moved "
            "to the JWT secret. Old keys stay readable from DATA_ENCRYPTION_KEYS_PREVIOUS."
        )
    results = {
        f"{c.table.name}.{c.name}": await _encrypt_column(engine, c, dry_run)
        for c in COLUMNS
    }
    results["users.mfa_secret"] = await _encrypt_mfa(engine, dry_run)
    return results


async def count_unreadable(engine: AsyncEngine) -> dict[str, dict[str, int]]:
    """For each column: rows with plain secrets, rows under an older key, and rows no
    available key can open. Reads only."""
    report = {}
    async with engine.connect() as conn:
        for column in COLUMNS:
            rows = (
                await conn.execute(
                    select(type_coerce(column, JSON)).where(column.is_not(None))
                )
            ).scalars()
            plain = old = bad = 0
            for stored in rows:
                if stored is None or column.type.is_current(stored):
                    continue
                if column.type.is_plain(stored):
                    plain += 1
                    continue
                try:
                    column.type.reencrypted(stored)
                    old += 1
                except Exception:  # noqa: BLE001 - counted, never shown
                    bad += 1
            report[f"{column.table.name}.{column.name}"] = {
                "plain": plain,
                "old_key": old,
                "bad": bad,
            }
        tokens = (
            await conn.execute(select(MFA_COLUMN).where(MFA_COLUMN.is_not(None)))
        ).scalars()
        old = bad = 0
        for token in tokens:
            if mfa.is_under_current_key(token):
                continue
            if mfa.decrypt_secret(token) is None:
                bad += 1
            else:
                old += 1
        report["users.mfa_secret"] = {"plain": 0, "old_key": old, "bad": bad}
    return report


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Move stored secrets to the current encryption key")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    engine = create_async_engine(constants.DATABASE_URL)
    try:
        if args.verify:
            report = await count_unreadable(engine)
            for name, numbers in report.items():
                print(
                    f"{name}: plain={numbers['plain']} old_key={numbers['old_key']} "
                    f"unreadable={numbers['bad']}"
                )
            print(f"dedicated key set: {has_dedicated_key()}")
            clean = not any(n["plain"] or n["old_key"] or n["bad"] for n in report.values())
            return 0 if clean and has_dedicated_key() else 1
        results = await encrypt_all(engine, dry_run=args.dry_run)
        for name, c in results.items():
            print(
                f"{name}: encrypted={c.encrypted} already={c.already} "
                f"changed_meanwhile={c.changed_meanwhile} failed={c.failed}"
            )
        return 1 if any(c.failed or c.changed_meanwhile for c in results.values()) else 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
