"""Turn a business's own description into sections and, without any AI, a blueprint.

The text is split at its headings (markdown ``##``, bold numbered lines, or plain
numbered lines); a description with no headings is cut into paragraph chunks.
Each section is matched to a playbook by the words in its heading, and its text
becomes that topic's facts word for word. Nothing is summarised or rewritten, so
nothing the owner wrote is lost or invented. The AI step (``blueprint_ai``) uses
the same sections and only decides how to group them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from api.services.workflow_generator.blueprint import (
    MAX_FACTS_PER_TOPIC,
    MAX_TOPICS,
    Blueprint,
    Topic,
    normalize,
)
from api.services.workflow_generator.playbooks import (
    PLAYBOOKS,
    is_general_heading,
    playbook_for_heading,
)

MAX_DESCRIPTION = 30_000
_CHUNK = 1200

_MD = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
_BOLD_NUM = re.compile(r"^\*\*\s*(\d{1,2}[.)]\s*.+?)\s*\*\*\s*$")
_PLAIN_NUM = re.compile(r"^\d{1,2}[.)]\s+[^\"'“”]{3,70}$")
_NUMBER_PREFIX = re.compile(r"^\s*\d{1,2}[.)]\s*")


@dataclass
class Section:
    id: int
    title: str
    text: str


def _clean_title(title: str) -> str:
    title = _NUMBER_PREFIX.sub("", title).strip().strip("*_ ").rstrip(":")
    return title[:80]


def _heading(line: str, markdown_only: bool) -> tuple[int, str] | None:
    m = _MD.match(line)
    if m:
        return len(m.group(1)), m.group(2)
    if markdown_only:
        return None
    m = _BOLD_NUM.match(line)
    if m:
        return 2, m.group(1)
    if _PLAIN_NUM.match(line) and not line.rstrip().endswith((".", "?", "!", ";", ",")):
        return 2, line
    return None


def split_sections(description: str) -> list[Section]:
    text = (description or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    lines = text.split("\n")
    markdown = any(_MD.match(line) for line in lines)
    heads: list[tuple[int, int, str]] = []  # (line index, level, title)
    for i, line in enumerate(lines):
        h = _heading(line, markdown)
        if h:
            heads.append((i, h[0], h[1]))

    if not heads:
        return _paragraph_sections(text)

    # Main level = the deepest level that is used at least twice (else the shallowest).
    levels = [h[1] for h in heads]
    counts = {lv: levels.count(lv) for lv in set(levels)}
    repeated = sorted(lv for lv, n in counts.items() if n >= 2)
    main = repeated[0] if repeated else min(levels)
    boundaries = [h for h in heads if h[1] <= main]

    sections: list[Section] = []
    first = boundaries[0][0]
    preamble = "\n".join(lines[:first]).strip()
    if preamble:
        sections.append(Section(0, "Overview", preamble))
    for n, (start, _level, title) in enumerate(boundaries):
        end = boundaries[n + 1][0] if n + 1 < len(boundaries) else len(lines)
        body = "\n".join(lines[start + 1 : end]).strip()
        sections.append(Section(len(sections), _clean_title(title) or "Section", body))
    # A level-1 title that only introduces the document has no body: keep its words
    # as the role line and drop the empty section.
    return [s for s in sections if s.text or s.title.lower().startswith("role")]


def _paragraph_sections(text: str) -> list[Section]:
    chunks: list[str] = []
    current = ""
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if current and len(current) + len(para) > _CHUNK:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        chunks.append(current)
    return [
        Section(i, re.sub(r"\s+", " ", c)[:50].strip(" #*-") or f"Part {i + 1}", c)
        for i, c in enumerate(chunks)
    ]


def _role_from(sections: list[Section], use_case: str) -> str:
    for s in sections:
        if s.title.lower().startswith("role"):
            after = re.split(r"[:\-]", s.title, maxsplit=1)
            if len(after) == 2 and after[1].strip():
                return after[1].strip()[:120]
    return use_case.strip()[:120] or "phone assistant of a business"


def blueprint_from_sections(
    sections: list[Section],
    *,
    business_name: str,
    use_case: str = "",
    call_type: str = "INBOUND",
    language: str = "hi",
    agent_gender: str = "female",
) -> Blueprint:
    """A usable blueprint from headings alone (no AI)."""
    general: list[str] = []
    groups: dict[str, list[Section]] = {}
    order: list[str] = []
    custom: list[Section] = []
    for s in sections:
        pb = playbook_for_heading(s.title)
        if pb is None and is_general_heading(s.title):
            general.append(f"## {s.title}\n{s.text}".strip())
            continue
        if pb is None:
            custom.append(s)
            continue
        if pb not in groups:
            order.append(pb)
        groups.setdefault(pb, []).append(s)

    topics: list[Topic] = []
    for pb in order:
        secs = groups[pb]
        facts = "\n\n".join(f"### {s.title}\n{s.text}".strip() for s in secs)
        # Short headings are the owner's own words; long ones become the playbook's name
        # (the title also names a pathway the model must call).
        own = secs[0].title
        title = own if len(secs) == 1 and 0 < len(own) <= 28 else PLAYBOOKS[pb].title
        topics.append(Topic(playbook=pb, title=title[:60], facts=facts))
    for s in custom:
        topics.append(
            Topic(
                playbook="custom",
                title=s.title[:60],
                purpose=f"Answer questions about {s.title}.",
                facts=s.text,
            )
        )
    topics = _limit_topics(topics)

    bp = Blueprint(
        business_name=business_name,
        role=_role_from(sections, use_case),
        call_type=call_type,
        language=language,
        agent_gender=agent_gender,
        topics=topics,
        general_rules="\n\n".join(general),
    )
    if not topics:
        bp.warnings.append(
            "No topics were found in the description; add at least one topic below."
        )
    return normalize(bp)


# Related topics that read naturally as one when there are too many to offer.
_MERGE_PAIRS = (
    ("recommend", "discover", "Find the right product"),
    ("compare", "product_info", "Product details and comparison"),
    ("offers", "payments", "Offers, payments and EMI"),
    ("exchange", "support", "Exchange, warranty and support"),
)


def _merge(a: Topic, b: Topic, title: str) -> Topic:
    facts = "\n\n".join(x for x in (b.facts, a.facts) if x.strip())
    return Topic(
        playbook=b.playbook,
        title=title,
        facts=facts[:MAX_FACTS_PER_TOPIC],
        purpose=b.purpose or a.purpose,
    )


def _limit_topics(topics: list[Topic]) -> list[Topic]:
    """Merge related topics, then fold the smallest into 'Other help', down to MAX_TOPICS."""
    topics = list(topics)
    for src, dst, title in _MERGE_PAIRS:
        if len(topics) <= MAX_TOPICS:
            return topics
        a = next((t for t in topics if t.playbook == src), None)
        b = next((t for t in topics if t.playbook == dst), None)
        if a and b:
            topics[topics.index(b)] = _merge(a, b, title)
            topics.remove(a)
    if len(topics) <= MAX_TOPICS:
        return topics
    keep = sorted(topics, key=lambda t: len(t.facts), reverse=True)[: MAX_TOPICS - 1]
    keep_ids = {id(t) for t in keep}
    rest = [t for t in topics if id(t) not in keep_ids]
    other = Topic(
        playbook="custom",
        title="Other help",
        purpose="Answer other questions about the business.",
        facts="\n\n".join(f"### {t.title}\n{t.facts}".strip() for t in rest)[
            :MAX_FACTS_PER_TOPIC
        ],
    )
    return [t for t in topics if id(t) in keep_ids] + [other]
