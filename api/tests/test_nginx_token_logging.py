"""Credentials in URLs must not reach nginx's own error log.

nginx writes the raw request line (and the upstream URL) into its error log whenever an
upstream fails, and that format cannot be masked. These tests run the repo's own proxy
configs in a throwaway container, break the upstream six different ways, and read what
nginx actually logged. Every token below is made up; nothing leaves the machine.
"""

import re
import shutil
import time

import pytest

from api.tests.support import nginx_lab

REASON = nginx_lab.unavailable("curl", "openssl", "bash")
needs_lab = pytest.mark.skipif(REASON is not None, reason=REASON or "")

T = "SYNTHETICTOKEN4242"
CREDENTIAL_PATHS = [
    f"/api/v1/telephony/ws/7/3/42/1800000300.{T}",
    f"/api/v1/telephony/telnyx/events/42?token={T}&x=1",
    f"/api/v1/telephony/ws/ari?app=a&token={T}",
    f"/api/v1/auth/invites/{T}",
    f"/api/v1/telephony/twilio/transfer-audio/{T}",
    f"/api/v1/telephony/cloudonix/transfer-result/tx-9?token={T}",
    f"/api/v1/public/embed/config/{T}",
    f"/api/v1/ws/public/signaling/{T}",
    f"/api/v1/agent-stream/twilio/{T}",
]
BLACKHOLE_PORT = 8200


def _block(conf: str, header: str) -> str:
    start = conf.index(header)
    depth, i = 0, conf.index("{", start)
    begin = i
    while True:
        depth += conf[i] == "{"
        depth -= conf[i] == "}"
        if depth == 0:
            return conf[begin + 1 : i]
        i += 1


def _without_error_log(block: str) -> list[str]:
    return [l.strip() for l in block.splitlines() if l.strip() and "error_log" not in l]


@pytest.fixture(scope="module")
def remote():
    work = nginx_lab.render_remote()
    yield work, (work / "out/default.conf").read_text()
    shutil.rmtree(work, ignore_errors=True)


@pytest.fixture(scope="module")
def gateway(remote):
    work, _ = remote
    return work, (nginx_lab.ROOT / "deploy/local/gateway.conf").read_text()


def _blackhole():
    return [nginx_lab.BLACKHOLE.format(port=BLACKHOLE_PORT)]


def _run(conf, work, paths, *, tls, headers=(), upstream_cmds=()):
    with nginx_lab.proxy(conf, work, tls=tls, upstream_cmds=upstream_cmds) as (
        get,
        logs,
    ):
        codes = [get(p, headers) for p in paths]
        return codes, logs()


def _assert_clean(codes, lines, expected):
    assert codes == [expected] * len(codes), codes
    leaked = [l for l in lines if T in l]
    assert not leaked, (
        f"{len(leaked)} log lines carry the token, e.g. {leaked[0][:160]}"
    )


# --- the structural guarantees (no container needed) -------------------------------------


@pytest.mark.parametrize("name", ["remote", "gateway"])
def test_the_credential_location_proxies_exactly_like_the_ordinary_api_location(
    name, remote, gateway
):
    conf = (remote if name == "remote" else gateway)[1]
    credential = _block(conf, "location ~ ^/api/v1/(")
    ordinary = _block(conf, "location /api/v1/ {")
    assert _without_error_log(credential) == _without_error_log(ordinary)
    assert re.search(r"^\s*error_log \S+ crit;", credential, re.M)
    assert "error_log" not in ordinary  # everything else keeps full diagnostics


def test_the_invite_location_keeps_the_auth_rate_limit(remote):
    conf = remote[1]
    invites = _block(conf, "location ~ ^/api/v1/auth/invites/")
    auth = _block(conf, "location /api/v1/auth/ {")
    assert _without_error_log(invites) == _without_error_log(auth)
    assert any(l.strip().startswith("limit_req ") for l in invites.splitlines())


def _route_samples():
    from api.app import app

    samples = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        params = re.findall(r"{(\w+)}", path)
        carries_credential = any("token" in p for p in params) or re.search(
            r"/api/v1/(telephony/(ws|telnyx/events|cloudonix/transfer-result)|ws/|public/|agent-stream/)",
            path,
        )
        if path.startswith("/api/v1/") and carries_credential:
            samples.add(re.sub(r"{\w+(:\w+)?}", T, path))
    return sorted(samples)


@pytest.mark.parametrize("name", ["remote", "gateway"])
def test_every_route_that_takes_a_credential_in_its_path_is_in_a_credential_location(
    name, remote, gateway
):
    """A route added later with a `token` path parameter fails here until nginx covers it."""
    conf = (remote if name == "remote" else gateway)[1]
    patterns = re.findall(r"location ~ (\^/api/v1/\S+) \{", conf)
    samples = _route_samples()
    assert len(samples) >= 15, (
        samples
    )  # the enumeration itself must not silently go empty
    uncovered = [s for s in samples if not any(re.match(p, s) for p in patterns)]
    assert not uncovered, uncovered


