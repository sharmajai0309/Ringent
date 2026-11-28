"""Plan a call from a business description: an AI groups the sections, code checks it.

The description is first cut into sections by ``description_parser``. The AI is
shown the section titles and openings and answers with a small JSON plan: which
topics to offer, which sections belong to each, the owner's cautions and what to
capture from calls. It never writes the facts: the code copies the owner's own
section text into each topic word for word, so nothing is invented or lost.

If no model is available, the model fails, or its plan is unusable even after one
repair attempt, the deterministic plan from the headings is returned instead.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from loguru import logger
from pipecat.processors.aggregators.llm_context import LLMContext

from api.services.configuration.managed_llms import MANAGED_LLMS
from api.services.gen_ai.json_parser import parse_llm_json
from api.services.workflow_generator.blueprint import (
    MAX_TOPICS,
    Blueprint,
    CaptureField,
    Topic,
    normalize,
    validate,
)
from api.services.workflow_generator.description_parser import (
    Section,
    blueprint_from_sections,
    split_sections,
)
from api.services.workflow_generator.playbooks import (
    PLAYBOOKS,
    is_general_heading,
    playbook_for_heading,
)

_TIMEOUT_SECONDS = 90
_LANGUAGE_NAMES = {
    "hi": "Hindi/Hinglish in Roman script",
    "hinglish": "Hindi/Hinglish in Roman script",
    "en": "English",
    "mr": "Marathi",
    "ta": "Tamil",
    "te": "Telugu",
    "bn": "Bengali",
    "kn": "Kannada",
}
# A managed model id from MANAGED_LLMS; switchable without a deploy when a provider is down or out of credit.
_BUILDER_MODEL = os.getenv("BUILDER_LLM_MODEL", "deepseek-chat")


def _system_prompt(language: str) -> str:
    playbooks = "\n".join(
        f'- "{p.id}": {p.title}. Use when: {p.entry}'
        for p in PLAYBOOKS.values()
        if p.id != "custom"
    )
    return f"""You plan phone-call voice agents for businesses. You are given a business description already cut into numbered sections (id, title, opening). Decide how the agent's call should be organised. Return ONLY a JSON object (no markdown, no commentary):

