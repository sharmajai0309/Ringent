"""Generate a starter voice-agent workflow from a plain-language use case.

The organization's own configured LLM fills a small JSON slot schema; the
workflow structure itself comes from ``template.build_workflow_definition``.
If no LLM is configured, or the LLM fails or returns unusable JSON, a
deterministic workflow is built straight from the user's description, so
creating an agent never depends on a model call succeeding.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from loguru import logger
from pipecat.processors.aggregators.llm_context import LLMContext

from api.services.configuration.ai_model_configuration import (
    get_effective_ai_model_configuration_for_workflow,
)
from api.services.gen_ai.json_parser import parse_llm_json
from api.services.pipecat.service_factory import create_llm_service_with_model_override
from api.services.workflow_generator.template import (
    QuestionGroup,
    WorkflowSlots,
    build_workflow_definition,
)

_LLM_TIMEOUT_SECONDS = 45
_ATTEMPTS = 2

_SYSTEM_PROMPT = """You design phone-call voice agents for businesses.
Given a call direction, a use case and a description, return ONLY a JSON object
(no markdown, no commentary) with exactly these keys:

{
  "workflow_name": "short title, max 6 words",
  "agent_name": "a friendly Indian first name for the agent",
  "company_name": "business name if the description mentions one, else empty string",
  "purpose": "one phrase: what these calls are for, e.g. handling table booking requests for the Spice Garden restaurant",
  "use_cases": ["3 to 6 short phrases of what the agent can help with"],
  "goals": ["3 to 6 bullet goals for the main part of the call"],
  "question_groups": [
    {"topic": "what is being collected", "questions": ["2 or 3 natural ways to ask it"]}
  ],
  "wrap_up": ["2 to 4 lines the agent uses to confirm details and close"],
  "language_instruction": "one sentence on which language to speak, or empty string if the description does not say"
}

Rules:
- Questions and wrap-up lines are spoken aloud: short, natural, no special characters.
- Write them in the language the description asks for. If it names no language, or mentions Hindi or Hinglish, write them in natural Roman-script Hinglish (everyday Hindi with common English words), not formal Hindi.
- Collect one detail per question group. 2 to 5 question groups.
- Never invent prices, addresses, policies or capabilities that the description does not give."""


def _clean(text: str) -> str:
    # Curly braces are template-variable syntax in node prompts; LLM-written
    # placeholders like {date} must stay literal, so use [date] instead.
    return text.strip().replace("{", "[").replace("}", "]")


def _str(value: Any, default: str = "") -> str:
    return _clean(value) if isinstance(value, str) and value.strip() else default


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_clean(item) for item in value if isinstance(item, str) and item.strip()]


def _fallback_slots(
    call_type: str, use_case: str, activity_description: str
) -> WorkflowSlots:
    return WorkflowSlots(
        call_type=call_type,
        workflow_name=use_case[:60] or "Voice Agent",
        agent_name="Priya",
        company_name="",
        purpose=use_case or "helping callers",
        use_cases=[use_case] if use_case else [],
        goals=(
            ["Understand what the caller needs and help using the business details."]
            if activity_description
            else []
        ),
        wrap_up=[
            "Repeat back the important details and confirm they are correct.",
            "Ask if there is anything else you can help with.",
        ],
        business_details=_clean(activity_description)[:2000],
    )


def slots_from_llm_json(
    data: dict, call_type: str, use_case: str, activity_description: str
) -> WorkflowSlots | None:
    """Validate the LLM's JSON into slots; None when it is not usable."""
    goals = _str_list(data.get("goals"))
    purpose = _str(data.get("purpose"))
    if not goals or not purpose:
        return None

    groups = []
    for group in data.get("question_groups") or []:
        if not isinstance(group, dict):
            continue
        topic = _str(group.get("topic"))
        questions = _str_list(group.get("questions"))[:3]
        if topic and questions:
            groups.append(QuestionGroup(topic=topic, questions=questions))

    fallback = _fallback_slots(call_type, use_case, activity_description)
    return WorkflowSlots(
        call_type=call_type,
        workflow_name=_str(data.get("workflow_name"), fallback.workflow_name)[:80],
        agent_name=_str(data.get("agent_name"), fallback.agent_name)[:40],
        company_name=_str(data.get("company_name"))[:80],
        purpose=purpose,
        use_cases=_str_list(data.get("use_cases"))[:8] or fallback.use_cases,
        goals=goals[:8],
        question_groups=groups[:6],
        wrap_up=_str_list(data.get("wrap_up"))[:6] or fallback.wrap_up,
        language_instruction=_str(data.get("language_instruction"))[:300],
        business_details=fallback.business_details,
    )


async def _llm_slots(
    organization_id: int, call_type: str, use_case: str, activity_description: str
) -> WorkflowSlots | None:
    config = await get_effective_ai_model_configuration_for_workflow(
        organization_id=organization_id, workflow_configurations={}
    )
    if config.llm is None:
        return None

    llm = create_llm_service_with_model_override(config, None)
    user_message = json.dumps(
        {
            "call_direction": call_type,
            "use_case": use_case,
            "description": activity_description,
        },
        ensure_ascii=False,
    )
    for attempt in range(1, _ATTEMPTS + 1):
        context = LLMContext()
        context.set_messages([{"role": "user", "content": user_message}])
        try:
            raw = await asyncio.wait_for(
                llm.run_inference(context, system_instruction=_SYSTEM_PROMPT),
                timeout=_LLM_TIMEOUT_SECONDS,
            )
        except Exception as e:
            logger.warning(
                f"Workflow generation LLM call failed (attempt {attempt}): {e}"
            )
            continue
        slots = slots_from_llm_json(
            parse_llm_json(raw or ""), call_type, use_case, activity_description
        )
        if slots is not None:
            return slots
        logger.warning(
            f"Workflow generation LLM returned unusable JSON (attempt {attempt})"
        )
    return None


async def generate_workflow(
    *,
    organization_id: int,
    call_type: str,
    use_case: str,
    activity_description: str,
) -> dict:
    """Return ``{"name": str, "workflow_definition": dict}``."""
    call_type = "OUTBOUND" if call_type.upper() == "OUTBOUND" else "INBOUND"
    use_case = use_case.strip()
    activity_description = activity_description.strip()

    slots = None
    try:
        slots = await _llm_slots(
            organization_id, call_type, use_case, activity_description
        )
    except Exception:
        logger.exception("Workflow generation via LLM failed; using fallback")

    if slots is None:
        slots = _fallback_slots(call_type, use_case, activity_description)

    direction = "inbound" if call_type == "INBOUND" else "outbound"
    return {
        "name": f"{slots.workflow_name} - {direction}",
        "workflow_definition": build_workflow_definition(slots),
    }
