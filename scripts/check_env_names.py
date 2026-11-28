"""Check environment-variable naming and that example files hold no real secrets.

    python scripts/check_env_names.py            # committed example files + names the backend reads
    python scripts/check_env_names.py --local    # also the git-ignored api/.env and ui/.env (names only)

Rules (see DEVELOPER_GUIDE.md, "Configuration and environments"): UPPER_SNAKE_CASE names, no
spaces around "=", no "export", no duplicate names, and no secret-looking value in any
file that is committed. Values are never printed.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_FILES = [
    "api/.env.example",
    "api/.env.test.example",
    "ui/.env.example",
    "deploy/hostinger/.env.example",
]
LOCAL_FILES = ["api/.env", "ui/.env"]
NAME = re.compile(r"[A-Z][A-Z0-9_]*")
LINE = re.compile(
    r"^\s*(?P<comment>#\s*)?(?P<export>export\s+)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?P<sp1>\s*)=(?P<sp2>\s*)(?P<value>.*)$"
)
SECRET_VALUE = [
    re.compile(r"rzp_(?:test|live)_[A-Za-z0-9]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\b[0-9a-f]{40,}\b"),
]
CODE_READ = re.compile(
    r"os\.(?:getenv|environ\.get|environ)\s*[\(\[]\s*[\"']([A-Za-z][A-Za-z0-9_]+)[\"']"
)


def check_file(path: Path, *, example: bool) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    for number, raw in enumerate(path.read_text(errors="ignore").splitlines(), 1):
        m = LINE.match(raw)
        if not m:
            continue
        name, value = m["name"], m["value"].strip()
        commented = bool(m["comment"])
        # Prose comments such as "# Provider REST pool: A=1" are not variables.
        if (
            commented
            and (m["sp1"] or not NAME.fullmatch(name))
            and not NAME.fullmatch(name.upper())
        ):
            continue
        where = f"{path.relative_to(ROOT)}:{number}"
        if not NAME.fullmatch(name):
            if commented and m["comment"] and m["sp1"]:
                continue
            problems.append(f"{where}: {name} is not UPPER_SNAKE_CASE")
        if not commented:
            if m["sp1"] or m["sp2"]:
                problems.append(f"{where}: {name} has spaces around '='")
            if m["export"]:
                problems.append(f"{where}: {name} uses 'export'")
            if name in seen:
                problems.append(f"{where}: {name} is defined twice")
            seen.add(name)
        if (
            example
            and not re.search(r"x{6,}", value, re.IGNORECASE)
            and any(p.search(value) for p in SECRET_VALUE)
        ):
            problems.append(
                f"{where}: {name} holds a secret-looking value; examples must stay empty or a placeholder"
            )
    return problems


def code_names() -> list[str]:
    bad: set[str] = set()
    for d, dirs, files in os.walk(ROOT / "api"):
        dirs[:] = [
            x for x in dirs if x not in {"__pycache__", "tests", ".pytest_cache"}
        ]
        for f in files:
            if f.endswith(".py"):
                for n in CODE_READ.findall((Path(d) / f).read_text(errors="ignore")):
                    if not NAME.fullmatch(n):
                        bad.add(
                            f"api code reads {n}, which is not UPPER_SNAKE_CASE ({Path(d, f).relative_to(ROOT)})"
                        )
    return sorted(bad)


def run(local: bool = False) -> list[str]:
    problems: list[str] = []
    for rel in EXAMPLE_FILES:
        if (ROOT / rel).exists():
            problems += check_file(ROOT / rel, example=True)
    if local:
        for rel in LOCAL_FILES:
            if (ROOT / rel).exists():
                problems += check_file(ROOT / rel, example=False)
    return problems + code_names()


if __name__ == "__main__":
    found = run(local="--local" in sys.argv)
    print("\n".join(found) if found else "env naming OK")
    sys.exit(1 if found else 0)
