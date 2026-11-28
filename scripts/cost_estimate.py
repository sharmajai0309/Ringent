#!/usr/bin/env python3
"""Estimate the variable cost of calls from numbers YOU supply. It ships no prices.

Provider prices change and differ by plan, region and volume, so none are built in; every
price is a required argument, and the output repeats them so the result can be checked.
The result is an estimate from stated assumptions, not a measurement or a quote.

    python scripts/cost_estimate.py --calls-per-day 500 --minutes-per-call 3 \\
        --carrier-per-minute 0.01 --stt-per-minute 0.006 \\
        --tts-per-1k-chars 0.016 --chars-per-minute 700 \\
        --llm-input-per-1m-tokens 0.15 --llm-output-per-1m-tokens 0.60 \\
        --llm-input-tokens-per-minute 1500 --llm-output-tokens-per-minute 250

Currency is whatever you use for the prices. Fixed infrastructure cost is out of scope.
"""

import argparse
import json
import sys

REQUIRED = [
    "calls_per_day",
    "minutes_per_call",
    "carrier_per_minute",
    "stt_per_minute",
    "tts_per_1k_chars",
    "chars_per_minute",
    "llm_input_per_1m_tokens",
    "llm_output_per_1m_tokens",
    "llm_input_tokens_per_minute",
    "llm_output_tokens_per_minute",
]


def estimate(values: dict) -> dict:
    missing = [name for name in REQUIRED if values.get(name) is None]
    if missing:
        raise ValueError("missing: " + ", ".join(missing))
    negative = [name for name in REQUIRED if float(values[name]) < 0]
    if negative:
        raise ValueError("must not be negative: " + ", ".join(negative))
    v = {name: float(values[name]) for name in REQUIRED}
    minutes = v["calls_per_day"] * v["minutes_per_call"]
    per_minute = {
        "carrier": v["carrier_per_minute"],
        "stt": v["stt_per_minute"],
        "tts": v["chars_per_minute"] / 1000 * v["tts_per_1k_chars"],
        "llm": (
            v["llm_input_tokens_per_minute"] * v["llm_input_per_1m_tokens"]
            + v["llm_output_tokens_per_minute"] * v["llm_output_per_1m_tokens"]
        )
        / 1_000_000,
    }
    total_per_minute = sum(per_minute.values())
    return {
        "kind": "ESTIMATE from the inputs below; not measured, not a quote",
        "inputs": v,
        "billable_minutes_per_day": minutes,
        "per_minute": {k: round(x, 6) for k, x in per_minute.items()},
        "total_per_minute": round(total_per_minute, 6),
        "per_call": round(total_per_minute * v["minutes_per_call"], 6),
        "per_day": round(total_per_minute * minutes, 4),
        "per_30_days": round(total_per_minute * minutes * 30, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in REQUIRED:
        parser.add_argument("--" + name.replace("_", "-"), type=float)
    args = parser.parse_args()
    try:
        result = estimate(vars(args))
    except ValueError as error:
        print(f"cannot estimate, {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