{{
  "role": "what the agent is, e.g. sales assistant of a mobile phone store",
  "topics": [
    {{
      "playbook": "one id from the list below, or custom",
      "title": "2 to 5 words in English",
      "section_ids": [numbers of the sections whose text answers this topic],
      "purpose": "ONLY for custom: one sentence on what the agent does",
      "sample_questions": ["1 or 2 natural questions the agent may ask here, in the call language ({language}); no facts, prices or numbers"]
    }}
  ],
  "general_section_ids": [sections that hold the owner's rules (tone, language, privacy, closing, handling unknown information) and not a topic],
  "cautions": ["up to 6 short 'Never ...' lines taken from the description"],
  "capture": [{{"name": "snake_case", "hint": "what to pull from the finished call, e.g. budget, preferred brand"}}]
}}

Playbooks:
{playbooks}
- "custom": anything else the callers ask about.

Rules:
- At most {MAX_TOPICS - 2} topics. Merge related sections into one topic (for example product knowledge for two brands is one topic); keep price, offers, payment/EMI, exchange and warranty as separate topics when the description has them.
- Every section must be in exactly one topic or in general_section_ids. Never leave a section out.
- Do not copy or summarise section text; give section ids only.
- The first topic should be the one callers need most often.
- capture: at most 5 fields, useful for a salesperson who reads the call later (customer_name, budget and so on)."""


async def _builder_llm(organization_id: int):
    """The model that plans calls: the platform's builder model if its key is set, else the org's own."""
    from api.services.pipecat.service_factory import (
        create_llm_service_from_provider,
        create_llm_service_with_model_override,
    )

    builder = MANAGED_LLMS.get(_BUILDER_MODEL)
    key = builder.api_key() if builder else ""
    if builder and key:
        return create_llm_service_from_provider(
            builder.provider, builder.model, key, base_url=builder.base_url or None
        )

    from api.services.configuration.ai_model_configuration import (
        get_effective_ai_model_configuration_for_workflow,
    )

    config = await get_effective_ai_model_configuration_for_workflow(
        organization_id=organization_id, workflow_configurations={}
    )
    if config.llm is None:
        return None
    return create_llm_service_with_model_override(config, None)


def _outline(sections: list[Section]) -> str:
    return json.dumps(
        [
            {
                "id": s.id,
                "title": s.title,
                "chars": len(s.text),
                "opening": " ".join(s.text.split())[:200],
            }
            for s in sections
        ],
        ensure_ascii=False,
    )


def blueprint_from_ai_json(
    data: dict[str, Any],
    sections: list[Section],
    fallback: Blueprint,
) -> Blueprint | None:
    """Build a blueprint from the AI's plan; facts are copied from the sections."""
    if not isinstance(data, dict) or not isinstance(data.get("topics"), list):
        return None
    by_id = {s.id: s for s in sections}
    used: set[int] = set()

    def text_of(ids: Any) -> tuple[str, list[int]]:
        parts: list[str] = []
        taken: list[int] = []
        for raw in ids if isinstance(ids, list) else []:
            try:
                sid = int(raw)
            except (TypeError, ValueError):
                continue
            if sid in by_id and sid not in used:
                used.add(sid)
                taken.append(sid)
                s = by_id[sid]
                parts.append(f"### {s.title}\n{s.text}".strip())
        return "\n\n".join(parts), taken

    topics: list[Topic] = []
    for item in data["topics"]:
        if not isinstance(item, dict):
            continue
        facts, taken = text_of(item.get("section_ids"))
        playbook = str(item.get("playbook") or "custom")
        if playbook not in PLAYBOOKS:
            playbook = "custom"
        title = str(item.get("title") or "").strip()
        purpose = str(item.get("purpose") or "").strip()
        if not taken and playbook == "custom":
            continue
        if playbook == "custom" and not purpose:
            purpose = f"Answer questions about {title or 'this topic'}."
        topics.append(
            Topic(
                playbook=playbook,
                title=title,
                facts=facts,
                purpose=purpose,
                sample_questions=[
                    str(q)
                    for q in item.get("sample_questions") or []
                    if isinstance(q, str)
                ],
            )
        )

    # Sections the model called "rules" but whose heading is plainly a topic callers ask
    # about (warranty, recommendations, ...) are topics: a caller can only be sent to a topic.
    general_ids: list[int] = []
    for raw in data.get("general_section_ids") or []:
        try:
            sid = int(raw)
        except (TypeError, ValueError):
            continue
        if sid in by_id and sid not in used and sid not in general_ids:
            general_ids.append(sid)
    general_blocks: list[str] = []
    for sid in general_ids:
        sec = by_id[sid]
        pb = playbook_for_heading(sec.title)
        if pb and not is_general_heading(sec.title):
            used.add(sid)
            block = f"### {sec.title}\n{sec.text}".strip()
            home = next((t for t in topics if t.playbook == pb), None)
            if home is not None:
                home.facts = f"{home.facts}\n\n{block}".strip()
            elif len(topics) < MAX_TOPICS - 1:
                topics.append(
                    Topic(playbook=pb, title=PLAYBOOKS[pb].title, facts=block)
                )
            else:
                general_blocks.append(f"## {sec.title}\n{sec.text}".strip())
        else:
            used.add(sid)
            general_blocks.append(f"## {sec.title}\n{sec.text}".strip())
    general_parts = "\n\n".join(general_blocks)
    # Nothing the owner wrote may be lost: leftovers join the rules or an "Other help" topic.
    leftovers = [s for s in sections if s.id not in used]
    other: list[str] = []
    for s in leftovers:
        block = f"## {s.title}\n{s.text}".strip()
        if is_general_heading(s.title):
            general_parts = f"{general_parts}\n\n{block}".strip()
        else:
            other.append(f"### {s.title}\n{s.text}".strip())
    if other:
        topics.append(
            Topic(
                playbook="custom",
                title="Other help",
                purpose="Answer other questions about the business.",
                facts="\n\n".join(other),
            )
        )

    capture = [
        CaptureField(str(c.get("name") or ""), str(c.get("hint") or ""))
        for c in data.get("capture") or []
        if isinstance(c, dict)
    ]
    bp = Blueprint(
        business_name=fallback.business_name,
        role=str(data.get("role") or fallback.role),
        call_type=fallback.call_type,
        language=fallback.language,
        agent_gender=fallback.agent_gender,
        agent_name=fallback.agent_name,
        topics=topics,
        general_rules=general_parts,
        cautions=[str(c) for c in data.get("cautions") or [] if isinstance(c, str)],
        capture=capture,
    )
    bp = normalize(bp)
    return None if validate(bp) else bp


async def _ask(llm, system: str, user: str) -> dict[str, Any]:
    context = LLMContext()
    context.set_messages([{"role": "user", "content": user}])
    raw = await asyncio.wait_for(
        llm.run_inference(context, system_instruction=system), timeout=_TIMEOUT_SECONDS
    )
    return parse_llm_json(raw or "")


async def plan_blueprint(
    *,
    organization_id: int,
    business_name: str,
    use_case: str,
    description: str,
    language: str = "hi",
    agent_gender: str = "female",
    use_ai: bool = True,
) -> tuple[Blueprint, str]:
    """Return ``(blueprint, source)`` where source is "ai" or "headings"."""
    sections = split_sections(description)
    fallback = blueprint_from_sections(
        sections,
        business_name=business_name,
        use_case=use_case,
        language=language,
        agent_gender=agent_gender,
    )
    if not use_ai or not sections:
        return fallback, "headings"

    try:
        llm = await _builder_llm(organization_id)
    except Exception:
        logger.exception("Could not set up the call-planning model")
        llm = None
    if llm is None:
        return fallback, "headings"

    system = _system_prompt(_LANGUAGE_NAMES.get(language, "English"))
    user = json.dumps(
        {
            "business": business_name,
            "use_case": use_case,
            "sections": json.loads(_outline(sections)),
        },
        ensure_ascii=False,
    )
    problem = ""
    for attempt in (1, 2):
        message = (
            user
            if not problem
            else f"{user}\n\nYour last plan was rejected: {problem} Return a corrected JSON plan."
        )
        try:
            data = await _ask(llm, system, message)
        except Exception as exc:
            logger.warning(f"Call planning failed (attempt {attempt}): {exc}")
            problem = "It was not valid JSON."
            continue
        bp = blueprint_from_ai_json(data, sections, fallback)
        if bp is not None:
            bp.warnings = list(fallback.warnings) + bp.warnings
            return bp, "ai"
        problem = (
            "It had no usable topics, or too many, or two topics with the same name."
        )
        logger.warning(f"Call planning returned an unusable plan (attempt {attempt})")
    return fallback, "headings"
