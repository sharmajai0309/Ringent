"""Turn results.json into a Markdown summary.

Usage: python report.py results.json [--out report.md]
"""

import argparse
import json

# A stage passes when calls work and the worker isn't saturated.
MIN_SUCCESS = 0.99
MAX_LOOP_LAG_P95_MS = 100
MAX_FIRST_AUDIO_P95_S = 3.0


def _fmt(value, spec: str, suffix: str = "") -> str:
    return "–" if value is None else f"{value:{spec}}{suffix}"


def _passes(stage: dict) -> bool:
    return (
        stage["success_rate"] >= MIN_SUCCESS
        and stage["loop_lag_p95_ms"] < MAX_LOOP_LAG_P95_MS
        and stage["first_bot_audio_p95_s"] is not None
        and stage["first_bot_audio_p95_s"] < MAX_FIRST_AUDIO_P95_S
    )


def _slope(points: list[tuple[float, float]]) -> float | None:
    """Least-squares slope of memory over concurrency."""
    if len(points) < 2:
        return None
    n = len(points)
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    den = sum((x - mx) ** 2 for x, _ in points)
    return None if den == 0 else sum((x - mx) * (y - my) for x, y in points) / den


def render(results: dict) -> str:
    stages = results["stages"]
    baseline = results["baseline_mem_mib"]
    cfg = results["config"]
    lines = [
        "# Ringent load test",
        "",
        f"Calls of {cfg['call_seconds']:.0f}s through the website-widget WebRTC path, one "
        f"utterance every {cfg['turn_period']:.0f}s, against one API worker. AI providers are "
        "mocked, so the numbers are Ringent's own cost per call.",
        "",
        f"Idle API container memory: **{baseline:.0f} MiB**",
        "",
        "| Concurrent calls | Success | Connect p95 | First bot audio p50 / p95 | "
        "RAM (plateau) | RAM per call | CPU (plateau) | Loop lag p95 | Pass |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|:---:|",
    ]
    for s in stages:
        n = s["concurrency"]
        per_call = (s["plateau_mem_mib"] - baseline) / n if n else None
        lines.append(
            f"| {n} | {s['success_rate']:.0%} | {_fmt(s['connect_p95_s'], '.2f', ' s')} | "
            f"{_fmt(s['first_bot_audio_p50_s'], '.2f')} / {_fmt(s['first_bot_audio_p95_s'], '.2f', ' s')} | "
            f"{s['plateau_mem_mib']:.0f} MiB | {_fmt(per_call, '.0f', ' MiB')} | "
            f"{s['plateau_cpu_pct']:.0f}% | {s['loop_lag_p95_ms']:.0f} ms | "
            f"{'✅' if _passes(s) else '❌'} |"
        )

    passing = [s["concurrency"] for s in stages if _passes(s)]
    slope = _slope(
        [(s["concurrency"], s["plateau_mem_mib"]) for s in stages if s["success_rate"] > 0]
    )
    lines += ["", "## Summary", ""]
    if slope is not None:
        lines.append(
            f"- **RAM per concurrent call:** about **{slope:.0f} MiB** (slope across stages)."
        )
    if passing:
        lines.append(
            f"- **Calls one API worker handled cleanly:** **{max(passing)}** "
            f"(highest stage with ≥{MIN_SUCCESS:.0%} success, loop lag p95 < "
            f"{MAX_LOOP_LAG_P95_MS} ms, first bot audio p95 < {MAX_FIRST_AUDIO_P95_S:.0f} s)."
        )
    else:
        lines.append("- **No stage passed.** See the errors below.")
    if passing and max(passing) == stages[-1]["concurrency"]:
        lines.append("- The last stage still passed: run higher stages to find the limit.")

    errors = [(s["concurrency"], e) for s in stages for e in s["errors"]]
    if errors:
        lines += ["", "## Errors", ""]
        lines += [f"- {n} calls: `{e}`" for n, e in errors]

    lines += [
        "",
        "## Reading this",
        "",
        "- **RAM per call** sizes servers: workers × calls per worker × RAM per call, "
        "plus the idle footprint.",
        "- **Loop lag** is the saturation signal: once a worker's event loop lags, audio "
        "stutters and turns slow down. Set the Helm `K` (calls per pod) below the limit.",
        "- The load generator shares the machine with the server, so CPU numbers are an "
        "upper bound for the server's share.",
        "- Real providers add their own network and buffering cost; repeat a small stage "
        "with real keys before going live.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results")
    parser.add_argument("--out")
    args = parser.parse_args()
    with open(args.results, encoding="utf-8") as fh:
        markdown = render(json.load(fh))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(markdown)
    print(markdown)


if __name__ == "__main__":
    main()
