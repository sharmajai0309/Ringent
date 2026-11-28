"""Shared pieces of the FitZone 30-day simulation (local test database only).

Each worker file builds its OWN organization through the real helpers here, so parallel runs never touch
the same rows. Every provider id carries RUN_ID; ``cleanup(run_id)`` deletes only organizations whose
provider id carries it."""

import os
import random
import uuid

RUN_ID = os.getenv("GYM_SIM_RUN_ID") or f"gymsim-{uuid.uuid4().hex[:8]}"
SEED = int(os.getenv("GYM_SIM_SEED", "20261105"))
START = "2026-11-02"  # virtual day 1 (a Monday); the sim never touches the host clock


def rng(label: str) -> random.Random:
    return random.Random(f"{SEED}:{label}")


def guard() -> None:
    """Refuse to run anywhere but the local test environment."""
    assert os.getenv("ENVIRONMENT") == "test", (
        "gym simulation runs only with ENVIRONMENT=test"
    )
    url = os.getenv("DATABASE_URL", "")
    assert "localhost" in url or "127.0.0.1" in url, "database is not local"
    assert "test_db" in url, "database is not the test database"


# Cleanup lives in scripts/gym_sim_cleanup.py (dry run by default, needs --confirm <run id> to delete):
#   ENVIRONMENT=test PYTHONPATH=. python scripts/gym_sim_cleanup.py <run id>
