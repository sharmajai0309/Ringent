"""A throwaway nginx for tests: the repo's own config, a synthetic credential, a broken upstream.

Everything here is local: containers from the nginx:alpine image already on the machine,
loopback upstreams, made-up tokens. Nothing is pulled and nothing leaves the host.
"""

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
IMAGE = "nginx:alpine"
BLACKHOLE = "while true; do sleep 30 | nc -l -p {port} >/dev/null 2>&1; done"
UPGRADE = [
    "-H",
    "Connection: Upgrade",
    "-H",
    "Upgrade: websocket",
    "-H",
    "Sec-WebSocket-Version: 13",
    "-H",
    "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
]


def unavailable(*tools: str) -> str | None:
    """Why the lab cannot run here, or None."""
    for tool in ("docker", *tools):
        if shutil.which(tool) is None:
            return f"{tool} is not installed"
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        return "the docker daemon is not running"
    if subprocess.run(
        ["docker", "image", "inspect", IMAGE], capture_output=True
    ).returncode:
        return f"image {IMAGE} is not present locally (tests never pull)"
    return None


def render_remote(workers: int = 1) -> Path:
    """Render the remote template with the product's own function and a throwaway cert."""
    work = Path(tempfile.mkdtemp(prefix="nginxlab-"))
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
    script = (
        f"cd '{ROOT}' && source scripts/lib/setup_common.sh && "
        f"RINGENT_DEPLOY_PROJECT_DIR='{ROOT}' PUBLIC_HOST=example.test FASTAPI_WORKERS={workers} "
        f"ringent_render_remote_nginx_conf '{ROOT}' '{work}/out/default.conf'"
    )
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-300:]
    return work


def retarget(conf: str, port: int) -> str:
    """Point the API upstream of the remote config, or of the local gateway, at one local port."""
    conf = re.sub(
        r"server api:\d+ max_fails=3 fail_timeout=10s;",
        f"server 127.0.0.1:{port} max_fails=3 fail_timeout=10s;",
        conf,
    )
    # the local gateway resolves the API through Docker DNS; use a literal address instead
    return conf.replace(
        "set $api http://api:8000;", f"set $api http://127.0.0.1:{port};"
    )


@contextlib.contextmanager
def proxy(
    conf: str,
    work: Path,
    *,
    tls: bool = True,
    network: str | None = None,
    upstream_cmds=(),
):
    """Run nginx with ``conf`` as conf.d/default.conf. Yields a callable and a log reader."""
    name = f"nginxlab-{os.getpid()}-{int(time.time() * 1000) % 100000}"
    (work / "out/default.conf").write_text(conf)
    (work / "out/extra.conf").write_text(
        "server { listen 127.0.0.1:8100; access_log off; return 444; }\n"
    )
    command = [
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "-p",
        "127.0.0.1::443" if tls else "127.0.0.1::80",
    ]
    if network:
        command += ["--network", network]
    else:
        command += [
            "--add-host",
            "api:127.0.0.1",
            "--add-host",
            "ui:127.0.0.1",
            "--add-host",
            "minio:127.0.0.1",
        ]
    command += [
        "-v",
        f"{work}/out/default.conf:/etc/nginx/conf.d/default.conf:ro",
        "-v",
        f"{work}/out/extra.conf:/etc/nginx/conf.d/extra.conf:ro",
        "-v",
        f"{work}/certs:/etc/nginx/certs:ro",
        IMAGE,
    ]
    started = subprocess.run(command, capture_output=True, text=True)
    assert started.returncode == 0, started.stderr[-300:]
    try:
        time.sleep(1.2)
        for cmd in upstream_cmds:
            subprocess.run(["docker", "exec", "-d", name, "sh", "-c", cmd])
        time.sleep(0.4)
        mapped = (
            subprocess.run(
                ["docker", "port", name, "443/tcp" if tls else "80/tcp"],
                capture_output=True,
                text=True,
            )
            .stdout.strip()
            .splitlines()[0]
        )
        port = int(mapped.rsplit(":", 1)[1])
        scheme = "https" if tls else "http"

        def request(path: str, headers=(), background=False):
            args = [
                "curl",
                "-sk",
                "-m",
                "8",
                "-o",
                "/dev/null",
                "-w",
                "%{http_code}",
                "-H",
                "Host: example.test",
                *headers,
                f"{scheme}://127.0.0.1:{port}{path}",
            ]
            if background:
                return subprocess.Popen(args, stdout=subprocess.DEVNULL)
            return subprocess.run(args, capture_output=True, text=True).stdout

        def logs() -> list[str]:
            time.sleep(0.8)
            out = subprocess.run(
                ["docker", "logs", name], capture_output=True, text=True
            )
            return (out.stdout + out.stderr).splitlines()

        yield request, logs
    finally:
        subprocess.run(["docker", "stop", name], capture_output=True)


def error_lines(lines: list[str]) -> list[str]:
    """Error-log lines (not the access log) at error level or above."""
    return [l for l in lines if re.search(r"\[(error|crit|alert|emerg)\]", l)]


def access_lines(lines: list[str]) -> list[str]:
    return [
        l
        for l in lines
        if re.search(r'"[A-Z]+ /[^"]*" \d{3} ', l) and "[error]" not in l
    ]
