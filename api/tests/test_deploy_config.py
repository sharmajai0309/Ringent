"""The deployment files must carry the settings the application actually reads.

These are configuration checks, not a deployment: nothing here contacts a remote
host, a provider or a real database server beyond the test one. Checks that need
Docker (compose rendering, Helm, Nginx) skip with a stated reason when the tool or
the local image is missing; they never pull an image or fail silently.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "deploy/helm/ringent"
COMPOSE_FILES = ["docker-compose.yaml", "deploy/hostinger/docker-compose.yaml"]

# Every setting added in Phases 4 to 6 (plus the media-token lifetime from Phase 1),
# each of which a deployment must be able to pass through.
SETTINGS = [
    "TELEPHONY_WS_TOKEN_TTL_SECONDS",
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
# Secrets must be passed by reference, never written into a deployment file.
SECRETS = ["TELEPHONY_WS_TOKEN_SECRET", "RINGENT_DEVOPS_SECRET", "TURN_SECRET"]


def text(path: str) -> str:
    return (ROOT / path).read_text()


def docker_ok(*images: str) -> str | None:
    """None when Docker and every image are usable, otherwise why not."""
    if shutil.which("docker") is None:
        return "docker is not installed"
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        return "the docker daemon is not running"
    for image in images:
        if subprocess.run(
            ["docker", "image", "inspect", image], capture_output=True
        ).returncode:
            return f"image {image} is not present locally (tests never pull)"
    return None


# --- the names -------------------------------------------------------------------------


@pytest.mark.parametrize("name", SETTINGS)
def test_every_wired_setting_is_a_name_the_application_reads(name):
    source = text("api/constants.py")
    assert re.search(rf'["\']{name}["\']', source), (
        f"{name} is not read by api/constants.py"
    )


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_compose_passes_every_setting_through_with_an_empty_default(compose):
    env = yaml.safe_load(text(compose))["services"]["api"]["environment"]
    for name in SETTINGS:
        assert name in env, f"{compose}: {name} is not passed to the api container"
        # an unset variable becomes "" and the application treats "" as "use the default"
        assert env[name] == "${%s:-}" % name, f"{compose}: {name} -> {env[name]!r}"


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_compose_passes_secrets_by_reference_and_never_as_a_value(compose):
    env = yaml.safe_load(text(compose))["services"]["api"]["environment"]
    for name in SECRETS:
        if name in env:
            assert str(env[name]).startswith("${"), (
                f"{compose}: {name} is a literal value"
            )
    assert not re.search(r"\b[0-9a-f]{40,}\b", text(compose)), (
        "a long hex string is in the file"
    )


def test_the_default_compose_keeps_metrics_off_and_the_media_token_enforced():
    for compose in COMPOSE_FILES:
        env = yaml.safe_load(text(compose))["services"]["api"]["environment"]
        assert env["ENABLE_PROMETHEUS_METRICS"] == "${ENABLE_PROMETHEUS_METRICS:-false}"
        assert env["TELEPHONY_WS_TOKEN_ENFORCE"] in (
            "true",
            "${TELEPHONY_WS_TOKEN_ENFORCE:-true}",
        )
    hostinger = yaml.safe_load(text(COMPOSE_FILES[1]))["services"]["api"]["environment"]
    assert hostinger["TELEPHONY_WS_TOKEN_SECRET"].startswith(
        "${TELEPHONY_WS_TOKEN_SECRET:?"
    )


def test_the_shipped_staging_and_production_files_cannot_run_without_media_authentication():
    """Only a local OSS run may leave the media-token secret unset, so the files meant for a
    reachable deployment must never fall into that exemption."""
    from api.services.telephony import ws_auth

    hostinger = yaml.safe_load(text(COMPOSE_FILES[1]))["services"]["api"]["environment"]
    chart = yaml.safe_load(text("deploy/helm/ringent/values.yaml"))
    assert hostinger["ENVIRONMENT"] == "production"
    assert chart["config"]["environment"] == "production"
    assert yaml.safe_load(text("deploy/helm/ringent/values.schema.json"))["properties"][
        "config"
    ]["properties"]["telephonyWsTokenEnforce"] == {"type": "boolean", "const": True}
    for mode, environment in (("saas", "production"), ("oss", "production")):
        with pytest.raises(RuntimeError, match="TELEPHONY_WS_TOKEN_SECRET"):
            ws_auth.require_telephony_ws_auth(mode, environment, None, True)
        with pytest.raises(RuntimeError, match="TELEPHONY_WS_TOKEN_ENFORCE"):
            ws_auth.require_telephony_ws_auth(mode, environment, "a1b2c3d4" * 8, False)


def test_the_arq_worker_count_reaches_the_container_that_reads_it():
    env = yaml.safe_load(text("docker-compose.yaml"))["services"]["api"]["environment"]
    assert env["ARQ_WORKERS"] == "${ARQ_WORKERS:-}"
    assert "ARQ_WORKERS=${ARQ_WORKERS:-1}" in text("scripts/start_services_docker.sh")


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_compose_renders_with_placeholder_values_and_blank_settings_stay_blank(compose):
    why = docker_ok()
    if why:
        pytest.skip(why)
    env = {
        "HOME": os.environ.get("HOME", ""),
        "PATH": os.environ.get("PATH", ""),
        "PUBLIC_HOST": "example.test",
        "TURN_HOST": "turn.example.test",
        "TURN_SECRET": "placeholder",
        "OSS_JWT_SECRET": "placeholder",
        "POSTGRES_PASSWORD": "placeholder",
        "REDIS_PASSWORD": "placeholder",
        "MINIO_ROOT_PASSWORD": "placeholder",
        "TELEPHONY_WS_TOKEN_SECRET": "0123456789abcdef" * 4,
        "FORWARDED_ALLOW_IPS": "192.0.2.0/24",
    }
    result = subprocess.run(
        ["docker", "compose", "-f", str(ROOT / compose), "config", "--format", "json"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-400:]
    import json

    rendered = json.loads(result.stdout)["services"]["api"]["environment"]
    for name in SETTINGS:
        assert rendered[name] == ""


def test_blank_values_mean_the_defaults_and_nothing_is_disabled():
    """What compose passes when a setting is unset: the empty string."""
    base = {
        "PATH": os.environ.get("PATH", ""),
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db",
        "REDIS_URL": "redis://localhost:6379/0",
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
    }
    code = (
        "from api import constants as c;"
        "print(c.PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS, c.PROVIDER_HTTP_TIMEOUT_SECONDS,"
        " c.PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS, c.PROVIDER_HTTP_POOL_LIMIT,"
        " c.PROVIDER_HTTP_POOL_LIMIT_PER_HOST, c.DB_POOL_SIZE, c.DB_MAX_OVERFLOW,"
        " c.DB_POOL_TIMEOUT_SECONDS, c.DB_POOL_RECYCLE_SECONDS, c.DB_POOL_WARM_CONNECTIONS,"
        " c.INBOUND_CLAIM_LEASE_SECONDS, c.INBOUND_DUPLICATE_WAIT_SECONDS,"
        " c.TELEPHONY_WS_TOKEN_TTL_SECONDS)"
    )
    blank = {name: "" for name in SETTINGS}
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={**base, **blank},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-400:]
    assert result.stdout.split() == [
        "3.0",
        "10.0",
        "20.0",
        "100",
        "50",
        "5",
        "10",
        "30.0",
        "-1",
        "0",
        "30.0",
        "3.0",
        "300",
    ]


@pytest.mark.parametrize(
    "name,bad",
    [
        ("PROVIDER_HTTP_TIMEOUT_SECONDS", "ten"),
        ("DB_POOL_SIZE", "0"),
        ("DB_POOL_RECYCLE_SECONDS", "7"),
        ("INBOUND_CLAIM_LEASE_SECONDS", "1"),
    ],
)
def test_a_wrong_value_in_a_deployment_file_stops_the_process_and_names_the_setting(
    name, bad
):
    result = subprocess.run(
        [sys.executable, "-c", "from api import constants"],
        env={
            "PATH": os.environ.get("PATH", ""),
            "DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db",
            "REDIS_URL": "redis://localhost:6379/0",
            "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            name: bad,
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode != 0 and name in result.stderr


@pytest.mark.parametrize(
    "example", ["api/.env.example", "deploy/hostinger/.env.example"]
)
def test_env_examples_name_the_settings_exactly_as_the_application_does(example):
    body = text(example)
    expected = [
        n
        for n in SETTINGS
        if n != "TELEPHONY_WS_TOKEN_TTL_SECONDS" or "hostinger" in example
    ]
    for name in expected:
        assert re.search(rf"^#?\s*{name}=", body, re.M), (
            f"{example} does not mention {name}"
        )
    assert not re.search(r"(?i)(secret|password|token)\s*=\s*[A-Za-z0-9]{32,}", body)


# --- Helm ----------------------------------------------------------------------------------


def helm(*args: str, values: list[str] | None = None):
    why = docker_ok("alpine/helm:3.15.4")
    if why:
        pytest.skip(why)
    command = [
        "docker",
        "run",
        "--rm",
        "-v",
        f"{CHART}:/chart:ro",
        "alpine/helm:3.15.4",
        *args,
    ]
    return subprocess.run(command, capture_output=True, text=True, timeout=180)


BASE = [
    "-f",
    "/chart/examples/values-single-node.yaml",
    "--set",
    "secrets.ossJwtSecret=placeholder-not-real",
    "--set",
    "secrets.dataEncryptionKey=placeholder-not-real",
    "--set",
    f"secrets.telephonyWsTokenSecret={'0123456789abcdef' * 3}",
    # required by the chart; a documentation-range placeholder, not a real network
    "--set",
    "web.forwardedAllowIps=192.0.2.0/24",
]


def render(*extra: str) -> list[dict]:
    result = helm("template", "r", "/chart", *BASE, *extra)
    assert result.returncode == 0, result.stderr[-600:]
    return [d for d in yaml.safe_load_all(result.stdout) if d]


def deployment_env(docs, suffix):
    for d in docs:
        if d["kind"] == "Deployment" and d["metadata"]["name"].endswith(suffix):
            return {
                e["name"]: e.get("value")
                for e in d["spec"]["template"]["spec"]["containers"][0].get("env", [])
            }
    raise AssertionError(f"no {suffix} deployment")


def configmap(docs):
    return next(
        d
        for d in docs
        if d["kind"] == "ConfigMap" and "config" in d["metadata"]["name"]
    )["data"]


def test_the_chart_lints():
    result = helm("lint", "/chart", *BASE)
    assert result.returncode == 0, result.stdout[-600:]
    assert "0 chart(s) failed" in result.stdout


def test_the_defaults_render_none_of_the_optional_settings():
    data = configmap(render())
    for name in SETTINGS:
        assert name not in data, f"{name} is set although no value was given"
    assert data["TELEPHONY_WS_TOKEN_ENFORCE"] == "true"
    assert "ENABLE_PROMETHEUS_METRICS" not in deployment_env(render(), "-web")


def test_every_chart_value_reaches_the_pods_under_the_name_the_application_reads():
    docs = render(
        "--set",
        "config.telephonyWsTokenTtlSeconds=600",
        "--set",
        "config.providerHttp.connectTimeoutSeconds=2",
        "--set",
        "config.providerHttp.timeoutSeconds=7",
        "--set",
        "config.providerHttp.actionTimeoutSeconds=15",
        "--set",
        "config.providerHttp.poolLimit=40",
        "--set",
        "config.providerHttp.poolLimitPerHost=20",
        "--set",
        "config.dbPool.size=4",
        "--set",
        "config.dbPool.maxOverflow=3",
        "--set",
        "config.dbPool.timeoutSeconds=20",
        "--set",
        "config.dbPool.recycleSeconds=1800",
        "--set",
        "config.dbPool.warmConnections=2",
        "--set",
        "config.inboundIdempotency.claimLeaseSeconds=45",
        "--set",
        "config.inboundIdempotency.duplicateWaitSeconds=2",
    )
    data = configmap(docs)
    assert {n: data[n] for n in SETTINGS} == {
        "TELEPHONY_WS_TOKEN_TTL_SECONDS": "600",
        "PROVIDER_HTTP_CONNECT_TIMEOUT_SECONDS": "2",
        "PROVIDER_HTTP_TIMEOUT_SECONDS": "7",
        "PROVIDER_HTTP_ACTION_TIMEOUT_SECONDS": "15",
        "PROVIDER_HTTP_POOL_LIMIT": "40",
        "PROVIDER_HTTP_POOL_LIMIT_PER_HOST": "20",
        "DB_POOL_SIZE": "4",
        "DB_MAX_OVERFLOW": "3",
        "DB_POOL_TIMEOUT_SECONDS": "20",
        "DB_POOL_RECYCLE_SECONDS": "1800",
        "DB_POOL_WARM_CONNECTIONS": "2",
        "INBOUND_CLAIM_LEASE_SECONDS": "45",
        "INBOUND_DUPLICATE_WAIT_SECONDS": "2",
    }
    # the ConfigMap reaches every backend pod through envFrom
    for suffix in ("-web", "-arq-worker", "-ari-manager", "-campaign-orchestrator"):
        deployment = next(
            d
            for d in docs
            if d["kind"] == "Deployment" and d["metadata"]["name"].endswith(suffix)
        )
        refs = deployment["spec"]["template"]["spec"]["containers"][0]["envFrom"]
        assert any("configMapRef" in r for r in refs), suffix


def test_the_media_token_secret_reaches_the_process_that_mints_and_the_one_that_verifies():
    docs = render("--set", "secrets.telephonyWsTokenSecret=placeholder-not-a-secret")
    secret = next(
        d
        for d in docs
        if d["kind"] == "Secret"
        and "TELEPHONY_WS_TOKEN_SECRET" in (d.get("stringData") or d.get("data") or {})
    )
    for suffix in ("-web", "-ari-manager"):
        deployment = next(
            d
            for d in docs
            if d["kind"] == "Deployment" and d["metadata"]["name"].endswith(suffix)
        )
        refs = deployment["spec"]["template"]["spec"]["containers"][0]["envFrom"]
        assert any(
            r.get("secretRef", {}).get("name") == secret["metadata"]["name"]
            for r in refs
        ), suffix


def test_one_component_can_have_its_own_pool_and_the_others_inherit():
    docs = render(
        "--set",
        "config.dbPool.size=6",
        "--set",
        "ariManager.dbPool.size=1",
        "--set",
        "ariManager.dbPool.maxOverflow=0",
    )
    assert deployment_env(docs, "-ari-manager")["DB_POOL_SIZE"] == "1"
    assert deployment_env(docs, "-ari-manager")["DB_MAX_OVERFLOW"] == "0"
    for suffix in ("-web", "-arq-worker", "-campaign-orchestrator"):
        assert "DB_POOL_SIZE" not in deployment_env(docs, suffix)  # inherits the 6
    assert configmap(docs)["DB_POOL_SIZE"] == "6"


def test_metrics_are_enabled_only_on_the_web_pods_and_only_with_a_secret():
    refused = helm(
        "template", "r", "/chart", *BASE, "--set", "web.metrics.enabled=true"
    )
    assert refused.returncode != 0 and "devopsSecret" in refused.stderr

    docs = render(
        "--set",
        "web.metrics.enabled=true",
        "--set",
        "secrets.devopsSecret=placeholder-not-real",
    )
    assert deployment_env(docs, "-web")["ENABLE_PROMETHEUS_METRICS"] == "true"
    for suffix in ("-arq-worker", "-ari-manager", "-campaign-orchestrator"):
        assert "ENABLE_PROMETHEUS_METRICS" not in deployment_env(docs, suffix)
    secrets = [
        d
        for d in docs
        if d["kind"] == "Secret" and "RINGENT_DEVOPS_SECRET" in d.get("stringData", {})
    ]
    assert len(secrets) == 1
    assert secrets[0]["stringData"]["RINGENT_DEVOPS_SECRET"] == "placeholder-not-real"
    # no extra route for the metrics path was added
    assert not any(
        "metrics" in str(d.get("spec", {}).get("rules", ""))
        for d in docs
        if d["kind"] in ("Ingress", "HTTPRoute")
    )


@pytest.mark.parametrize(
    "value,names",
    [
        ("config.dbPool.size=0", "config.dbPool.size"),
        ("config.dbPool.maxOverflow=-1", "config.dbPool.maxOverflow"),
        ("config.dbPool.recycleSeconds=5", "config.dbPool.recycleSeconds"),
        ("config.dbPool.warmConnections=500", "config.dbPool.warmConnections"),
        ("config.providerHttp.timeoutSeconds=0", "config.providerHttp.timeoutSeconds"),
        (
            "config.providerHttp.timeoutSeconds=never",
            "config.providerHttp.timeoutSeconds",
        ),
        (
            "config.inboundIdempotency.claimLeaseSeconds=1",
            "config.inboundIdempotency.claimLeaseSeconds",
        ),
        ("config.telephonyWsTokenTtlSeconds=5", "config.telephonyWsTokenTtlSeconds"),
        ("config.telephonyWsTokenEnforce=false", "config.telephonyWsTokenEnforce"),
        ("workers.dbPool.size=0", "workers.dbPool.size"),
    ],
)
def test_a_value_the_application_would_refuse_is_refused_by_the_chart_first(
    value, names
):
    result = helm("template", "r", "/chart", *BASE, "--set", value)
    assert result.returncode != 0
    assert names in result.stderr


def test_the_chart_holds_no_literal_secret():
    values = text("deploy/helm/ringent/values.yaml")
    for key in ("devopsSecret", "telephonyWsTokenSecret", "turnSecret"):
        assert re.search(rf'^\s+{key}: ""', values, re.M), (
            f"{key} must default to empty"
        )
    assert not re.search(r"\b[0-9a-f]{40,}\b", values)


def test_the_migration_job_runs_before_new_code_serves():
    job = text("deploy/helm/ringent/templates/migrate-job.yaml")
    assert '"helm.sh/hook": post-install,pre-upgrade' in job
    assert "run_migrate.sh" in job


# --- migrations and start order ---------------------------------------------------------------


def test_there_is_one_migration_head_and_it_contains_the_claims_table():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "api/alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "api/alembic"))
    scripts = ScriptDirectory.from_config(config)
    heads = scripts.get_heads()
    assert len(heads) == 1, heads
    names = [s.doc for s in scripts.walk_revisions()]
    assert "inbound call claims" in names
    created_by = next(
        s for s in scripts.walk_revisions() if s.doc == "inbound call claims"
    )
    assert created_by.revision in {
        r.revision for r in scripts.walk_revisions(base="base", head=heads[0])
    }


def test_a_fresh_database_reaches_the_schema_the_inbound_code_expects():
    url = os.environ.get("DATABASE_URL", "")
    match = re.match(r"(postgresql\+asyncpg://[^/]+)/([^?]+)", url)
    if not match:
        pytest.skip("DATABASE_URL does not point at a PostgreSQL server")
    server, _ = match.groups()
    scratch = f"ringent_deploycheck_{int(time.time())}"
    code = f'''
import asyncio, os, sys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
async def main():
    admin = create_async_engine("{server}/postgres", isolation_level="AUTOCOMMIT")
    async with admin.connect() as c:
        await c.execute(text('CREATE DATABASE "{scratch}" TEMPLATE template0'))
    await admin.dispose()
    eng = create_async_engine("{server}/{scratch}", isolation_level="AUTOCOMMIT")
    async with eng.connect() as c:
        try:
            await c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        except Exception as exc:
            print("NOEXT", type(exc).__name__);
    await eng.dispose()
asyncio.run(main())
'''
    env = {**os.environ, "DATABASE_URL": f"{server}/{scratch}"}
    made = subprocess.run(
        [sys.executable, "-c", code],
        env=os.environ,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if made.returncode != 0 or "NOEXT" in made.stdout:
        pytest.skip(
            f"cannot prepare a scratch database here: {made.stdout.strip()} {made.stderr[-200:]}"
        )
    try:
        upgrade = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                str(ROOT / "api/alembic.ini"),
                "upgrade",
                "head",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
            cwd=ROOT,
        )
        assert upgrade.returncode == 0, upgrade.stderr[-500:]
        check = f'''
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
async def main():
    eng = create_async_engine("{server}/{scratch}")
    async with eng.connect() as c:
        cons = (await c.execute(text("select conname from pg_constraint where conrelid='inbound_call_claims'::regclass"))).scalars().all()
        cols = (await c.execute(text("select column_name from information_schema.columns where table_name='inbound_call_claims'"))).scalars().all()
        ver = (await c.execute(text("select version_num from alembic_version"))).scalars().all()
    await eng.dispose()
    print(sorted(cons)); print(sorted(cols)); print(ver)
asyncio.run(main())
'''
        out = subprocess.run(
            [sys.executable, "-c", check],
            env=os.environ,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert out.returncode == 0, out.stderr[-300:]
        lines = out.stdout.strip().splitlines()
        assert "_inbound_call_claim_identity_uc" in lines[0]
        for column in (
            "organization_id",
            "provider",
            "external_call_id",
            "workflow_run_id",
            "state",
            "attempts",
        ):
            assert column in lines[1]
        assert len(eval(lines[2])) == 1
    finally:
        subprocess.run(
            [
                sys.executable,
                "-c",
                f'''
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
async def main():
    e = create_async_engine("{server}/postgres", isolation_level="AUTOCOMMIT")
    async with e.connect() as c:
        await c.execute(text('DROP DATABASE IF EXISTS "{scratch}"'))
    await e.dispose()
asyncio.run(main())
''',
            ],
            env=os.environ,
            capture_output=True,
            timeout=60,
        )


def test_every_start_path_migrates_before_it_serves():
    docker_start = text("scripts/start_services_docker.sh")
    assert docker_start.index("alembic") < docker_start.index("uvicorn")
    rolling = text("scripts/rolling_update.sh")
    at = rolling.index("alembic -c")
    # the update stops here, touching nothing, if the migration fails
    assert "exit 1" in rolling[at : at + 300] and "Aborting" in rolling[at : at + 300]


# --- secrets in the setup scripts ------------------------------------------------------------


@pytest.mark.parametrize(
    "script", ["scripts/setup_remote.sh", "scripts/setup_local.sh"]
)
def test_setup_scripts_make_the_media_token_secret_with_openssl_and_never_print_it(
    script,
):
    body = text(script)
    assert "TELEPHONY_WS_TOKEN_SECRET=$(openssl rand -hex 32)" in body
    for line in body.splitlines():
        if re.match(r"\s*(echo|printf)\b", line):
            assert "TELEPHONY_WS_TOKEN_SECRET" not in line.split("#")[0], line


def test_start_docker_only_creates_a_missing_secret_and_never_prints_one():
    body = text("scripts/start_docker.sh")
    guard = body.index('existing_ws_secret="$(dotenv_value TELEPHONY_WS_TOKEN_SECRET')
    snippet = body[guard : guard + 400]
    assert '-z "$existing_ws_secret"' in snippet and "secrets.token_hex(32)" in body
    assert 'echo "Created TELEPHONY_WS_TOKEN_SECRET in $ENV_FILE."' in snippet


def test_remote_setup_asks_before_replacing_an_existing_env_file():
    body = text("scripts/setup_remote.sh")
    assert 'if [[ -f "$TARGET_DIR/.env" ]]' in body and "overwrite .env" in body


# --- the proxy -----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rendered_nginx():
    why = docker_ok("nginx:alpine")
    if why:
        pytest.skip(why)
    for tool in ("openssl", "bash", "curl"):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")
    work = Path(tempfile.mkdtemp(prefix="ringent-nginx-"))
    (work / "certs").mkdir()
    (work / "out").mkdir()
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(work / "certs/local.key"),
            "-out",
            str(work / "certs/local.crt"),
            "-subj",
            "/CN=example.test",
            "-days",
            "1",
        ],
        capture_output=True,
        check=True,
    )
    # The product's own renderer, with placeholder values.
    script = (
        f"cd '{ROOT}' && source scripts/lib/setup_common.sh && "
        f"RINGENT_DEPLOY_PROJECT_DIR='{ROOT}' PUBLIC_HOST=example.test FASTAPI_WORKERS=3 "
        f"ringent_render_remote_nginx_conf '{ROOT}' '{work}/out/default.conf'"
    )
    rendered = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert rendered.returncode == 0, rendered.stderr[-400:]
    yield work
    shutil.rmtree(work, ignore_errors=True)


def nginx_args(work: Path, conf: Path):
    return [
        "--add-host",
        "api:127.0.0.1",
        "--add-host",
        "ui:127.0.0.1",
        "--add-host",
        "minio:127.0.0.1",
        "-v",
        f"{conf}:/etc/nginx/conf.d/default.conf:ro",
        "-v",
        f"{work}/certs:/etc/nginx/certs:ro",
    ]


def test_the_rendered_remote_config_has_no_placeholder_left_and_one_upstream_per_worker(
    rendered_nginx,
):
    conf = (rendered_nginx / "out/default.conf").read_text()
    assert "__RINGENT" not in conf
    assert [m for m in re.findall(r"server api:(\d+) max_fails", conf)] == [
        "8000",
        "8001",
        "8002",
    ]


def test_the_whole_rendered_remote_config_passes_nginx_t(rendered_nginx):
    """nginx.conf from the image plus the rendered file: the complete configuration."""
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            *nginx_args(rendered_nginx, rendered_nginx / "out/default.conf"),
            "nginx:alpine",
            "nginx",
            "-t",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert "test is successful" in result.stderr


def test_the_local_gateway_config_passes_nginx_t_as_a_whole(rendered_nginx):
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            *nginx_args(rendered_nginx, ROOT / "deploy/local/gateway.conf"),
            "nginx:alpine",
            "nginx",
            "-t",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-500:]


def test_the_proxy_keeps_websockets_open_and_forwards_the_scheme(rendered_nginx):
    conf = (rendered_nginx / "out/default.conf").read_text()
    api = conf[conf.index("location /api/v1/ {") :]
    api = api[: api.index("\n    }")]
    for needle in (
        "proxy_http_version 1.1",
        "proxy_set_header Upgrade $http_upgrade",
        'proxy_set_header Connection "upgrade"',
        "proxy_set_header X-Forwarded-Proto https",
        "proxy_read_timeout 3600s",
        "proxy_send_timeout 3600s",
        "proxy_buffering off",
    ):
        assert needle in api, needle


def test_the_running_proxy_hides_metrics_and_masks_tokens_in_its_access_log(
    rendered_nginx,
):
    name = f"ringent-nginx-check-{os.getpid()}"
    started = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "-p",
            "127.0.0.1::443",
            "-p",
            "127.0.0.1::80",
            *nginx_args(rendered_nginx, rendered_nginx / "out/default.conf"),
            "nginx:alpine",
        ],
        capture_output=True,
        text=True,
    )
    assert started.returncode == 0, started.stderr[-300:]
    try:

        def port(inner):
            out = subprocess.run(
                ["docker", "port", name, inner], capture_output=True, text=True
            ).stdout
            return int(out.strip().splitlines()[0].rsplit(":", 1)[1])

        https, http = port("443/tcp"), port("80/tcp")
        time.sleep(1.5)

        def status(url):
            result = subprocess.run(
                [
                    "curl",
                    "-sk",
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    "-H",
                    "Host: example.test",
                    url,
                ],
                capture_output=True,
                text=True,
            )
            return result.stdout

        assert status(f"https://127.0.0.1:{https}/api/v1/metrics") == "404"
        assert (
            status(f"https://127.0.0.1:{https}/api/v1/health") == "502"
        )  # reached the (absent) upstream
        status(
            f"https://127.0.0.1:{https}/api/v1/telephony/ws/7/3/42/1800000300.MEDIATOKEN123"
        )
        status(
            f"https://127.0.0.1:{https}/api/v1/telephony/telnyx/events/42?token=EVENTTOKEN456&x=1"
        )
        status(
            f"https://127.0.0.1:{https}/api/v1/telephony/ws/ari?app=a&token=ARITOKEN789"
        )
        assert (
            status(f"http://127.0.0.1:{http}/api/v1/telephony/ws/7/3/42/PLAINTOKEN000")
            == "301"
        )
        time.sleep(0.5)
        logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
        lines = (logs.stdout + logs.stderr).splitlines()
        access = [
            line for line in lines if re.search(r'"GET /api/v1/[^"]*" \d{3}', line)
        ]
        assert len(access) >= 6
        for line in access:
            for secret in (
                "MEDIATOKEN123",
                "EVENTTOKEN456",
                "ARITOKEN789",
                "PLAINTOKEN000",
            ):
                assert secret not in line, line
        assert any("/42/[REDACTED]" in line for line in access)
        assert any("token=[REDACTED]" in line for line in access)
        # nginx's own error log prints the raw request line when the upstream fails and
        # cannot be masked, so credential routes log errors at `crit` only (the full
        # failure matrix is in test_nginx_token_logging.py). An ordinary path still logs.
        errors = [line for line in lines if "[error]" in line]
        assert any("/api/v1/health" in line for line in errors)
        for secret in (
            "MEDIATOKEN123",
            "EVENTTOKEN456",
            "ARITOKEN789",
            "PLAINTOKEN000",
        ):
            assert not [line for line in errors if secret in line], secret
    finally:
        subprocess.run(["docker", "stop", name], capture_output=True)


def test_the_chart_will_not_render_without_an_explicit_proxy_range_or_with_a_wildcard():
    base = ["template", "r", "/chart", *BASE]
    for value, needle in (
        ("", "is required"),
        ("*", "must not contain"),
        ("10.0.0.0/8\\,*", "must not contain"),
    ):
        result = helm(*base, "--set", f"web.forwardedAllowIps={value}")
        assert result.returncode != 0, value
        assert needle in result.stderr, (value, result.stderr[-300:])


def test_the_proxy_range_reaches_the_web_pods_exactly():
    docs = render("--set", "web.forwardedAllowIps=10.42.0.0/16")
    assert deployment_env(docs, "-web")["FORWARDED_ALLOW_IPS"] == "10.42.0.0/16"


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_no_compose_file_trusts_every_proxy_peer(compose):
    env = yaml.safe_load(text(compose))["services"]["api"]["environment"]
    value = str(env["FORWARDED_ALLOW_IPS"])
    assert "*" not in value, value


def test_the_production_compose_requires_the_proxy_range():
    env = yaml.safe_load(text("deploy/hostinger/docker-compose.yaml"))["services"][
        "api"
    ]["environment"]
    assert env["FORWARDED_ALLOW_IPS"].startswith("${FORWARDED_ALLOW_IPS:?")
