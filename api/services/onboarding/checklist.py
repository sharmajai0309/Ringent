"""What a new business still has to do before its phone agent takes real calls.

The list is worked out from what exists (an agent, a connected number, a test,
a funded wallet, a first call), never stored, so it cannot drift from reality.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from api.db import db_client
from api.enums import WorkflowRunChannel
from api.services.billing.service import authorize_call
from api.services.onboarding.smb_agent import read_settings


@dataclass
class Facts:
    agent_exists: bool = False
    # The saved settings of the Quick-setup agent; None for a hand-built agent.
    settings: dict[str, Any] | None = None
    number_routed: bool = False
    wallet_ok: bool = False
    tested: bool = False
    real_call: bool = False
    # profile / template / team / knowledge, when the caller looked them up; None leaves them out.
    business_steps: dict[str, bool] | None = None


def build_checklist(facts: Facts) -> dict[str, Any]:
    """The checklist for the Overview: required steps first, then nice-to-haves."""

    def item(key, title, hint, href, done, required):
        return {
            "key": key,
            "title": title,
            "hint": hint,
            "href": href,
            "done": bool(done),
            "required": required,
        }

    s = facts.settings
    items = [
        item(
            "agent",
            "Set up your phone agent",
            "Tell us about your business and we build the agent.",
            "/setup",
            facts.agent_exists,
            True,
        ),
        item(
            "number",
            "Connect your phone number",
            "Add your Plivo number so it answers with your agent.",
            "/setup",
            facts.number_routed,
            True,
        ),
        item(
            "wallet",
            "Keep money in your wallet",
            "Calls are paid from your wallet. Add some before you share your number.",
            "/billing",
            facts.wallet_ok,
            True,
        ),
        item(
            "test",
            "Try your agent in the browser",
            "Press Test my agent and talk to it once. Nobody is charged for a test call.",
            "/overview",
            facts.tested,
            True,
        ),
        item(
            "first_call",
            "Take your first real call",
            "Call your number from another phone and book something.",
            "/usage",
            facts.real_call,
            True,
        ),
    ]
    if facts.business_steps is not None:
        b = facts.business_steps
        items += [
            item(
                "profile",
                "Tell us about your business",
                "Name, city and what you do, so the setup fits you.",
                "/settings",
                b.get("profile"),
                False,
            ),
            item(
                "template",
                "Pick your business type",
                "Gym or real estate: it sets up your pipeline and fields in the CRM.",
                "/crm",
                b.get("template"),
                False,
            ),
            item(
                "team",
                "Invite your team",
                "Add the people who will see calls and follow up.",
                "/workspace",
                b.get("team"),
                False,
            ),
            item(
                "knowledge",
                "Add what callers ask",
                "Upload your price list or FAQs so the agent can answer.",
                "/files",
                b.get("knowledge"),
                False,
            ),
        ]
    if s is not None:  # the extras live on the Quick-setup agent's settings
        items += [
            item(
                "hours",
                "Tell callers when you are open",
                "The agent will never book a time when you are closed.",
                "/agent-settings",
                s.get("hours"),
                False,
            ),
            item(
                "email",
                "Get an email for every booking and message",
                "So you never have to check the calls page.",
                "/agent-settings",
                s.get("owner_email"),
                False,
            ),
            item(
                "owner_phone",
                "Let callers reach you",
                "When a caller asks for the owner, the agent puts them through.",
                "/agent-settings",
                s.get("owner_phone"),
                False,
            ),
            item(
                "faq",
                "Add the questions callers ask",
                "Prices, parking, payment: the agent answers them.",
                "/agent-settings",
                s.get("faqs"),
                False,
            ),
        ]
    required = [i for i in items if i["required"]]
    return {
        "items": items,
        "done": sum(i["done"] for i in items),
        "total": len(items),
        "required_done": sum(i["done"] for i in required),
        "required_total": len(required),
        "ready": all(i["done"] for i in required),
        "percent": round(100 * sum(i["done"] for i in items) / len(items)),
        "complete": all(i["done"] for i in items),
    }


async def gather_facts(organization_id: int) -> Facts:
    rows = await db_client.get_all_workflows_for_listing(
        organization_id=organization_id, status="active"
    )
    settings = None
    for row in sorted(rows, key=lambda r: r.id, reverse=True)[:50]:
        workflow = await db_client.get_workflow(row.id, organization_id=organization_id)
        settings = read_settings(workflow.workflow_configurations) if workflow else None
        if settings:
            break
    return Facts(
        agent_exists=bool(rows),
        settings=settings,
        number_routed=await db_client.has_routed_phone_number(organization_id),
        wallet_ok=(await authorize_call(organization_id)).allowed,
        tested=(
            await db_client.has_run_in_channel(
                organization_id, WorkflowRunChannel.WEB.value
            )
            or await db_client.has_run_in_channel(
                organization_id, WorkflowRunChannel.CHAT.value
            )
        ),
        real_call=await db_client.has_run_in_channel(
            organization_id, WorkflowRunChannel.TELEPHONY.value
        ),
        business_steps=await _business_steps(organization_id),
    )


async def _business_steps(organization_id: int) -> dict[str, bool]:
    org = await db_client.get_organization_by_id(organization_id)
    return {
        "profile": bool(org and org.profile_completed_at),
        "template": bool(await db_client.org_template_installations(organization_id)),
        "team": await db_client.count_team_members(organization_id) > 1,
        "knowledge": (await db_client.org_knowledge_stats(organization_id))["documents"]
        > 0,
    }
