#!/usr/bin/env python3
"""Scripted text-chat runs against the ready-made agent: how often it behaves, how fast.

    set -a; . api/.env; set +a
    # an agent that already exists (its organization's user id is needed):
    PYTHONPATH=. python scripts/chat_bench.py --workflow 28 --user 1 --suite gym --runs 10
    # or build a throwaway agent from a suite's sample business, run, then delete it:
    PYTHONPATH=. python scripts/chat_bench.py --create-for-user 3 --suite salon --runs 10 --out salon.json

Each scenario (scripts/bench_suites.py) is a fixed list of caller messages, played
through the same text-chat engine the editor uses (the draft, no TTS or STT). Every
run is checked with plain text rules and timed per turn. The numbers it prints are
pass rates out of ``--runs``, which is what OPTIMIZATION_NOTES.md quotes.

It calls the agent's real language model, so it costs tokens (about 2 to 3k prompt
tokens per model request, mostly from the provider's prompt cache). An agent built
with ``--create-for-user`` runs on ``--model`` (DeepSeek by default) and is moved to
Deleted agents afterwards unless ``--keep`` is given. The checks are simple text
rules; read the saved transcripts before trusting a surprising number.
"""

import argparse
import asyncio
import copy
import json
import statistics
import sys
import time
from datetime import datetime

from api.db import db_client
from api.routes import workflow as workflow_routes
from api.routes import workflow_text_chat as chat
from api.routes.onboarding import WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY, _actions, _calculator_tool_uuid
from api.schemas.ai_model_configuration import OrganizationAIModelConfigurationV2
from api.services.configuration.ai_model_configuration import get_resolved_ai_model_configuration
from api.services.configuration.managed import default_managed_configuration
from api.services.onboarding.smb_agent import settings_dict
from api.services.workflow_generator.smb_template import SmbBusiness, build_smb_workflow
from api.services.workflow_generator.description_parser import blueprint_from_sections, split_sections
from api.services.workflow_generator.hub import build_hub_workflow
from scripts.bench_suites import SUITES, Scenario, Suite, Turn


def _turns_from(session: chat.WorkflowRunTextSessionResponse) -> list[Turn]:
    out = []
    for raw in session.session_data.get("turns") or []:
        user = (raw.get("user_message") or {}).get("text")
        if user is None:
            continue  # the greeting
        reply = (raw.get("assistant_message") or {}).get("text") or ""
        start = datetime.fromisoformat(raw["user_message"]["created_at"])
        end_at = (raw.get("assistant_message") or {}).get("created_at")
        seconds = (datetime.fromisoformat(end_at) - start).total_seconds() if end_at else float("nan")
        nodes = [
            e["payload"].get("node_name", "")
            for e in raw.get("events") or []
            if e.get("type") == "node_transition"
        ]
        out.append(Turn(user, reply, seconds, nodes))
    return out


async def _run_once(workflow_id: int, user, scenario: Scenario, pause: float = 0) -> tuple[list[Turn], int]:
    session = await chat.create_text_chat_session(workflow_id, chat.CreateTextChatSessionRequest(), user)
    run_id = session.workflow_run_id
    for message in scenario.messages:
        if session.is_completed:
            break
        session = await chat.append_text_chat_message(
            workflow_id, run_id, chat.AppendTextChatMessageRequest(text=message), user
        )
        await asyncio.sleep(pause)
    if not session.is_completed:
        try:
            await chat.end_text_chat_session(workflow_id, run_id, chat.EndTextChatSessionRequest(), user)
        except Exception:
            pass  # ending a finished session is not a benchmark failure
    return _turns_from(session), run_id


async def _outcome(run_id: int) -> tuple[bool, bool]:
    """Did the call reach End Call, and was anything said by the caller saved?"""
    run = await db_client.get_workflow_run_by_id(run_id)
    gathered = run.gathered_context or {}
    return "End Call" in (gathered.get("nodes_visited") or []), any(
        (gathered.get("extracted_variables") or {}).values()
    )


def _hub_definition(suite: Suite, calculator_uuid: str) -> dict:
    """The same business through the plan builder (Voice Agents) instead of Quick setup."""
    blueprint = blueprint_from_sections(
        split_sections(suite.details), business_name=suite.business_name, language="hinglish"
    )
    definition = build_hub_workflow(blueprint)["workflow_definition"]
    for node in definition["nodes"]:
        if node["type"] in ("startCall", "agentNode"):
            node["data"]["tool_uuids"] = [calculator_uuid]
    return definition


