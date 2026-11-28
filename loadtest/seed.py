"""Prepare a fresh Ringent install for the load test.

Signs up a user, points the organization's models at the mock AI server,
creates an agent and an embed (website widget) token, and writes what the
callers need to a JSON file.

Usage: python seed.py --api http://localhost:8000 --mock http://127.0.0.1:9100/v1 --out seed.json
"""

import argparse
import json
import time

import requests


def _check(resp: requests.Response, what: str) -> dict:
    if not resp.ok:
        raise SystemExit(f"{what} failed: {resp.status_code} {resp.text[:500]}")
    return resp.json()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--mock", default="http://127.0.0.1:9100/v1")
    parser.add_argument("--out", default="seed.json")
    args = parser.parse_args()
    api = args.api.rstrip("/") + "/api/v1"

    email = f"loadtest-{int(time.time())}@ringent.in"
    auth = _check(
        requests.post(
            f"{api}/auth/signup",
            json={"email": email, "password": "LoadTest#2026", "name": "Load Test"},
            timeout=30,
        ),
        "signup",
    )
    headers = {"Authorization": f"Bearer {auth['token']}"}

    def service(model: str, **extra) -> dict:
        return {
            "provider": "openai",
            "model": model,
            "api_key": "mock-key",
            "base_url": args.mock,
            **extra,
        }

    _check(
        requests.put(
            f"{api}/organizations/model-configurations/v2",
            headers=headers,
            json={
                "version": 2,
                "mode": "byok",
                "byok": {
                    "mode": "pipeline",
                    "pipeline": {
                        "llm": service("mock-llm"),
                        "stt": service("mock-stt"),
                        "tts": service("mock-tts", voice="alloy"),
                    },
                },
            },
            timeout=60,
        ),
        "model configuration",
    )

    workflow = _check(
        requests.post(
            f"{api}/workflow/create/template",
            headers=headers,
            json={
                "call_type": "inbound",
                "use_case": "Table Booking",
                "activity_description": (
                    "Spice Garden restaurant, Pune: table bookings. Ask the number "
                    "of guests, date and time, and confirm the phone number."
                ),
            },
            timeout=120,
        ),
        "agent creation",
    )

    embed = _check(
        requests.post(
            f"{api}/workflow/{workflow['id']}/embed-token",
            headers=headers,
            json={},
            timeout=30,
        ),
        "embed token",
    )

    seed = {
        "email": email,
        "workflow_id": workflow["id"],
        "embed_token": embed["token"],
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(seed, fh, indent=2)
    print(f"Seeded workflow {workflow['id']} for {email}; wrote {args.out}")


if __name__ == "__main__":
    main()
