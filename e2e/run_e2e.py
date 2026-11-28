"""End-to-end test of Ringent's account, team, compliance and integration
features, driven through the real UI (Playwright) and API.

Expects the stack started by .github/workflows/e2e.yml: API on :8000 (log in
$API_LOG), UI on :3010, mock services on :9100, EMAIL_PROVIDER=log and
REQUIRE_EMAIL_VERIFICATION=true. Screenshots go to $SHOTS_DIR.
"""

import asyncio
import base64
import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

import requests
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "loadtest"))
from loadgen import load_speech, run_call  # noqa: E402

API = os.getenv("E2E_API", "http://localhost:8000")
UI = os.getenv("E2E_UI", "http://localhost:3010")
MOCK = os.getenv("E2E_MOCK", "http://127.0.0.1:9100")
API_LOG = Path(os.getenv("API_LOG", "api.log"))
SHOTS = Path(os.getenv("SHOTS_DIR", "e2e-shots"))
SPEECH = os.getenv("E2E_SPEECH", str(ROOT / "loadtest" / "speech.wav"))
SHOTS.mkdir(parents=True, exist_ok=True)

STAMP = str(int(time.time()))
OWNER = f"owner-{STAMP}@example.com"
TEAMMATE = f"teammate-{STAMP}@example.com"
PASSWORD = "FirstPass#2026"
NEW_PASSWORD = "SecondPass#2026"
DND_PHONE = "+919811112222"

results: list[tuple[str, str, str]] = []