async def _create_agent(user, suite: Suite, model: str, flow: str = "quick") -> int:
    business = SmbBusiness(
        business_name=suite.business_name,
        business_type=suite.business_type,
        language="hinglish",
        details=suite.details,
    )
    business.calculator_tool_uuid = await _calculator_tool_uuid(user)
    definition = (
        _hub_definition(suite, business.calculator_tool_uuid)
        if flow == "hub"
        else build_smb_workflow(business)["workflow_definition"]
    )
    wid = await _actions(user).create_workflow(
        f"bench - {suite.business_type}", definition, settings_dict(business)
    )
    workflow = await db_client.get_workflow(wid, organization_id=user.selected_organization_id)
    configurations = copy.deepcopy(workflow.workflow_configurations)
    override = configurations.get(WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY)
    if not override:
        # The organization's own setting already fits the agent, so none was written.
        resolved = await get_resolved_ai_model_configuration(organization_id=user.selected_organization_id)
        current = resolved.organization_configuration
        if current is not None and current.mode != "managed":
            raise SystemExit("the organization uses its own keys; use --workflow instead")
        managed = current.managed if current is not None and current.managed else default_managed_configuration()
        override = OrganizationAIModelConfigurationV2(mode="managed", managed=managed).model_dump(mode="json", exclude_none=True)
        configurations[WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY] = override
    override["managed"]["llm_model"] = model
    await workflow_routes.update_workflow(
        wid, workflow_routes.UpdateWorkflowRequest(workflow_configurations=configurations), user
    )
    await workflow_routes.publish_workflow(wid, user)
    return wid


def _pct(values: list[float], q: float) -> float:
    values = sorted(v for v in values if v == v)
    return values[min(len(values) - 1, int(q * len(values)))] if values else float("nan")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--workflow", type=int, help="an existing agent")
    target.add_argument("--create-for-user", type=int, help="build a throwaway agent in this user's organization")
    parser.add_argument("--user", type=int, help="with --workflow: a user of the agent's organization")
    parser.add_argument("--suite", default="gym", choices=sorted(SUITES))
    parser.add_argument("--model", default="deepseek-chat", help="with --create-for-user: the managed LLM")
    parser.add_argument("--flow", default="quick", choices=("quick", "hub"), help="with --create-for-user: Quick setup or the plan builder")
    parser.add_argument("--keep", action="store_true", help="with --create-for-user: keep the agent")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--only", nargs="*", help="scenario names to run")
    parser.add_argument("--out", help="write results and transcripts as JSON")
    parser.add_argument("--pause", type=float, default=0, help="seconds after each message, to stay under a provider's rate limit")
    args = parser.parse_args()

    user = await db_client.get_user_by_id(args.user or args.create_for_user)
    if user is None:
        print("no such user", file=sys.stderr)
        return 2
    suite = SUITES[args.suite]
    workflow_id = args.workflow or await _create_agent(user, suite, args.model, args.flow)
    scenarios = [s for s in suite.scenarios if not args.only or s.name in args.only]
    results, all_seconds = {}, []
    started = time.time()
    try:
        for scenario in scenarios:
            passes = {label: 0 for label, _ in scenario.checks}
            transcripts, seconds, errors, ended, saved = [], [], 0, 0, 0
            for _ in range(args.runs):
                try:
                    turns, run_id = await _run_once(workflow_id, user, scenario, args.pause)
                    reached_end, has_details = await _outcome(run_id)
                    ended += reached_end
                    saved += has_details
                except Exception as e:  # one broken run must not hide the rest
                    errors += 1
                    transcripts.append({"error": repr(e)})
                    continue
                for label, check in scenario.checks:
                    passes[label] += bool(turns) and check(turns)
                seconds += [t.seconds for t in turns]
                transcripts.append([vars(t) for t in turns])
            all_seconds += seconds
            results[scenario.name] = {
                "runs": args.runs,
                "errors": errors,
                "ended": ended,
                "saved": saved,
                "pass": passes,
                "turn_seconds": {
                    "median": statistics.median(seconds) if seconds else None,
                    "p90": _pct(seconds, 0.9),
                    "max": max(seconds) if seconds else None,
                },
                "transcripts": transcripts,
            }
    finally:
        if args.create_for_user and not args.keep:
            await db_client.update_workflow_status(workflow_id, "archived", user.selected_organization_id)

    print(f"suite {args.suite}, agent {workflow_id}")
    for name, r in results.items():
        print(f"\n{name}  ({r['runs']} runs, {r['errors']} errors)")
        for label, n in r["pass"].items():
            print(f"  {n:>2}/{r['runs']}  {label}")
        print(f"  reached End Call {r['ended']}/{r['runs']}, details saved {r['saved']}/{r['runs']}")
        t = r["turn_seconds"]
        if t["median"] is not None:
            print(f"  turn time: median {t['median']:.2f}s, p90 {t['p90']:.2f}s, max {t['max']:.2f}s")
    if all_seconds:
        print(
            f"\nall turns: n={len(all_seconds)}, median {statistics.median(all_seconds):.2f}s, "
            f"p90 {_pct(all_seconds, 0.9):.2f}s, max {max(all_seconds):.2f}s, wall {time.time() - started:.0f}s"
        )
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"suite": args.suite, "workflow_id": workflow_id, "results": results}, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
