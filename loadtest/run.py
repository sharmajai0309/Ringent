"""Ramp concurrent calls in stages and record the server's cost per call.

For each stage, N callers start (spread over the ramp window), hold their calls,
and hang up. Meanwhile the API container's CPU and memory (``docker stats``) and
the worker's active calls and event-loop lag (``/health/active-calls``) are
sampled. Results go to a JSON file that report.py turns into a summary.

Usage:
  python run.py --seed seed.json --speech speech.wav --stages 1,5,10,20 \\
      --container ringent-loadtest-api-1 --devops-secret ... --out results.json
"""

import argparse
import asyncio
import json
import re
import statistics
import time

import aiohttp

from loadgen import load_speech, run_call

UNITS = {"B": 1, "KB": 1e3, "KIB": 1024, "MB": 1e6, "MIB": 1024**2, "GB": 1e9, "GIB": 1024**3}


def _to_mib(text: str) -> float:
    match = re.match(r"([\d.]+)\s*([A-Za-z]+)", text.strip())
    if not match:
        return 0.0
    value, unit = float(match.group(1)), match.group(2).upper()
    return value * UNITS.get(unit, 1) / 1024**2


async def docker_stats(container: str) -> dict | None:
    proc = await asyncio.create_subprocess_exec(
        "docker",
        "stats",
        "--no-stream",
        "--format",
        "{{json .}}",
        container,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await proc.communicate()
    if proc.returncode != 0 or not out.strip():
        return None
    stats = json.loads(out.decode().splitlines()[0])
    return {
        "cpu_pct": float(stats["CPUPerc"].rstrip("%") or 0),
        "mem_mib": _to_mib(stats["MemUsage"].split("/")[0]),
    }


_PROCESSES: dict[int, object] = {}


def process_stats(pid: int) -> dict | None:
    """CPU and memory of a local API process (and its children), for runs without Docker.

    ``Process`` objects are kept between samples: ``cpu_percent`` measures the time since
    the previous call on the same object, so a fresh object would always read 0.
    RSS on macOS leaves out compressed memory, so memory there is a lower bound.
    """
    try:
        import psutil

        process = _PROCESSES.setdefault(pid, psutil.Process(pid))
        family = [process]
        for child in process.children(recursive=True):
            family.append(_PROCESSES.setdefault(child.pid, child))
        return {
            "cpu_pct": sum(p.cpu_percent(interval=None) for p in family),
            "mem_mib": sum(p.memory_info().rss for p in family) / 1024**2,
        }
    except Exception:
        return None


async def worker_stats(http: aiohttp.ClientSession, api: str, secret: str) -> dict | None:
    try:
        async with http.get(
            f"{api}/api/v1/health/active-calls",
            headers={"X-Ringent-Devops-Secret": secret},
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status != 200:
                return None
            return await resp.json()
    except Exception:
        return None


async def sample_until(stop: asyncio.Event, args, samples: list[dict]) -> None:
    async with aiohttp.ClientSession() as http:
        while not stop.is_set():
            t = time.monotonic()
            docker, worker = await asyncio.gather(
                asyncio.sleep(0, result=process_stats(args.pid))
                if args.pid
                else docker_stats(args.container),
                worker_stats(http, args.api, args.devops_secret),
            )
            samples.append({"t": t, **(docker or {}), **(worker or {})})
            try:
                await asyncio.wait_for(stop.wait(), timeout=args.sample_every)
            except TimeoutError:
                pass


def _pct(values: list[float], q: float) -> float | None:
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


async def run_stage(n: int, args, embed_token: str, speech) -> dict:
    samples: list[dict] = []
    stop = asyncio.Event()
    sampler = asyncio.create_task(sample_until(stop, args, samples))

    async def delayed(i: int):
        await asyncio.sleep(args.ramp_seconds * i / max(1, n))
        return await run_call(i, args.api, embed_token, speech, args.call_seconds, args.turn_period)

    started = time.monotonic()
    results = await asyncio.gather(*(delayed(i) for i in range(n)))
    await asyncio.sleep(args.cooldown)
    stop.set()
    await sampler

    # The plateau: samples while (nearly) every call of the stage was up.
    plateau = [s for s in samples if (s.get("active_calls") or 0) >= max(1, int(n * 0.9))]
    window = plateau or samples
    ok = [r for r in results if r.ok]
    return {
        "concurrency": n,
        "started_at": started,
        "calls": [r.to_dict() for r in results],
        "success_rate": len(ok) / n,
        "init_p95_s": _pct([r.init_s for r in results], 0.95),
        "connect_p95_s": _pct([r.connected_s for r in results], 0.95),
        "first_bot_audio_p50_s": _pct([r.first_bot_audio_s for r in ok], 0.5),
        "first_bot_audio_p95_s": _pct([r.first_bot_audio_s for r in ok], 0.95),
        "peak_mem_mib": max((s.get("mem_mib") or 0 for s in samples), default=0),
        "plateau_mem_mib": statistics.mean([s["mem_mib"] for s in window if "mem_mib" in s] or [0]),
        "plateau_cpu_pct": statistics.mean([s["cpu_pct"] for s in window if "cpu_pct" in s] or [0]),
        "peak_cpu_pct": max((s.get("cpu_pct") or 0 for s in samples), default=0),
        "loop_lag_p95_ms": max((s.get("loop_lag_p95_ms") or 0 for s in window), default=0),
        "loop_lag_max_ms": max((s.get("loop_lag_max_ms") or 0 for s in samples), default=0),
        "peak_active_calls": max((s.get("active_calls") or 0 for s in samples), default=0),
        "plateau_samples": len(plateau),
        "errors": sorted({r.error for r in results if r.error}),
        "samples": samples,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--seed", default="seed.json")
    parser.add_argument("--speech", default="speech.wav")
    parser.add_argument("--stages", default="1,5,10,20")
    parser.add_argument("--call-seconds", type=float, default=60)
    parser.add_argument("--turn-period", type=float, default=10, help="seconds between utterances")
    parser.add_argument("--ramp-seconds", type=float, default=10)
    parser.add_argument("--cooldown", type=float, default=15)
    parser.add_argument("--sample-every", type=float, default=2)
    parser.add_argument("--container", default="ringent-loadtest-api-1")
    parser.add_argument("--pid", type=int, help="sample this local API process instead of a Docker container")
    parser.add_argument("--devops-secret", default="loadtest-devops-secret")
    parser.add_argument("--out", default="results.json")
    args = parser.parse_args()

    with open(args.seed, encoding="utf-8") as fh:
        seed = json.load(fh)
    speech = load_speech(args.speech)

    idle: list[dict] = []
    stop = asyncio.Event()
    sampler = asyncio.create_task(sample_until(stop, args, idle))
    await asyncio.sleep(10)
    stop.set()
    await sampler
    baseline_mib = statistics.mean([s["mem_mib"] for s in idle if "mem_mib" in s] or [0])
    print(f"Idle API container memory: {baseline_mib:.0f} MiB")

    stages = []
    for n in [int(x) for x in args.stages.split(",") if x.strip()]:
        print(f"Stage: {n} concurrent calls ...", flush=True)
        stage = await run_stage(n, args, seed["embed_token"], speech)
        print(
            f"  success {stage['success_rate']:.0%}, plateau mem {stage['plateau_mem_mib']:.0f} MiB, "
            f"cpu {stage['plateau_cpu_pct']:.0f}%, loop lag p95 {stage['loop_lag_p95_ms']:.0f} ms, "
            f"first bot audio p95 {stage['first_bot_audio_p95_s']}",
            flush=True,
        )
        stages.append(stage)

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "baseline_mem_mib": baseline_mib,
                "config": vars(args),
                "stages": stages,
            },
            fh,
            indent=2,
        )
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
