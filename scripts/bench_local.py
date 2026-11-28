#!/usr/bin/env python3
"""Local, offline micro-benchmarks for the parts of a call that Ringent itself owns.

    set -a; . api/.env.test; set +a
    python scripts/bench_local.py --json out.json

What it measures (every number has its sample count): token mint/verify cost; Silero VAD
session reuse against loading a model per call (and that concurrent analyzers stay
independent); PostgreSQL pool checkout latency and saturation; Redis latency for the
operation the transfer claims use; two in-process API paths; and asyncio event-loop lag
while a mixed load runs.

What it does NOT measure: speech-to-text, the language model, text-to-speech, the
carrier, WebRTC or caller-heard latency. No provider is contacted and nothing is billed:
the only network peers are the PostgreSQL and Redis named by DATABASE_URL and REDIS_URL,
and the script refuses to run against a non-local host unless --allow-remote is given.
Results depend on the machine; compare runs from the same machine only.
"""

import argparse
import asyncio
import gc
import json
import os
import platform
import resource
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipecat/src"))

LOCAL_HOSTS = {
    "localhost",
    "127.0.0.1",
    "::1",
    "postgres",
    "redis",
    "host.docker.internal",
}


def summarize(samples_ms: list[float]) -> dict:
    ordered = sorted(samples_ms)

    def pct(p):
        if not ordered:
            return None
        return round(ordered[min(len(ordered) - 1, int(p / 100 * len(ordered)))], 3)

    return {
        "n": len(ordered),
        "p50_ms": pct(50),
        "p95_ms": pct(95),
        "p99_ms": pct(99),
        "mean_ms": round(statistics.fmean(ordered), 3) if ordered else None,
        "max_ms": round(ordered[-1], 3) if ordered else None,
    }


def rss_mb() -> float:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(value / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)


def refuse_remote(allow: bool) -> None:
    for name in ("DATABASE_URL", "REDIS_URL"):
        host = urlparse(os.environ.get(name, "")).hostname or ""
        if host not in LOCAL_HOSTS and not allow:
            raise SystemExit(
                f"{name} points at {host!r}, not a local host; pass --allow-remote to benchmark it"
            )


# --- tokens ---------------------------------------------------------------------------------------


def bench_tokens(n: int) -> dict:
    from api import constants
    from api.services.telephony import ws_auth

    constants.TELEPHONY_WS_TOKEN_SECRET = "bench-secret-" + "x" * 40
    out = {}

    def run(label, fn):
        samples = []
        for _ in range(n):
            start = time.perf_counter()
            fn()
            samples.append((time.perf_counter() - start) * 1000)
        out[label] = summarize(samples)

    token = ws_auth.mint_ws_token(1, 2, 3)
    run("media token mint", lambda: ws_auth.mint_ws_token(1, 2, 3))
    run("media token verify", lambda: ws_auth.verify_ws_token(1, 2, 3, token))
    run(
        "media token verify (rejected)",
        lambda: ws_auth.verify_ws_token(1, 2, 3, "1.bad"),
    )
    transfer = ws_auth.mint_transfer_callback_token("cloudonix", "tx")
    run(
        "transfer token verify",
        lambda: ws_auth.verify_transfer_callback_token("cloudonix", "tx", transfer),
    )
    return out


# --- Silero ---------------------------------------------------------------------------------------


