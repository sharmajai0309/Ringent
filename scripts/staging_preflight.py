#!/usr/bin/env python3
"""Read-only readiness check to run against a staging environment BEFORE any real call.

It looks at the configuration the API process would run with, the database and Redis it
points at, and (optionally) a public URL. It never places a call, never contacts a carrier,
and never prints a secret: only names, booleans and numbers that are not credentials.

    set -a; . api/.env; set +a            # the staging api environment
    python scripts/staging_preflight.py --api-url https://staging.example.com \\
        --max-web-replicas 3 --max-arq-replicas 2

Each line is PASS, FAIL, WARN or UNKNOWN. UNKNOWN means "this could not be established
here", never "fine". Exit status is 1 if anything FAILed. A PASS here says the setup is
consistent; it says nothing about a carrier.
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RESULTS: list[tuple[str, str, str]] = []


def record(status: str, name: str, detail: str = "") -> None:
    RESULTS.append((status, name, detail))
    print(f"{status:8s} {name}" + (f" - {detail}" if detail else ""))


# --- configuration (pure: takes a mapping so it can be tested) ------------------------------


def check_mode(env) -> None:
    environment = (env.get("ENVIRONMENT") or "local").lower()
    mode = (env.get("DEPLOYMENT_MODE") or "oss").lower()
    if mode == "oss" and environment != "production":
        record(
            "FAIL",
            "deployment mode",
            f"ENVIRONMENT={environment}, DEPLOYMENT_MODE={mode} is the local OSS mode: "
            "the media-token secret is optional there",
        )
    else:
        record(
            "PASS",
            "deployment mode",
            f"ENVIRONMENT={environment}, DEPLOYMENT_MODE={mode}",
        )


def check_media_token(env) -> None:
    from api.services.telephony import ws_auth

    secret = env.get("TELEPHONY_WS_TOKEN_SECRET") or ""
    if not secret:
        record("FAIL", "TELEPHONY_WS_TOKEN_SECRET", "not set")
    elif ws_auth._weak_secret(secret):
        record("FAIL", "TELEPHONY_WS_TOKEN_SECRET", "set but weak or a placeholder")
    else:
        record("PASS", "TELEPHONY_WS_TOKEN_SECRET", f"set, {len(secret)} characters")
    enforce = (env.get("TELEPHONY_WS_TOKEN_ENFORCE") or "true").lower()
    record(
        "PASS" if enforce == "true" else "FAIL",
        "TELEPHONY_WS_TOKEN_ENFORCE",
        "true"
        if enforce == "true"
        else "not true: connections without a valid token are only logged",
    )
    ttl = env.get("TELEPHONY_WS_TOKEN_TTL_SECONDS") or "300"
    try:
        value = int(ttl)
        ok = 30 <= value <= 3600
        record(
            "PASS" if ok else "FAIL",
            "TELEPHONY_WS_TOKEN_TTL_SECONDS",
            f"{value}s (allowed 30..3600)",
        )
    except ValueError:
        record("FAIL", "TELEPHONY_WS_TOKEN_TTL_SECONDS", "not an integer")


def check_metrics(env) -> None:
    enabled = (env.get("ENABLE_PROMETHEUS_METRICS") or "false").lower() == "true"
    secret = env.get("RINGENT_DEVOPS_SECRET") or ""
    if not enabled:
        record(
            "PASS", "metrics", "off (enable them deliberately for the latency baseline)"
        )
    elif len(secret) >= 32:
        record("PASS", "metrics", "on, RINGENT_DEVOPS_SECRET set")
    else:
        record(
            "FAIL",
            "metrics",
            "on, but RINGENT_DEVOPS_SECRET is missing or shorter than 32",
        )


def effective_settings() -> dict[str, object]:
    """The numeric settings the application will really use (invalid values raise)."""
    from api import constants

    names = [
        "PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS",
        "PROVIDER_HTTP_TIMEOUT_SECONDS",
        "PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS",
        "PROVIDER_HTTP_POOL_LIMIT",
        "PROVIDER_HTTP_POOL_LIMIT_PER_HOST",
        "DB_POOL_SIZE",
        "DB_MAX_OVERFLOW",
        "DB_POOL_TIMEOUT_SECONDS",
        "DB_POOL_RECYCLE_SECONDS",
        "DB_POOL_WARM_CONNECTIONS",
        "INBOUND_CLAIM_LEASE_SECONDS",
        "INBOUND_DUPLICATE_WAIT_SECONDS",
    ]
    return {name: getattr(constants, name) for name in names}


def check_settings() -> dict[str, object] | None:
    try:
        settings = effective_settings()
    except Exception as error:  # noqa: BLE001 - the application refuses to start on these
        record(
            "FAIL",
            "application settings",
            f"{type(error).__name__}: {str(error)[:160]}",
        )
        return None
    record(
        "PASS",
        "application settings",
        ", ".join(f"{k}={v}" for k, v in settings.items()),
    )
    return settings


def connection_budget(
    pool_size: int,
    max_overflow: int,
    web_workers: int,
    arq_workers: int,
    web_replicas: int,
    arq_replicas: int,
) -> int:
    """Worst-case database connections: every process at pool size + overflow.

    Processes per replica: each uvicorn worker, each ARQ worker, plus one ARI manager
    and one campaign orchestrator (assumed to run once, in the first web replica).
    """
    per_process = pool_size + max_overflow
    processes = web_workers * web_replicas + arq_workers * arq_replicas + 2
    return processes * per_process


def check_budget(env, settings, max_connections, reserved, args) -> None:
    if not settings:
        return
    web_workers = int(env.get("FASTAPI_WORKERS") or 1)
    arq_workers = int(env.get("ARQ_WORKERS") or 1)
    steady = connection_budget(
        settings["DB_POOL_SIZE"],
        settings["DB_MAX_OVERFLOW"],
        web_workers,
        arq_workers,
        args.web_replicas,
        args.arq_replicas,
    )
    worst = connection_budget(
        settings["DB_POOL_SIZE"],
        settings["DB_MAX_OVERFLOW"],
        web_workers,
        arq_workers,
        args.max_web_replicas or args.web_replicas,
        args.max_arq_replicas or args.arq_replicas,
    )
    detail = f"steady {steady}, at the stated maximum replicas {worst}"
    if max_connections is None:
        record(
            "UNKNOWN",
            "database connection budget",
            detail + "; max_connections not read",
        )
        return
    usable = max_connections - reserved
    if worst > usable:
        record(
            "FAIL",
            "database connection budget",
            f"{detail} > usable {usable} (max_connections {max_connections} - reserved {reserved})",
        )
    elif steady > usable * 0.8:
        record(
            "WARN",
            "database connection budget",
            f"{detail}; steady use is over 80% of usable {usable}",
        )
    else:
        record("PASS", "database connection budget", f"{detail} <= usable {usable}")
    if args.max_web_replicas is None and args.max_arq_replicas is None:
        record(
            "UNKNOWN",
            "autoscaling maximum",
            "no --max-*-replicas given: the worst case above is the steady one",
        )


# --- services ---------------------------------------------------------------------------------


async def check_database(env, settings, args) -> None:
    url = env.get("DATABASE_URL")
    if not url:
        record("UNKNOWN", "database", "DATABASE_URL not set")
        return
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            version = (
                await connection.execute(
                    text("select current_setting('server_version')")
                )
            ).scalar()
            max_connections = int(
                (await connection.execute(text("show max_connections"))).scalar()
            )
            reserved = int(
                (
                    await connection.execute(
                        text("show superuser_reserved_connections")
                    )
                ).scalar()
            )
            in_use = (
                await connection.execute(text("select count(*) from pg_stat_activity"))
            ).scalar()
            applied = (
                (
                    await connection.execute(
                        text("select version_num from alembic_version")
                    )
                )
                .scalars()
                .all()
            )
            claims = (
                await connection.execute(
                    text("select to_regclass('public.inbound_call_claims') is not null")
                )
            ).scalar()
        record("PASS", "database reachable", f"PostgreSQL {version}")
        record(
            "PASS",
            "max_connections",
            f"{max_connections} (reserved {reserved}, {in_use} in use now)",
        )
        check_budget(env, settings, max_connections, reserved, args)
        heads = migration_heads()
        if set(applied) == set(heads):
            record("PASS", "migration head", f"applied {', '.join(applied)}")
        else:
            record(
                "FAIL",
                "migration head",
                f"applied {applied}, code expects {heads}: run migrations before any traffic",
            )
        record(
            "PASS" if claims else "FAIL",
            "inbound_call_claims table",
            "present" if claims else "missing: repeated webhooks are not deduplicated",
        )
    except Exception as error:  # noqa: BLE001
        record("FAIL", "database", f"{type(error).__name__}")
        check_budget(env, settings, None, 0, args)
    finally:
        await engine.dispose()


def migration_heads() -> list[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "api/alembic.ini"))
    return list(ScriptDirectory.from_config(config).get_heads())


async def check_redis(env) -> None:
    url = env.get("REDIS_URL")
    if not url:
        record("UNKNOWN", "redis", "REDIS_URL not set")
        return
    import redis.asyncio as aioredis

    client = aioredis.from_url(url, decode_responses=True)
    try:
        await client.ping()
        info = await client.info("server")
        record("PASS", "redis reachable", f"redis {info.get('redis_version', '?')}")
    except Exception as error:  # noqa: BLE001
        record("FAIL", "redis", f"{type(error).__name__}")
    finally:
        await client.aclose()


def check_public_url(base: str, env) -> None:
    """GET-only probes plus synthetic unauthenticated POSTs that must be refused."""
    import httpx

    base = base.rstrip("/")
    if not base.startswith("https://"):
        record(
            "FAIL", "public URL", "not https: carriers sign and call back the https URL"
        )
    with httpx.Client(timeout=10, follow_redirects=False) as client:

        def status(method, path, **kwargs):
            try:
                return client.request(method, base + path, **kwargs).status_code
            except httpx.HTTPError as error:
                return type(error).__name__

        health = status("GET", "/api/v1/health")
        record("PASS" if health == 200 else "FAIL", "GET /api/v1/health", str(health))
        metrics = status("GET", "/api/v1/metrics")
        record(
            "PASS" if metrics == 404 else "FAIL",
            "GET /api/v1/metrics from outside",
            f"{metrics} (404 expected: scrape from inside the network)",
        )
        probes = {
            "POST twilio transfer-result, no signature": (
                "/api/v1/telephony/transfer-result/preflight-nonexistent",
                {},
            ),
            "POST telnyx transfer-result, no signature": (
                "/api/v1/telephony/telnyx/transfer-result/preflight-nonexistent",
                {},
            ),
            "POST cloudonix transfer-result, no token": (
                "/api/v1/telephony/cloudonix/transfer-result/preflight-nonexistent",
                {},
            ),
            "POST telnyx events, no token": ("/api/v1/telephony/telnyx/events/0", {}),
        }
        for label, (path, _) in probes.items():
            code = status(
                "POST",
                path,
                content=b"{}",
                headers={"content-type": "application/json"},
            )
            record(
                "PASS" if code in (400, 401, 403, 404, 422) else "FAIL",
                label,
                f"{code} (a refusal expected)",
            )
    record(
        "UNKNOWN",
        "nginx WebSocket upgrade, access-log redaction, error-log access",
        "not observable from outside: run nginx -t in the proxy container and inspect its logs on the host",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--api-url", help="public https URL of the staging API (optional)"
    )
    parser.add_argument("--web-replicas", type=int, default=1)
    parser.add_argument("--arq-replicas", type=int, default=1)
    parser.add_argument("--max-web-replicas", type=int)
    parser.add_argument("--max-arq-replicas", type=int)
    args = parser.parse_args()

    env = os.environ
    check_mode(env)
    check_media_token(env)
    check_metrics(env)
    if env.get("DATABASE_URL") and env.get("REDIS_URL"):
        settings = check_settings()
    else:
        record(
            "UNKNOWN",
            "application settings",
            "DATABASE_URL / REDIS_URL not set: the application cannot be imported",
        )
        settings = None
    asyncio.run(check_database(env, settings, args))
    asyncio.run(check_redis(env))
    if args.api_url:
        check_public_url(args.api_url, env)
    else:
        record("UNKNOWN", "public URL", "no --api-url given")
    failed = sum(1 for status, _, _ in RESULTS if status == "FAIL")
    counts = {
        s: sum(1 for r in RESULTS if r[0] == s)
        for s in ("PASS", "WARN", "FAIL", "UNKNOWN")
    }
    print(f"\n{counts}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
