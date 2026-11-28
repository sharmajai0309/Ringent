"""scripts/staging_preflight.py: the checks run before any real call, and nothing it prints is a secret."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/staging_preflight.py"
STRONG = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"


@pytest.fixture
def pre():
    spec = importlib.util.spec_from_file_location("staging_preflight", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.RESULTS.clear()
    return module


def statuses(pre):
    return {name: status for status, name, _ in pre.RESULTS}


def test_the_local_oss_mode_is_not_staging(pre):
    pre.check_mode({"ENVIRONMENT": "local", "DEPLOYMENT_MODE": "oss"})
    pre.check_mode({})
    assert [s for s, *_ in pre.RESULTS] == ["FAIL", "FAIL"]


@pytest.mark.parametrize(
    "env",
    [
        {"ENVIRONMENT": "production", "DEPLOYMENT_MODE": "oss"},
        {"ENVIRONMENT": "staging", "DEPLOYMENT_MODE": "saas"},
    ],
)
def test_a_reachable_deployment_mode_passes(pre, env):
    pre.check_mode(env)
    assert statuses(pre)["deployment mode"] == "PASS"


@pytest.mark.parametrize(
    "secret,expected",
    [("", "FAIL"), ("short", "FAIL"), ("changeme" * 6, "FAIL"), (STRONG, "PASS")],
)
def test_the_media_token_secret_must_be_strong(pre, secret, expected):
    pre.check_media_token({"TELEPHONY_WS_TOKEN_SECRET": secret})
    assert statuses(pre)["TELEPHONY_WS_TOKEN_SECRET"] == expected


def test_enforcement_and_lifetime_are_checked(pre):
    pre.check_media_token(
        {
            "TELEPHONY_WS_TOKEN_SECRET": STRONG,
            "TELEPHONY_WS_TOKEN_ENFORCE": "false",
            "TELEPHONY_WS_TOKEN_TTL_SECONDS": "5",
        }
    )
    result = statuses(pre)
    assert result["TELEPHONY_WS_TOKEN_ENFORCE"] == "FAIL"
    assert result["TELEPHONY_WS_TOKEN_TTL_SECONDS"] == "FAIL"


@pytest.mark.parametrize(
    "env,expected",
    [
        ({}, "PASS"),
        ({"ENABLE_PROMETHEUS_METRICS": "true"}, "FAIL"),
        (
            {"ENABLE_PROMETHEUS_METRICS": "true", "RINGENT_DEVOPS_SECRET": "x" * 31},
            "FAIL",
        ),
        (
            {"ENABLE_PROMETHEUS_METRICS": "true", "RINGENT_DEVOPS_SECRET": STRONG},
            "PASS",
        ),
    ],
)
def test_metrics_need_a_secret_when_on(pre, env, expected):
    pre.check_metrics(env)
    assert statuses(pre)["metrics"] == expected


def test_the_connection_budget_counts_every_process(pre):
    # 3 uvicorn workers x 2 replicas + 2 ARQ + the ARI manager and the orchestrator
    assert pre.connection_budget(15, 0, 3, 1, 2, 2) == (3 * 2 + 1 * 2 + 2) * 15
    assert pre.connection_budget(5, 10, 1, 1, 1, 1) == 4 * 15


class Args:
    web_replicas, arq_replicas = 2, 1
    max_web_replicas, max_arq_replicas = 10, 4


def test_the_budget_is_judged_against_the_real_limit_at_the_maximum(pre):
    settings = {"DB_POOL_SIZE": 15, "DB_MAX_OVERFLOW": 0}
    pre.check_budget({"FASTAPI_WORKERS": "2"}, settings, 100, 3, Args)
    assert (
        statuses(pre)["database connection budget"] == "FAIL"
    )  # 10x2+4+2 = 26 procs x 15
    pre.RESULTS.clear()
    pre.check_budget({"FASTAPI_WORKERS": "2"}, settings, 1000, 3, Args)
    assert statuses(pre)["database connection budget"] == "PASS"


def test_an_unread_max_connections_is_unknown_not_fine(pre):
    pre.check_budget({}, {"DB_POOL_SIZE": 5, "DB_MAX_OVERFLOW": 10}, None, 0, Args)
    assert statuses(pre)["database connection budget"] == "UNKNOWN"


def test_nothing_printed_is_a_secret(pre, capsys):
    env = {
        "TELEPHONY_WS_TOKEN_SECRET": STRONG,
        "RINGENT_DEVOPS_SECRET": "devops-sentinel-" + "z" * 30,
        "ENABLE_PROMETHEUS_METRICS": "true",
        "DATABASE_URL": "postgresql://user:password-sentinel@db/app",
    }
    pre.check_media_token(env)
    pre.check_metrics(env)
    pre.check_mode(env)
    out = capsys.readouterr().out
    for sentinel in (STRONG, "devops-sentinel", "password-sentinel"):
        assert sentinel not in out


def test_the_migration_head_is_the_one_in_the_code(pre):
    heads = pre.migration_heads()
    assert len(heads) == 1