def bench_silero(n: int) -> dict:
    import numpy as np
    import onnxruntime
    from pipecat.audio.vad import silero

    path = silero._model_file_path()
    silero.preload_silero_session()
    shared, per_call = [], []
    for _ in range(n):
        start = time.perf_counter()
        silero.SileroVADAnalyzer(sample_rate=16000)
        shared.append((time.perf_counter() - start) * 1000)
    # What every call paid before session reuse: building a fresh ONNX session.
    opts = onnxruntime.SessionOptions()
    opts.inter_op_num_threads = opts.intra_op_num_threads = 1
    for _ in range(max(5, n // 3)):
        start = time.perf_counter()
        onnxruntime.InferenceSession(
            path, providers=["CPUExecutionProvider"], sess_options=opts
        )
        per_call.append((time.perf_counter() - start) * 1000)

    # Independence: analyzers sharing one session must give the answers they give alone.
    rng = np.random.default_rng(7)
    streams = [
        rng.integers(-3000, 3000, 512 * 40, dtype=np.int16).tobytes() for _ in range(6)
    ]

    def run_stream(data):
        analyzer = silero.SileroVADAnalyzer(sample_rate=16000)
        return [
            round(float(analyzer.voice_confidence(data[i : i + 1024])), 5)
            for i in range(0, len(data), 1024)
        ]

    frame = streams[0][:1024]
    analyzer = silero.SileroVADAnalyzer(sample_rate=16000)
    frames = []
    for _ in range(2000):
        start = time.perf_counter()
        analyzer.voice_confidence(frame)
        frames.append((time.perf_counter() - start) * 1000)

    alone = [run_stream(stream) for stream in streams]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=6) as pool:
        together = list(pool.map(run_stream, streams))
    return {
        "analyzer construction, shared session": summarize(shared),
        "InferenceSession load (the old per-call cost)": summarize(per_call),
        "voice_confidence per 32 ms frame (512 samples at 16 kHz), one thread": summarize(
            frames
        ),
        "concurrent analyzers match their solo results": alone == together,
        "concurrent streams": len(streams),
    }


# --- PostgreSQL -------------------------------------------------------------------------------------


async def bench_database(samples: int) -> dict:
    from sqlalchemy import text

    from api.db import db_client

    engine = db_client.engine
    pool = engine.pool
    out: dict = {
        "pool": f"size={pool.size()} overflow_limit={getattr(pool, '_max_overflow', '?')}"
    }

    async def one():
        start = time.perf_counter()
        async with db_client.async_session() as session:
            await session.execute(text("select 1"))
        return (time.perf_counter() - start) * 1000

    await one()  # connection warm-up is not what is being measured
    out["select 1, sequential"] = summarize([await one() for _ in range(samples)])

    size = int(pool.size()) + int(getattr(pool, "_max_overflow", 0))
    for concurrency in (max(1, size // 3), size, size * 2):
        # Hold each connection for 20 ms, as a short query would, to make the pool the bottleneck.
        async def held():
            start = time.perf_counter()
            async with db_client.async_session() as session:
                await session.execute(text("select pg_sleep(0.02)"))
            return (time.perf_counter() - start) * 1000

        results = await asyncio.gather(
            *(held() for _ in range(concurrency * 4)), return_exceptions=True
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        out[f"{concurrency} concurrent x4, 20 ms held"] = {
            **summarize([r for r in results if not isinstance(r, BaseException)]),
            "errors": len(errors),
            "error_types": sorted({type(e).__name__ for e in errors}),
        }
    async with engine.connect() as connection:
        out["max_connections"] = int(
            (await connection.execute(text("show max_connections"))).scalar()
        )
    return out


# --- Redis ------------------------------------------------------------------------------------------


async def bench_redis(samples: int) -> dict:
    import redis.asyncio as aioredis

    client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    prefix = f"bench:{os.getpid()}:"
    out = {}
    try:
        await client.ping()
        gets, claims = [], []
        for i in range(samples):
            start = time.perf_counter()
            await client.set(f"{prefix}{i}", "1", ex=30, nx=True)
            claims.append((time.perf_counter() - start) * 1000)
            start = time.perf_counter()
            await client.get(f"{prefix}{i}")
            gets.append((time.perf_counter() - start) * 1000)
        out["SET NX EX (transfer claim)"] = summarize(claims)
        out["GET"] = summarize(gets)
        wins = await asyncio.gather(
            *(client.set(f"{prefix}race", "1", ex=30, nx=True) for _ in range(200))
        )
        out["200 simultaneous SET NX, winners"] = sum(1 for w in wins if w)
    finally:
        keys = [k async for k in client.scan_iter(f"{prefix}*")]
        if keys:
            await client.delete(*keys)
        await client.aclose()
    return out


# --- in-process API paths ----------------------------------------------------------------------------


async def bench_api(samples: int) -> dict:
    import httpx

    from api import constants
    from api.app import app

    constants.TELEPHONY_WS_TOKEN_SECRET = (
        constants.TELEPHONY_WS_TOKEN_SECRET or "bench-secret-" + "x" * 40
    )
    out = {}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="https://bench.local"
    ) as client:
        paths = {
            "POST cloudonix transfer-result without a token (refused, no I/O)": "/api/v1/telephony/cloudonix/transfer-result/bench",
            "POST twilio transfer-result, unknown transfer (one Redis read)": "/api/v1/telephony/transfer-result/bench",
        }
        for label, path in paths.items():
            await client.post(path, data={})
            times = []
            codes = set()
            for _ in range(samples):
                start = time.perf_counter()
                response = await client.post(path, data={})
                times.append((time.perf_counter() - start) * 1000)
                codes.add(response.status_code)
            out[label] = {**summarize(times), "status_codes": sorted(codes)}
    return out


# --- what a stalled consumer costs --------------------------------------------------------------------


def bench_queue_memory(frames: int = 5000) -> dict:
    """Memory held by audio frames waiting in an unbounded queue (the Pipecat input queue).

    Real frame objects, 20 ms of 16 kHz 16-bit mono each (640 bytes of audio), measured
    with tracemalloc, then scaled to the rate at which a telephony socket delivers them.
    """
    import tracemalloc

    from pipecat.frames.frames import InputAudioRawFrame

    queue: asyncio.Queue = asyncio.Queue()
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    for _ in range(frames):
        queue.put_nowait(
            InputAudioRawFrame(audio=os.urandom(640), sample_rate=16000, num_channels=1)
        )
    held = tracemalloc.get_traced_memory()[0] - before
    tracemalloc.stop()
    per_frame = held / frames
    per_second = per_frame * 50  # one frame per 20 ms
    return {
        "frames measured": frames,
        "bytes held per queued 20 ms frame": round(per_frame),
        "MB per second of stalled audio, one call": round(per_second / 1e6, 3),
        "MB for a 10 minute stall, one call": round(per_second * 600 / 1e6, 1),
    }


# --- event-loop lag under mixed load ------------------------------------------------------------------


async def bench_loop_lag(seconds: float, workers: int) -> dict:
    from sqlalchemy import text

    from api.db import db_client

    lags: list[float] = []
    stop = asyncio.Event()

    async def ticker():
        interval = 0.01
        while not stop.is_set():
            expected = time.perf_counter() + interval
            await asyncio.sleep(interval)
            lags.append(max(0.0, (time.perf_counter() - expected) * 1000))

    async def worker():
        while not stop.is_set():
            async with db_client.async_session() as session:
                await session.execute(text("select 1"))

    tasks = [asyncio.create_task(ticker())] + [
        asyncio.create_task(worker()) for _ in range(workers)
    ]
    await asyncio.sleep(seconds)
    stop.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    return {f"{workers} DB workers for {seconds:.0f}s": summarize(lags)}


def environment() -> dict:
    import importlib.metadata as md

    def version(name):
        try:
            return md.version(name)
        except md.PackageNotFoundError:
            return None

    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "onnxruntime": version("onnxruntime"),
        "sqlalchemy": version("sqlalchemy"),
        "fastapi": version("fastapi"),
        "uvicorn": version("uvicorn"),
    }


async def main_async(args) -> dict:
    report: dict = {
        "environment": environment(),
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    report["tokens"] = bench_tokens(args.token_samples)
    report["silero"] = bench_silero(args.silero_samples)
    report["database"] = await bench_database(args.samples)
    report["redis"] = await bench_redis(args.samples)
    report["api paths (in-process ASGI)"] = await bench_api(args.samples)
    report["stalled audio queue"] = bench_queue_memory()
    report["event loop"] = await bench_loop_lag(args.lag_seconds, args.lag_workers)
    gc.collect()
    report["peak_rss_mb"] = rss_mb()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--samples", type=int, default=300)
    parser.add_argument("--token-samples", type=int, default=20000)
    parser.add_argument("--silero-samples", type=int, default=30)
    parser.add_argument("--lag-seconds", type=float, default=10)
    parser.add_argument("--lag-workers", type=int, default=8)
    parser.add_argument("--json", help="write the report to this file")
    parser.add_argument("--allow-remote", action="store_true")
    args = parser.parse_args()
    refuse_remote(args.allow_remote)
    report = asyncio.run(main_async(args))
    text = json.dumps(report, indent=2, default=str)
    if args.json:
        Path(args.json).write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
