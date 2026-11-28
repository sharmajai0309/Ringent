"""A FitZone organization with one user per role, for checking screens in a browser. LOCAL ONLY.

    set -a; . api/.env; set +a
    PYTHONPATH=. python scripts/seed_browser_roles.py --out /path/outside/the/repo/browser-users.json

Users are created in the local database with random passwords written to --out (never printed, never in the repo).
Business data (template, plans, members, a payment, a lead) is created through the running backend's real API
(BACKEND, default http://localhost:8000), signed in as the seeded owner. Provider ids carry ``gymsim-browser-`` so
scripts/gym_sim_cleanup.py can remove the run. Running it twice reuses the same users and organization."""

import argparse
import asyncio
import json
import os
import secrets
import sys
import urllib.request

RUN = "gymsim-browser"
ROLES = ("owner", "admin", "manager", "front_desk", "sales", "viewer")


def _guard():
    url = os.getenv("DATABASE_URL", "")
    if os.getenv("ENVIRONMENT") not in ("local", "test") or not any(
        h in url for h in ("localhost", "127.0.0.1")
    ):
        sys.exit("Refusing: local or test environment with a local database only.")


def _call(base, method, path, token=None, body=None, business=None):
    req = urllib.request.Request(
        f"{base}/api/v1{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
    )
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if business:
        req.add_header("X-Business-Id", str(business))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    _guard()
    from sqlalchemy import text

    from api.db import db_client
    from api.services import organization_status
    from api.utils.auth import hash_password

    base = os.getenv("BACKEND", "http://localhost:8000")
    try:
        creds = json.load(open(args.out))
    except (OSError, ValueError):
        creds = {}
    users = {}
    for role in ROLES:
        email = f"{role.replace('_', '-')}.{RUN}@example.com"
        password = creds.get(role, {}).get("password") or secrets.token_urlsafe(14)
        async with (
            db_client.async_session() as s
        ):  # an earlier run of this script made this user
            await s.execute(
                text("UPDATE users SET email=:e WHERE provider_id=:p"),
                {"e": email, "p": f"{RUN}-u-{role}"},
            )
            await s.commit()
        user = await db_client.get_user_by_email(email)
        if user is None:
            user = await db_client.create_user_with_email(
                email,
                hash_password(password),
                name=f"QA {role.replace('_', ' ').title()}",
                email_verified=True,
            )
            async with (
                db_client.async_session() as s
            ):  # mark the user as part of this run for the cleanup script
                await s.execute(
                    text("UPDATE users SET provider_id=:p WHERE id=:i"),
                    {"p": f"{RUN}-u-{role}", "i": user.id},
                )
                await s.commit()
        else:
            await db_client.update_user_password(user.id, hash_password(password))
        users[role] = (user.id, email, password)
    owner_id = users["owner"][0]
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        f"{RUN}-org", owner_id
    )
    current = (
        await db_client.get_organization_by_id(org.id)
        if hasattr(db_client, "get_organization_by_id")
        else org
    )
    if getattr(current, "status", "approved") != organization_status.APPROVED:
        await db_client.set_organization_status(
            org.id,
            status=organization_status.APPROVED,
            expected_status=current.status,
            reason="browser QA seed",
            changed_by=None,
        )
    for role, (uid, *_rest) in users.items():
        await db_client.add_user_to_organization(uid, org.id, role=role)
        await db_client.set_organization_member_role(uid, org.id, role)
        await db_client.update_user_selected_organization(uid, org.id)
    json.dump(
        {r: {"email": e, "password": p} for r, (_, e, p) in users.items()}
        | {"organization_id": org.id},
        open(args.out, "w"),
        indent=1,
    )
    os.chmod(args.out, 0o600)

    status, auth = _call(
        base,
        "POST",
        "/auth/login",
        body={"email": users["owner"][1], "password": users["owner"][2]},
    )
    if status != 200 or not auth.get("token"):
        sys.exit(f"Owner sign-in failed ({status}); is the backend at {base} running?")
    tok = auth["token"]
    _, businesses = _call(base, "GET", "/businesses", tok)
    gym = next((b for b in businesses if b["name"] == "FitZone Fitness Club"), None)
    if gym is None:
        status, gym = _call(
            base,
            "POST",
            "/businesses",
            tok,
            {"name": "FitZone Fitness Club", "template_key": "gym"},
        )
        assert status in (200, 201), gym
    gid = gym["id"]
    _call(base, "POST", f"/businesses/{gid}/template", tok, {"template_key": "gym"})
    status, saved = _call(
        base,
        "PUT",
        f"/businesses/{gid}/members",
        tok,
        {
            "user_ids": [
                uid for r, (uid, *_x) in users.items() if r not in ("owner", "admin")
            ]
        },
    )
    assert status == 200, saved
    _, plans = _call(base, "GET", "/crm/gym/plans", tok, business=gid)
    monthly = next((p for p in plans or [] if p["name"] == "Monthly"), None)
    if monthly is None:
        _, monthly = _call(
            base,
            "POST",
            "/crm/gym/plans",
            tok,
            {
                "name": "Monthly",
                "duration_days": 30,
                "price": "2000.00",
                "plan_type": "monthly",
                "freeze_days_allowed": 10,
            },
            gid,
        )
        _call(
            base,
            "POST",
            "/crm/gym/plans",
            tok,
            {
                "name": "Annual",
                "duration_days": 365,
                "price": "18000.00",
                "plan_type": "annual",
            },
            gid,
        )
    _, members = _call(base, "GET", "/crm/gym/members", tok, business=gid)
    if not (members or {}).get("items"):
        for name, phone in (
            ("Priya Sharma", "9876511001"),
            ("Rohan Mehta", "9876511002"),
        ):
            s, m = _call(
                base,
                "POST",
                "/crm/gym/members",
                tok,
                {"name": name, "phone": phone, "plan_id": monthly["id"]},
                gid,
            )
            assert s == 201, m
            _call(
                base,
                "POST",
                "/crm/gym/payments",
                tok,
                {
                    "contact_id": m["contact_id"],
                    "membership_id": m["membership_id"],
                    "amount": "1500.00",
                    "method": "upi",
                },
                gid,
            )
        _call(
            base,
            "POST",
            "/crm/contacts",
            tok,
            {
                "name": "Anita Lead",
                "phone": "9876511003",
                "lifecycle": "lead",
                "assigned_user_id": users["sales"][0],
            },
            gid,
        )
    _call(
        base,
        "PUT",
        f"/businesses/{gid}/hours",
        tok,
        {
            "hours": {"mon": "05:00-11:00,16:00-23:00", "sun": "06:00-12:00"},
            "holidays": [],
        },
    )
    print(f"Seeded organization {org.id}, business {gid}; credentials in {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