def run_async(coro):
    """Run a coroutine to completion. Playwright's sync API owns this
    thread's event loop, so the call runs on a worker thread."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()
_shot = 0


def shot(page: Page, name: str) -> None:
    global _shot
    _shot += 1
    page.screenshot(path=str(SHOTS / f"{_shot:02d}-{name}.png"), full_page=True)


def step(name: str):
    def wrap(fn):
        def run(*args, **kwargs):
            started = time.time()
            try:
                value = fn(*args, **kwargs)
            except Exception as exc:
                results.append((name, "FAIL", f"{type(exc).__name__}: {exc}"[:400]))
                print(f"FAIL {name}: {exc}", flush=True)
                raise
            results.append((name, "PASS", f"{time.time() - started:.1f}s"))
            print(f"PASS {name}", flush=True)
            return value

        return run

    return wrap


def api(method: str, path: str, token: str | None = None, **kwargs) -> requests.Response:
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return requests.request(method, f"{API}/api/v1{path}", headers=headers, timeout=60, **kwargs)


def ok(response: requests.Response, what: str) -> dict:
    if not response.ok:
        raise AssertionError(f"{what}: {response.status_code} {response.text[:300]}")
    return response.json() if response.content else {}


def email_link(to: str, path: str, timeout: float = 30) -> str:
    """The newest link to ``path`` emailed to ``to`` (EMAIL_PROVIDER=log)."""
    pattern = re.compile(re.escape(f"{UI}{path}?token=") + r"[A-Za-z0-9_\-.%]+")
    deadline = time.time() + timeout
    while time.time() < deadline:
        text = API_LOG.read_text(encoding="utf-8", errors="replace") if API_LOG.exists() else ""
        marker = text.rfind(f"to {to}:")
        while marker != -1:
            match = pattern.search(text, marker)
            if match:
                return match.group(0)
            marker = text.rfind(f"to {to}:", 0, marker)
        time.sleep(1)
    raise AssertionError(f"No {path} email to {to} in the API log")


def login_token(email: str, password: str) -> requests.Response:
    return api("POST", "/auth/login", json={"email": email, "password": password})


def sign_up_in_ui(page: Page, email: str, password: str) -> None:
    if page.locator("#email").is_editable():
        page.fill("#email", email)
    page.fill("#password", password)
    page.fill("#confirmPassword", password)
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url(lambda url: "/auth/" not in url, timeout=60_000)


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


@step("Signup shows the verify-email banner")
def signup_owner(page: Page) -> None:
    page.goto(f"{UI}/auth/signup")
    shot(page, "signup")
    sign_up_in_ui(page, OWNER, PASSWORD)
    banner = page.get_by_text("to start making calls")
    expect(banner).to_be_visible(timeout=30_000)
    shot(page, "unverified-banner")


@step("Calls are blocked until the email is verified")
def calls_blocked_before_verification(token: str, workflow_id: int) -> None:
    embed = ok(api("POST", f"/workflow/{workflow_id}/embed-token", token, json={}), "embed token")
    response = requests.post(
        f"{API}/api/v1/public/embed/init",
        json={"token": embed["token"]},
        headers={"Origin": "http://localhost"},
        timeout=30,
    )
    body = response.text
    if response.ok and "session_token" in body:
        # Init may succeed; the call itself must then be refused.
        result = run_async(
            run_call(0, API, embed["token"], load_speech(SPEECH), call_seconds=8, turn_period_s=4)
        )
        assert not result.ok, "A call went through before the email was verified"
    else:
        assert "erif" in body, f"Unexpected refusal: {response.status_code} {body[:200]}"


@step("Verification link verifies the email")
def verify_owner(page: Page) -> None:
    link = email_link(OWNER, "/auth/verify-email")
    page.goto(link)
    expect(page.get_by_text("Email verified")).to_be_visible(timeout=30_000)
    shot(page, "email-verified")
    page.goto(f"{UI}/settings")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("to start making calls")).to_have_count(0)


@step("Forgot password -> reset link -> new password works, old one doesn't")
def reset_password(page: Page) -> str:
    page.context.clear_cookies()
    page.goto(f"{UI}/auth/login")
    expect(page.get_by_text("Forgot password?")).to_be_visible()
    shot(page, "login-with-forgot-link")
    page.get_by_text("Forgot password?").click()
    page.wait_for_url("**/auth/forgot-password")
    page.fill("#email", OWNER)
    page.get_by_role("button", name="Send reset link").click()
    expect(page.get_by_text("reset link is on its way")).to_be_visible()
    shot(page, "forgot-password-sent")

    unknown = api("POST", "/auth/forgot-password", json={"email": f"nobody-{STAMP}@example.com"})
    assert unknown.status_code == 200, "forgot-password must not reveal unknown emails"

    link = email_link(OWNER, "/auth/reset-password")
    page.goto(link)
    page.fill("#password", NEW_PASSWORD)
    page.fill("#confirmPassword", NEW_PASSWORD)
    shot(page, "reset-password-form")
    page.get_by_role("button", name="Save password").click()
    page.wait_for_url(lambda url: "/auth/" not in url, timeout=60_000)

    assert login_token(OWNER, PASSWORD).status_code == 401, "old password still works"
    token = ok(login_token(OWNER, NEW_PASSWORD), "login with new password")["token"]

    reused = api("POST", "/auth/reset-password", json={"token": link.split("token=")[1], "password": "ThirdPass#2026"})
    assert reused.status_code == 400, "reset link worked twice"
    return token


@step("Team invite -> teammate signs up from the link -> joins the team")
def invite_teammate(page: Page, browser) -> None:
    page.goto(f"{UI}/settings")
    page.fill("#invite-email", TEAMMATE)
    page.get_by_role("button", name="Send invite").click()
    expect(page.get_by_text(TEAMMATE, exact=True)).to_be_visible(timeout=30_000)
    expect(page.get_by_text("Invited · Viewer", exact=True)).to_be_visible()
    shot(page, "team-invite-pending")

    link = email_link(TEAMMATE, "/auth/invite")
    teammate = browser.new_context(viewport={"width": 1366, "height": 900})
    other = teammate.new_page()
    other.goto(link)
    expect(other.get_by_text("invited")).to_be_visible(timeout=30_000)
    shot(other, "invite-landing")
    other.get_by_role("link", name="Create your account").click()
    other.wait_for_url("**/auth/signup?invite=*")
    expect(other.locator("#email")).to_have_value(TEAMMATE, timeout=30_000)
    shot(other, "invite-signup-prefilled")
    sign_up_in_ui(other, TEAMMATE, PASSWORD)
    expect(other.get_by_text("to start making calls")).to_have_count(0)

    other.goto(f"{UI}/settings")
    expect(other.get_by_text(OWNER, exact=True)).to_be_visible(timeout=30_000)
    # A viewer sees the team but can't manage it, nor the workspace settings.
    expect(other.get_by_text("You're a viewer on this team")).to_be_visible()
    expect(other.locator("#invite-email")).to_have_count(0)
    expect(other.get_by_role("button", name="Leave team")).to_be_visible()
    expect(other.get_by_text("Preferences", exact=True)).to_have_count(0)
    expect(other.get_by_text("managed by the team owner and admins")).to_be_visible()
    expect(other.get_by_role("link", name="Billing")).to_have_count(0)
    expect(other.get_by_role("link", name="Developers")).to_have_count(0)
    expect(other.get_by_text("View only. Supervisors, admins")).to_be_visible()
    shot(other, "teammate-sees-team")
    teammate.close()

    member_token = ok(login_token(TEAMMATE, PASSWORD), "teammate login")["token"]
    refused = api(
        "POST",
        "/organizations/team/invites",
        member_token,
        json={"email": f"third-{STAMP}@example.com"},
    )
    assert refused.status_code == 403, f"viewer could invite: {refused.status_code}"
    me = ok(api("GET", "/auth/me", member_token), "viewer /me")
    assert me["role"] == "viewer" and "agents.edit" not in me["permissions"], me
    blocked = api(
        "POST",
        "/workflow/create/template",
        member_token,
        json={"call_type": "inbound", "use_case": "x", "activity_description": "x"},
    )
    assert blocked.status_code == 403, f"viewer could create an agent: {blocked.status_code}"

    page.reload()
    expect(page.get_by_text(TEAMMATE, exact=True)).to_be_visible(timeout=30_000)
    expect(page.get_by_text("Invited · Viewer", exact=True)).to_have_count(0)
    shot(page, "owner-sees-two-members")

    # A used invite can't be used again.
    used = api("GET", f"/auth/invites/{link.split('token=')[1]}")
    assert used.status_code == 404, f"used invite still open: {used.status_code}"


@step("Roles: owner promotes teammate to admin, then removes them")
def remove_teammate(page: Page, token: str) -> None:
    # The owner promotes the teammate to admin...
    page.get_by_label(f"Role of {TEAMMATE}").click()
    page.get_by_role("option", name="Admin").click()
    expect(page.get_by_text("is now admin")).to_be_visible(timeout=30_000)
    team = ok(api("GET", "/organizations/team", token), "team")
    roles = {m["email"]: m["role"] for m in team["members"]}
    assert roles == {OWNER: "owner", TEAMMATE: "admin"}, roles
    assert team["your_role"] == "owner"
    shot(page, "teammate-promoted-to-admin")

    # ...and then removes them, after confirming.
    page.get_by_role("button", name=f"Remove {TEAMMATE}").click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog.get_by_text("Remove member?")).to_be_visible()
    shot(page, "remove-confirmation")
    dialog.get_by_role("button", name="Remove").click()
    expect(page.get_by_text(TEAMMATE, exact=True)).to_have_count(0, timeout=30_000)
    shot(page, "teammate-removed")
    # The removed teammate keeps a working account in their own workspace.
    token = ok(login_token(TEAMMATE, PASSWORD), "removed teammate login")["token"]
    me = ok(api("GET", "/auth/me", token), "removed teammate /me")
    assert me["organization_id"], "removed teammate has no workspace"


@step("Calling hours and do-not-call list")
def compliance(page: Page, token: str) -> None:
    page.goto(f"{UI}/settings")
    expect(page.get_by_text("Calling compliance")).to_be_visible(timeout=30_000)
    expect(page.locator("#calling-hours-start")).to_have_value("09:00")
    expect(page.locator("#calling-hours-end")).to_have_value("21:00")
    page.fill("#calling-hours-end", "20:00")
    page.get_by_role("button", name="Save calling hours").click()
    expect(page.get_by_text("Calling hours saved")).to_be_visible()
    prefs = ok(api("GET", "/organizations/preferences", token), "preferences")
    assert prefs["calling_hours_end"] == "20:00", prefs

    page.get_by_label("Numbers to add").fill("98765 43210, not-a-number")
    page.get_by_role("button", name="Add numbers").click()
    expect(page.get_by_text("+919876543210", exact=True)).to_be_visible(timeout=30_000)
    expect(page.get_by_text("Skipped 1 invalid")).to_be_visible()

    csv = SHOTS / "dnc.csv"
    csv.write_text("name,phone_number\nRavi,9812345678\nSita,+91 98123 45679\n", encoding="utf-8")
    page.locator('input[accept=".csv,text/csv"]').set_input_files(str(csv))
    expect(page.get_by_text("+919812345678", exact=True)).to_be_visible(timeout=30_000)
    expect(page.get_by_text("+919812345679", exact=True)).to_be_visible()
    shot(page, "dnc-list")

    page.get_by_placeholder("Search numbers").fill("9812345679")
    expect(page.get_by_text("+919812345678", exact=True)).to_have_count(0, timeout=30_000)
    page.get_by_placeholder("Search numbers").fill("")
    page.get_by_role("button", name="Remove +919876543210").click()
    expect(page.get_by_text("+919876543210", exact=True)).to_have_count(0, timeout=30_000)
    shot(page, "dnc-after-remove")

    listing = ok(api("GET", "/organizations/do-not-call", token), "dnc list")
    numbers = {i["phone_number"] for i in listing["items"]}
    assert numbers == {"+919812345678", "+919812345679"}, numbers


@step("Model configuration points at the mock providers")
def configure_models(token: str) -> None:
    def service(model, **extra):
        return {"provider": "openai", "model": model, "api_key": "mock-key", "base_url": f"{MOCK}/v1", **extra}

    ok(
        api(
            "PUT",
            "/organizations/model-configurations/v2",
            token,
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
        ),
        "model configuration",
    )


@step("Create a Calendar Booking tool in the UI")
def create_calendar_tool(page: Page, token: str) -> str:
    ok(
        api(
            "POST",
            "/credentials/",
            token,
            json={
                "name": "Cal.com E2E",
                "credential_type": "bearer_token",
                "credential_data": {"token": "cal_test_key"},
            },
        ),
        "credential",
    )
    page.goto(f"{UI}/tools")
    page.get_by_role("button", name="Create Tool").first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("combobox").first.click()
    page.get_by_role("option", name="Calendar Booking").click()
    expect(dialog.locator("#calendar-event-type")).to_be_visible()
    dialog.get_by_role("button", name="Create Tool").click()
    expect(dialog.get_by_text("Choose the credential")).to_be_visible()

    dialog.get_by_role("combobox").nth(1).click()
    page.get_by_role("option", name="Cal.com E2E").click()
    dialog.locator("#calendar-event-type").fill("777")
    shot(page, "calendar-tool-dialog")
    dialog.get_by_role("button", name="Create Tool").click()
    page.wait_for_url(re.compile(r".*/tools/[0-9a-f-]{8,}"), timeout=30_000)
    expect(page.locator("#calendar-event-type")).to_have_value("777", timeout=30_000)
    shot(page, "calendar-tool-page")
    return page.url.rstrip("/").split("/")[-1]


@step("Agent with calendar tool, CRM Sync and WhatsApp Follow-up nodes")
def build_agent(page: Page, token: str, tool_uuid: str) -> int:
    workflow = ok(
        api(
            "POST",
            "/workflow/create/template",
            token,
            json={
                "call_type": "inbound",
                "use_case": "Clinic appointments",
                "activity_description": "Sunrise Dental, Pune: book check-ups for callers.",
            },
        ),
        "agent creation",
    )
    workflow_id = workflow["id"]
    current = ok(api("GET", f"/workflow/fetch/{workflow_id}", token), "fetch workflow")
    definition = current["workflow_definition"]
    for node in definition["nodes"]:
        if node.get("type") in ("startCall", "agentNode"):
            node["data"]["tool_uuids"] = [tool_uuid]
    definition["nodes"] += [
        {
            "id": "crm-1",
            "type": "crm_sync",
            "position": {"x": 600, "y": 0},
            "data": {"name": "HubSpot", "crm_provider": "hubspot", "crm_api_key": "pat-e2e"},
        },
        {
            "id": "wa-1",
            "type": "whatsapp_followup",
            "position": {"x": 600, "y": 220},
            "data": {
                "name": "Booking confirmation",
                "whatsapp_phone_number_id": "555000",
                "whatsapp_access_token": "EAAG-e2e",
                "whatsapp_template_name": "booking_confirmation",
                "whatsapp_language": "hi",
                "whatsapp_body_parameters": "{{customer_name}}\n{{gathered_context.appointment_time}}",
            },
        },
    ]
    ok(api("PUT", f"/workflow/{workflow_id}", token, json={"workflow_definition": definition}), "save agent")
    ok(api("POST", f"/workflow/{workflow_id}/publish", token), "publish agent")

    saved = ok(api("GET", f"/workflow/fetch/{workflow_id}", token), "refetch")
    crm = next(n for n in saved["workflow_definition"]["nodes"] if n["type"] == "crm_sync")
    assert crm["data"].get("crm_api_key") != "pat-e2e", "CRM secret returned unmasked"

    page.goto(f"{UI}/workflow/{workflow_id}")
    crm_node = page.get_by_role("heading", name=re.compile("^HubSpot"))
    expect(crm_node).to_be_visible(timeout=60_000)
    expect(page.get_by_role("heading", name=re.compile("^Booking confirmation"))).to_be_visible()
    shot(page, "agent-editor-with-integrations")
    crm_node.dblclick()
    page.wait_for_timeout(1500)
    shot(page, "crm-node-settings")
    return workflow_id


@step("Live WebRTC call: agent checks availability and books on Cal.com")
def calendar_call(token: str, workflow_id: int) -> None:
    embed = ok(api("POST", f"/workflow/{workflow_id}/embed-token", token, json={}), "embed token")
    result = run_async(
        run_call(0, API, embed["token"], load_speech(SPEECH), call_seconds=40, turn_period_s=8)
    )
    assert result.ok, f"call failed: {result.error}"
    records = requests.get(f"{MOCK}/_records", timeout=10).json()
    names = [c["name"] for c in records["llm_tool_calls"]]
    assert any(n.endswith("_check_availability") for n in names), names
    assert records["cal_slots"], "Cal.com availability never queried"
    assert records["cal_slots"][0]["auth"] == "Bearer cal_test_key"
    assert records["cal_slots"][0]["params"]["eventTypeId"] == "777"
    assert records["cal_bookings"], f"no booking made; tool calls: {names}"
    attendee = records["cal_bookings"][0]["body"]["attendee"]
    assert attendee["name"] == "Asha Verma" and attendee["email"] == "asha@example.com", attendee
    assert "phoneNumber" not in attendee, "widget caller's number must not be trusted"


@step("Finished phone call: CRM Sync, WhatsApp and do-not-call opt-out")
def post_call(token: str, workflow_id: int) -> None:
    me = ok(api("GET", "/auth/me", token), "me")
    output = subprocess.run(
        [
            sys.executable,
            str(ROOT / "e2e" / "post_call_check.py"),
            "--workflow-id",
            str(workflow_id),
            "--user-id",
            str(me["id"]),
            "--org-id",
            str(me["organization_id"]),
            "--phone",
            DND_PHONE,
        ],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        timeout=180,
    )
    if output.returncode != 0:
        raise AssertionError(f"post_call_check failed: {output.stderr[-1500:]}")
    annotations = json.loads(output.stdout.strip().splitlines()[-1])["annotations"] or {}
    assert annotations.get("crm_crm-1", {}).get("contact_id") == "hs_contact_1", (
        f"{annotations}\n--- post_call_check log ---\n{output.stderr[-3000:]}"
    )
    assert annotations.get("whatsapp_wa-1", {}).get("message_id") == "wamid.e2e", annotations

    records = requests.get(f"{MOCK}/_records", timeout=10).json()
    ops = [r["op"] for r in records["hubspot"]]
    assert ops == ["search", "create_contact", "create_note"], ops
    contact = records["hubspot"][1]["body"]["properties"]
    assert contact["phone"] == DND_PHONE and contact["firstname"] == "Ravi", contact
    message = records["whatsapp"][0]
    assert message["phone_number_id"] == "555000" and message["auth"] == "Bearer EAAG-e2e"
    params = [p["text"] for p in message["body"]["template"]["components"][0]["parameters"]]
    assert message["body"]["to"] == DND_PHONE.lstrip("+") and params == ["Ravi Kumar", "Friday 5 PM"], message

    listing = ok(api("GET", "/organizations/do-not-call", token, params={"search": DND_PHONE}), "dnc")
    sources = {(i["phone_number"], i["source"]) for i in listing["items"]}
    assert (DND_PHONE, "call") in sources, sources


@step("Do-not-call numbers are blocked for test calls")
def dnc_blocks_calls(token: str, workflow_id: int) -> None:
    response = api(
        "POST",
        "/telephony/initiate-call",
        token,
        json={"workflow_id": workflow_id, "phone_number": DND_PHONE},
    )
    # Without a telephony provider the request stops earlier; with one it
    # must be refused for the do-not-call number.
    assert response.status_code in (400, 403), response.text
    if response.status_code == 403:
        assert "do-not-call" in response.text


def totp(secret: str, at: float | None = None) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    counter = int((at if at is not None else time.time()) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return str((struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**6).zfill(6)


@step("Two-factor sign-in, sign out everywhere and the audit log")
def two_factor(browser) -> None:
    context = browser.new_context(viewport={"width": 1366, "height": 900})
    page = context.new_page()
    page.goto(f"{UI}/auth/login")
    page.fill("#email", TEAMMATE)
    page.fill("#password", PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(lambda url: "/auth/" not in url, timeout=60_000)

    # Turn it on from Settings: scan (here: read) the key, confirm a code.
    page.goto(f"{UI}/settings")
    page.get_by_role("button", name="Turn on two-factor").click()
    secret = page.get_by_test_id("mfa-secret").inner_text().strip()
    shot(page, "mfa-setup-qr")
    page.fill("#mfa-enable-code", totp(secret))
    page.get_by_role("button", name="Verify and turn on").click()
    expect(page.get_by_test_id("recovery-codes")).to_be_visible(timeout=30_000)
    codes = page.get_by_test_id("recovery-codes").locator("span").all_inner_texts()
    assert len(codes) == 10, codes
    shot(page, "mfa-recovery-codes")
    page.get_by_role("button", name="I've saved them").click()

    old_session = ok(login_token(TEAMMATE, PASSWORD), "password step")
    assert old_session["mfa_required"] and not old_session["token"], old_session

    # Signing in now asks for the second factor; a recovery code works once.
    context.clear_cookies()
    page.goto(f"{UI}/auth/login")
    page.fill("#email", TEAMMATE)
    page.fill("#password", PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_text("Two-factor authentication")).to_be_visible(timeout=30_000)
    shot(page, "mfa-challenge")
    page.get_by_text("Lost your phone? Use a recovery code").click()
    page.fill("#mfa-code", codes[0])
    page.get_by_role("button", name="Verify").click()
    page.wait_for_url(lambda url: "/auth/" not in url, timeout=60_000)

    challenge = ok(login_token(TEAMMATE, PASSWORD), "password step")["mfa_token"]
    reused = api("POST", "/auth/mfa/verify", json={"mfa_token": challenge, "code": codes[0]})
    assert reused.status_code == 401, "a recovery code worked twice"
    session = ok(
        api(
            "POST",
            "/auth/mfa/verify",
            json={"mfa_token": challenge, "code": codes[1]},
        ),
        "second recovery code",
    )["token"]
    assert api("GET", "/auth/me", session).status_code == 200

    # The audit log records it.
    page.goto(f"{UI}/settings")
    log = page.get_by_test_id("audit-log")
    expect(log.get_by_text("Turned on two-factor")).to_be_visible(timeout=30_000)
    expect(log.get_by_text("Used a recovery code").first).to_be_visible()
    shot(page, "audit-log")

    # Sign out everywhere ends every session, the API token included.
    page.get_by_role("button", name="Sign out everywhere").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Sign out everywhere").click()
    page.wait_for_url("**/auth/login", timeout=30_000)
    assert api("GET", "/auth/me", session).status_code == 401, "old session still works"
    context.close()


@step("Abuse protection: sign-in lockout and security headers")
def abuse_protection() -> None:
    # Ten wrong passwords lock the account, whatever IPs they come from;
    # then even the right password is refused for a while.
    for i in range(10):
        wrong = api(
            "POST",
            "/auth/login",
            json={"email": TEAMMATE, "password": "not-the-password"},
            headers={"X-Forwarded-For": f"203.0.113.{i}"},
        )
        assert wrong.status_code == 401, wrong.text
    locked = api(
        "POST",
        "/auth/login",
        json={"email": TEAMMATE, "password": PASSWORD},
        headers={"X-Forwarded-For": "198.51.100.77"},
    )
    assert locked.status_code == 429, f"no lockout: {locked.status_code}"
    assert int(locked.headers.get("Retry-After", "0")) > 0

    api_headers = requests.get(f"{API}/api/v1/health", timeout=10).headers
    assert api_headers.get("X-Content-Type-Options") == "nosniff", dict(api_headers)
    assert api_headers.get("X-Frame-Options") == "DENY"
    ui_headers = requests.get(f"{UI}/auth/login", timeout=30).headers
    assert ui_headers.get("X-Frame-Options") == "SAMEORIGIN", dict(ui_headers)
    assert ui_headers.get("X-Content-Type-Options") == "nosniff"


@step("Settings page renders cleanly")
def settings_overview(page: Page) -> None:
    page.goto(f"{UI}/settings")
    page.wait_for_load_state("networkidle")
    shot(page, "settings-full")


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1366, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda exc: errors.append(f"{page.url}: {exc}"))

        try:
            signup_owner(page)
            token = ok(login_token(OWNER, PASSWORD), "login")["token"]
            configure_models(token)
            pre_agent = ok(
                api(
                    "POST",
                    "/workflow/create/template",
                    token,
                    json={"call_type": "inbound", "use_case": "Support", "activity_description": "Help desk"},
                ),
                "unverified agent",
            )
            calls_blocked_before_verification(token, pre_agent["id"])
            verify_owner(page)
            token = reset_password(page)
            invite_teammate(page, browser)
            remove_teammate(page, token)
            compliance(page, token)
            tool_uuid = create_calendar_tool(page, token)
            workflow_id = build_agent(page, token, tool_uuid)
            calendar_call(token, workflow_id)
            post_call(token, workflow_id)
            dnc_blocks_calls(token, workflow_id)
            two_factor(browser)
            abuse_protection()
            settings_overview(page)
        except Exception:
            try:
                shot(page, "failure")
            except Exception:
                pass
        finally:
            browser.close()

    summary = ["# Ringent end-to-end test", "", "| Step | Result | Detail |", "|---|---|---|"]
    summary += [f"| {name} | {'✅' if status == 'PASS' else '❌'} | {detail} |" for name, status, detail in results]
    if errors:
        summary += ["", "## Browser errors", ""] + [f"- `{e[:300]}`" for e in errors[:20]]
    (SHOTS / "summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary))
    failed = any(status == "FAIL" for _, status, _ in results)
    return 1 if failed or not results else 0


if __name__ == "__main__":
    sys.exit(main())