# --- what nginx really logs -------------------------------------------------------------


@needs_lab
@pytest.mark.parametrize("name", ["remote", "gateway"])
def test_a_refused_upstream_leaves_no_token_in_the_error_log_but_ordinary_paths_still_log(
    name, remote, gateway
):
    work, conf = remote if name == "remote" else gateway
    tls = name == "remote"
    paths = [*CREDENTIAL_PATHS, "/api/v1/health"]
    codes, lines = _run(nginx_lab.retarget(conf, 9), work, paths, tls=tls)
    _assert_clean(codes, lines, "502")
    errors = nginx_lab.error_lines(lines)
    # the control: a path without a credential is still diagnosed in full
    assert any("connect() failed" in l and "/api/v1/health" in l for l in errors), (
        errors[:3]
    )


@needs_lab
@pytest.mark.parametrize("name", ["remote", "gateway"])
def test_a_refused_websocket_upgrade_leaves_no_token_in_the_error_log(
    name, remote, gateway
):
    work, conf = remote if name == "remote" else gateway
    codes, lines = _run(
        nginx_lab.retarget(conf, 9),
        work,
        CREDENTIAL_PATHS,
        tls=name == "remote",
        headers=nginx_lab.UPGRADE,
    )
    _assert_clean(codes, lines, "502")


@needs_lab
def test_an_upstream_that_closes_without_answering_leaves_no_token(remote):
    work, conf = remote
    codes, lines = _run(
        nginx_lab.retarget(conf, 8100), work, CREDENTIAL_PATHS, tls=True
    )
    _assert_clean(codes, lines, "502")


@needs_lab
@pytest.mark.parametrize(
    "name,path",
    [("remote", CREDENTIAL_PATHS[i]) for i in (0, 1, 2, 4)]
    + [("gateway", CREDENTIAL_PATHS[0])],
)
def test_an_upstream_that_never_answers_leaves_no_token(name, path, remote, gateway):
    # One path per container: the stand-in upstream serves a single silent connection.
    # (The invite location has nginx's default 60 s read timeout, so it is not waited for.)
    work, conf = remote if name == "remote" else gateway
    conf = nginx_lab.retarget(conf, BLACKHOLE_PORT).replace(
        "proxy_read_timeout 3600s", "proxy_read_timeout 1s"
    )
    codes, lines = _run(
        conf, work, [path], tls=name == "remote", upstream_cmds=_blackhole()
    )
    _assert_clean(codes, lines, "504")


@needs_lab
def test_a_dead_upstream_group_after_repeated_failures_leaves_no_token(remote):
    work, conf = remote
    codes, lines = _run(
        nginx_lab.retarget(conf, 9), work, CREDENTIAL_PATHS * 2, tls=True
    )
    _assert_clean(codes, lines, "502")


@needs_lab
def test_the_connection_limit_refusal_leaves_no_token(remote):
    work, conf = remote
    conf = (
        nginx_lab.retarget(conf, BLACKHOLE_PORT)
        .replace("limit_conn ringent_conn 200;", "limit_conn ringent_conn 1;")
        .replace("proxy_read_timeout 3600s", "proxy_read_timeout 6s")
    )
    path = CREDENTIAL_PATHS[0]
    with nginx_lab.proxy(conf, work, upstream_cmds=_blackhole()) as (get, logs):
        holder = get(path, background=True)  # occupies the one allowed connection
        time.sleep(0.6)
        second = get(path)
        holder.wait()
        lines = logs()
    assert second == "429"
    assert not [l for l in lines if T in l and "[error]" in l]


@needs_lab
@pytest.mark.parametrize("name", ["remote", "gateway"])
def test_the_access_log_masks_the_credentials_and_says_what_the_upstream_did(
    name, remote, gateway
):
    """Silenced upstream errors are replaced by fields on the (redacted) access line."""
    work, conf = remote if name == "remote" else gateway
    paths = [*CREDENTIAL_PATHS, "/api/v1/health?api_key=SYNTHETICAPIKEY777"]
    _, lines = _run(nginx_lab.retarget(conf, 9), work, paths, tls=name == "remote")
    access = nginx_lab.access_lines(lines)
    assert len(access) >= len(paths)
    for secret in (T, "SYNTHETICAPIKEY777"):
        assert not [l for l in access if secret in l]
    assert all(
        "[REDACTED]" in l for l in access if "SYNTHETIC" not in l and "/health" not in l
    )
    for field in ("rt=", "upstream=", "upstream_status=", "upstream_time="):
        assert all(field in l for l in access), field
    assert any("api_key=[REDACTED]" in l for l in access)
