"""The call plan ("blueprint") the dynamic agent builder works from.

A blueprint says what kinds of things the caller may want help with (topics),
what the business knows about each (facts), and a few rules. It is produced
from a business description by an AI (``blueprint_ai``) or by a deterministic
parser (``description_parser``), can be edited by the user, and is turned into
a workflow by ``hub.build_hub_workflow``. The facts always come from the user's
own text, never from the AI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

LANGUAGES = ("hi", "hinglish", "en", "mr", "ta", "te", "bn", "kn")
GENDERS = ("female", "male")

MAX_TOPICS = 10
MAX_FACTS_PER_TOPIC = 6000
MAX_GENERAL_RULES = 3000
MAX_CAPTURE = 6
MAX_TITLE = 60


@dataclass
class Topic:
    playbook: str  # a key of playbooks.PLAYBOOKS
    title: str  # shown to the user and used as the step name
    facts: str = ""  # the business's own words for this topic
    purpose: str = ""  # only for the "custom" playbook: what the agent does here
    enabled: bool = True
    # Optional example questions in the call language; the builder never invents
    # facts in them, they only show how to ask.
    sample_questions: list[str] = field(default_factory=list)


@dataclass
class CaptureField:
    """A value to pull out of the finished call (name, budget, ...)."""

    name: str  # snake_case variable name
    hint: str


@dataclass
class Blueprint:
    business_name: str
    role: str  # "sales assistant of a mobile phone store"
    call_type: str = "INBOUND"  # INBOUND | OUTBOUND
    language: str = "hi"
    agent_gender: str = "female"
    agent_name: str = ""
    collect_name: bool = True
    topics: list[Topic] = field(default_factory=list)
    general_rules: str = ""  # tone, privacy and other rules from the owner
    cautions: list[str] = field(default_factory=list)  # short "never ..." lines
    capture: list[CaptureField] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # shown in the review step

    def enabled_topics(self) -> list[Topic]:
        return [t for t in self.topics if t.enabled]


DEFAULT_CAPTURE = (
    CaptureField("customer_name", "The caller's name, if they gave it."),
    CaptureField(
        "interested_in", "What the caller asked about or wants, in a few words."
    ),
    CaptureField("contact_number", "The phone number the caller gave, if any."),
    CaptureField(
        "requests_noted",
        "Every request the agent said it noted for the team (a visit day and time, a "
        "manager approval, a call back), in a few words. Empty if none.",
    ),
    CaptureField("next_step", "What was agreed as the next step, if anything."),
)

_SNAKE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


def _clip(text: str, limit: int, label: str, warnings: list[str]) -> str:
    text = (text or "").strip()
    if len(text) > limit:
        warnings.append(
            f"{label} was longer than {limit} characters and was shortened."
        )
        return text[:limit].rstrip()
    return text


def normalize(bp: Blueprint) -> Blueprint:
    """Clean a blueprint in place: trim, cap sizes, fix defaults. Returns it."""
    from api.services.workflow_generator.playbooks import PLAYBOOKS

    bp.business_name = (bp.business_name or "").strip()[:80]
    bp.role = (bp.role or "").strip()[:120] or "phone assistant of a business"
    bp.call_type = "OUTBOUND" if str(bp.call_type).upper() == "OUTBOUND" else "INBOUND"
    if bp.language not in LANGUAGES:
        bp.language = "hi"
    if bp.agent_gender not in GENDERS:
        bp.agent_gender = "female"
    bp.agent_name = (bp.agent_name or "").strip()[:40] or (
        "Priya" if bp.agent_gender == "female" else "Amit"
    )
    bp.general_rules = _clip(
        bp.general_rules, MAX_GENERAL_RULES, "The general rules", bp.warnings
    )
    bp.cautions = [c.strip()[:240] for c in bp.cautions if c and c.strip()][:8]
    for topic in bp.topics:
        topic.title = (topic.title or "").strip()[:MAX_TITLE]
        if topic.playbook not in PLAYBOOKS:
            topic.playbook = "custom"
        topic.facts = _clip(
            topic.facts,
            MAX_FACTS_PER_TOPIC,
            f"The facts for '{topic.title}'",
            bp.warnings,
        )
        topic.purpose = (topic.purpose or "").strip()[:300]
        topic.sample_questions = [
            q.strip()[:160] for q in topic.sample_questions if q and q.strip()
        ][:3]
        if not topic.title:
            topic.title = PLAYBOOKS[topic.playbook].title
    capture: list[CaptureField] = []
    seen: set[str] = set()
    for item in bp.capture or list(DEFAULT_CAPTURE):
        name = (item.name or "").strip().lower()
        if _SNAKE.match(name) and name not in seen:
            seen.add(name)
            capture.append(CaptureField(name, (item.hint or "").strip()[:200]))
    bp.capture = capture[:MAX_CAPTURE]
    return bp


def validate(bp: Blueprint) -> list[str]:
    """Problems that make the blueprint unusable (empty list = fine)."""
    problems: list[str] = []
    if not bp.business_name:
        problems.append("The business name is required.")
    topics = bp.enabled_topics()
    if not topics:
        problems.append("Choose at least one topic the agent can help with.")
    if len(topics) > MAX_TOPICS:
        problems.append(f"Use at most {MAX_TOPICS} topics; merge related ones.")
    titles = [t.title.casefold() for t in topics]
    if len(titles) != len(set(titles)):
        problems.append("Two topics have the same name.")
    for t in topics:
        if t.playbook == "custom" and not t.purpose:
            problems.append(f"The topic '{t.title}' needs a one-line purpose.")
    return problems


# --- (de)serialisation, shared by the API and the AI step --------------------------


def blueprint_to_dict(bp: Blueprint) -> dict[str, Any]:
    return {
        "business_name": bp.business_name,
        "role": bp.role,
        "call_type": bp.call_type,
        "language": bp.language,
        "agent_gender": bp.agent_gender,
        "agent_name": bp.agent_name,
        "collect_name": bp.collect_name,
        "general_rules": bp.general_rules,
        "cautions": list(bp.cautions),
        "capture": [{"name": c.name, "hint": c.hint} for c in bp.capture],
        "warnings": list(bp.warnings),
        "topics": [
            {
                "playbook": t.playbook,
                "title": t.title,
                "facts": t.facts,
                "purpose": t.purpose,
                "enabled": t.enabled,
                "sample_questions": list(t.sample_questions),
            }
            for t in bp.topics
        ],
    }


def blueprint_from_dict(data: dict[str, Any]) -> Blueprint:
    topics = [
        Topic(
            playbook=str(t.get("playbook") or "custom"),
            title=str(t.get("title") or ""),
            facts=str(t.get("facts") or ""),
            purpose=str(t.get("purpose") or ""),
            enabled=bool(t.get("enabled", True)),
            sample_questions=[str(q) for q in (t.get("sample_questions") or [])],
        )
        for t in (data.get("topics") or [])
        if isinstance(t, dict)
    ]
    capture = [
        CaptureField(str(c.get("name") or ""), str(c.get("hint") or ""))
        for c in (data.get("capture") or [])
        if isinstance(c, dict)
    ]
    return normalize(
        Blueprint(
            business_name=str(data.get("business_name") or ""),
            role=str(data.get("role") or ""),
            call_type=str(data.get("call_type") or "INBOUND"),
            language=str(data.get("language") or "hi"),
            agent_gender=str(data.get("agent_gender") or "female"),
            agent_name=str(data.get("agent_name") or ""),
            collect_name=bool(data.get("collect_name", True)),
            topics=topics,
            general_rules=str(data.get("general_rules") or ""),
            cautions=[str(c) for c in (data.get("cautions") or [])],
            capture=capture,
            warnings=[str(w) for w in (data.get("warnings") or [])],
        )
    )
