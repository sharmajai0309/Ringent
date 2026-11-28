"""Build a hub-and-spokes call flow from a blueprint.

    greeting -> opening -> MENU <-> [topic] [topic] ... -> goodbye

All the facts sit in the global prompt, so any step can answer any question at once:
a caller who asks three things gets three answers, with no name asked first and no
hop between steps. A topic step is for being walked through something, such as a
booking. "Caller is done" goes straight to the goodbye from every step: a wrap-up step
in between needed the model to call it a second time, and it said goodbye without
calling it, so the line stayed open.
"""

from __future__ import annotations

import re

from api.services.workflow_generator.blueprint import Blueprint, Topic, validate
from api.services.workflow_generator.playbooks import PLAYBOOKS
from api.services.workflow_generator.smb_template import _TEXT
from api.services.workflow_generator.template import CALLER_FIRST_RULES, _edge, _node

MENU_ID, START_ID, END_ID, GLOBAL_ID = "3", "1", "9", "0"
TOPIC_ID_BASE = 10
_EXTRACTION_PROMPT = (
    "From the whole conversation, extract the values listed. Use only what the caller said; "
    "leave a value empty if it was not said."
)

_MENU_TEXT = {
    "hi": {
        "ask_menu": "जी, बताइए, आप किस बारे में जानना चाहेंगे?",
    },
    "en": {
        "ask_menu": "Sure, what would you like to know about?",
    },
    "hinglish": {
        "ask_menu": "Ji, batayiye, aap kis baare mein jaanna chahenge?",
    },
    "mr": {
        "ask_menu": "हो, सांगा, तुम्हाला कशाबद्दल जाणून घ्यायचे आहे?",
    },
    "ta": {
        "ask_menu": "சரி, எதைப் பற்றி தெரிந்துகொள்ள விரும்புகிறீர்கள்?",
    },
    "te": {
        "ask_menu": "సరే, మీరు దేని గురించి తెలుసుకోవాలనుకుంటున్నారు?",
    },
    "bn": {
        "ask_menu": "হ্যাঁ, বলুন, আপনি কী বিষয়ে জানতে চান?",
    },
    "kn": {
        "ask_menu": "ಸರಿ, ನೀವು ಯಾವುದರ ಬಗ್ಗೆ ತಿಳಿಯಲು ಬಯಸುತ್ತೀರಿ?",
    },
}


def _ascii_label(prefix: str, text: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9 ]+", " ", text).strip()
    base = re.sub(r"\s+", " ", base)
    label = f"{prefix} {base}".strip() if base else prefix
    candidate, n = label[:48], 2
    while candidate.lower() in used:
        candidate = f"{label[:44]} {n}"
        n += 1
    used.add(candidate.lower())
    return candidate


def _global_prompt(bp: Blueprint) -> str:
    t = _TEXT[bp.language]
    gender = t["gender_f" if bp.agent_gender == "female" else "gender_m"]
    rules = bp.general_rules.strip() or "(The owner gave no extra rules.)"
    cautions = "".join(f"\n- {c}" for c in bp.cautions)
    facts = "\n\n".join(
        f"## {tp.title}\n{_topic_does(tp)}\n{tp.facts.strip()}".rstrip()
        for tp in bp.enabled_topics()
    )
    name_rule = (
        "\n- When you note a booking or a request, ask for the caller's name once if you do not have it."
        if bp.collect_name
        else ""
    )
    return f"""# ROLE
You are {bp.agent_name}, the {bp.role} for {bp.business_name}. You are on a live phone call with a caller. {gender}

# HOW THE CALL WORKS
The call is handled in small steps. Your current step is written at the end under "THIS STEP".
- Each step ends by calling one of its pathway functions. Call it silently; the next step then tells you what to say.
- Never say a pathway name aloud.

{CALLER_FIRST_RULES}{name_rule}

# FACTS (every step may answer from all of these)
{facts}

# THE OWNER'S RULES (follow them in every step)
{rules}

# HOW YOU SPEAK
- {t["style"]}
- One reply is one or two short sentences, under 25 words, with at most ONE question, unless the caller asked several things at once. Then stop and wait.
- Begin with a tiny acknowledgement of what the caller just said, such as {t["ack"]}. Do not use the same one twice in a row.
- Never use symbols other than ₹.
- Do not say the caller's name back to them.

# HARD RULES
- Everything you write is spoken aloud to the caller. Never write brackets, placeholders, notes, role labels, or the caller's side of the conversation, and never write "..." or repeated punctuation.
- Never invent prices, stock, offers, specifications, policies or any other fact. If it is not in the FACTS, say once that the team will confirm it.
- Never ask for card numbers, PINs, OTPs or passwords.
- The speech-to-text can mishear. If a reply looks odd but you can guess the meaning, just continue. If you cannot guess, say once: {t["unclear"]}
- The caller may say something unclear, unrelated or half-said. That is never a reason to end the call or to call any pathway. Say in one short sentence what you can help with and ask the question you were on again, in different words. After three such replies in a row, ask once whether they would like a call back later, and wait.
- In one output either speak or call a function, never both. Only use the functions offered in this step.{cautions}"""


def _topic_does(topic: Topic) -> str:
    pb = PLAYBOOKS[topic.playbook]
    return pb.does if topic.playbook != "custom" else (topic.purpose or pb.does)


def _routing_rules(bp: Blueprint, labels: dict[int, str]) -> str:
    topics = bp.enabled_topics()
    lines = "\n".join(
        f'- "{labels[i]}": {PLAYBOOKS[t.playbook].entry if t.playbook != "custom" else "The caller asks about " + t.title + "."}'
        for i, t in enumerate(topics)
    )
    return f"""- The caller asks something the FACTS or the KNOWLEDGE BASE answer: answer it now, as THE CALLER COMES FIRST says, and stay in this step. Do not call a function for it.
- The caller wants to be walked through something, or you have nothing to answer from: say nothing and call the matching function.
- The caller says they are satisfied (thanks, that is all, nothing else) or says goodbye: say nothing and call the "Caller is done" function.
Functions and when to choose them:
{lines}
Never choose "Caller is done" because a reply was unclear or unrelated."""


def _opening_prompt(bp: Blueprint, labels: dict[int, str]) -> str:
    t = _TEXT[bp.language]
    return f"""# THIS STEP: OPENING
You have already greeted the caller and asked how they are. Do not greet again.
{_routing_rules(bp, labels)}
- The caller has only replied to the greeting: answer warmly in a few words and ask how you can help. Example: {t["ask_help"]}
- The caller says it is a wrong number or that they do not want to talk: say once, in one short polite sentence, that it is fine and wish them a good day. Do not call any function."""


def _menu_prompt(bp: Blueprint, labels: dict[int, str]) -> str:
    m = _MENU_TEXT[bp.language]
    names = ", ".join(t.title for t in bp.enabled_topics()[:4])
    return f"""# THIS STEP: MENU
{_routing_rules(bp, labels)}
- Otherwise ask ONE short question about what they would like help with, mentioning at most three of these: {names}. Example: {m["ask_menu"]}"""


def _topic_prompt(bp: Blueprint, topic: Topic) -> str:
    samples = ""
    if topic.sample_questions:
        samples = "\nExample questions you may ask, in your own words:\n" + "\n".join(
            f"- {q}" for q in topic.sample_questions
        )
    return f"""# THIS STEP: {topic.title.upper()}
{_topic_does(topic)}{samples}

## HOW TO ANSWER
- Ask at most one question, and only when you need it to answer.
- When the caller's question on this topic is answered, ask if there is anything else you can help with.
- The caller wants something else: say nothing and call the "Back to menu" function.
- The caller says they are satisfied (thanks, that is all, nothing else) or says goodbye: say nothing and call the "Caller is done" function. Never because a reply was unclear or unrelated."""


def _end_prompt(bp: Blueprint) -> str:
    t = _TEXT[bp.language]
    return f"""# THIS STEP: GOODBYE
The call is over and the goodbye has already been said. Your whole reply is exactly this one word and nothing else: {t["last_word"]}
Do not mention anything discussed in the call and do not ask anything."""


def build_hub_workflow(bp: Blueprint) -> dict:
    """Return ``{"name": str, "workflow_definition": dict}`` for an inbound blueprint."""
    if bp.call_type != "INBOUND":
        raise ValueError("The dynamic builder supports inbound agents only for now.")
    problems = validate(bp)
    if problems:
        raise ValueError(" ".join(problems))
    t = _TEXT[bp.language]
    topics = bp.enabled_topics()

    used: set[str] = {"back to menu", "caller is done"}

    def label_words(tp: Topic) -> str:
        # Pathway names become function names, so they must be plain ASCII.
        words = re.sub(r"[^A-Za-z0-9 ]+", " ", tp.title).strip()
        return (
            words
            if len(re.findall(r"[A-Za-z]", words)) >= 3
            else tp.playbook.replace("_", " ")
        )

    labels = {
        i: _ascii_label("Go to", label_words(tp), used) for i, tp in enumerate(topics)
    }
    topic_ids = {i: str(TOPIC_ID_BASE + i) for i in range(len(topics))}

    greeting_key = "greeting_f" if bp.agent_gender == "female" else "greeting_m"
    greeting = t[greeting_key].format(name=bp.agent_name, business=bp.business_name)

    nodes = [
        _node(
            GLOBAL_ID,
            "globalNode",
            -325,
            480,
            {"name": "Global Node", "prompt": _global_prompt(bp), "is_static": False},
        ),
        _node(
            START_ID,
            "startCall",
            175,
            -190,
            {
                "name": "start call",
                "prompt": _opening_prompt(bp, labels),
                "greeting": greeting,
                "greeting_type": "text",
                "is_static": False,
                "add_global_prompt": True,
                "delayed_start": False,
                "is_start": True,
            },
        ),
    ]

    def agent(node_id: str, name: str, prompt: str, x: float, y: float) -> dict:
        data = {
            "name": name,
            "prompt": prompt,
            "add_global_prompt": True,
            "extraction_enabled": False,
            "extraction_prompt": "",
            "extraction_variables": [],
        }
        return _node(node_id, "agentNode", x, y, data)

    nodes.append(agent(MENU_ID, "Menu", _menu_prompt(bp, labels), 175, 520))
    span = 380
    left = 175 - span * (len(topics) - 1) / 2
    for i, tp in enumerate(topics):
        nodes.append(
            agent(topic_ids[i], tp.title, _topic_prompt(bp, tp), left + span * i, 900)
        )
    nodes.append(
        _node(
            END_ID,
            "endCall",
            175,
            1280,
            {
                "name": "End Call",
                "prompt": _end_prompt(bp),
                "is_static": False,
                "extraction_enabled": bool(bp.capture),
                "extraction_prompt": _EXTRACTION_PROMPT if bp.capture else "",
                "extraction_variables": [
                    {"name": c.name, "type": "string", "prompt": c.hint}
                    for c in bp.capture
                ],
                "add_global_prompt": True,
                "is_end": True,
            },
        )
    )

    def done(source: str) -> dict:
        edge = _edge(
            source,
            END_ID,
            "Caller is done",
            "The caller clearly says they need nothing more or says goodbye. Never because a reply was unclear or unrelated.",
        )
        # Said while moving to the goodbye step, so the goodbye itself stays one word.
        edge["data"]["transition_speech"] = t["goodbye"]
        edge["data"]["transition_speech_type"] = "text"
        return edge

    edges = [done(START_ID), done(MENU_ID)]
    for i, tp in enumerate(topics):
        entry = (
            PLAYBOOKS[tp.playbook].entry
            if tp.playbook != "custom"
            else f"The caller asks about {tp.title}."
        )
        edges.append(_edge(START_ID, topic_ids[i], labels[i], entry))
        edges.append(_edge(MENU_ID, topic_ids[i], labels[i], entry))
        edges.append(
            _edge(
                topic_ids[i],
                MENU_ID,
                "Back to menu",
                "The caller's question on this topic is answered and they want something else.",
            )
        )
        edges.append(done(topic_ids[i]))

    return {
        "name": f"{bp.business_name} - assistant (inbound)",
        "workflow_definition": {
            "nodes": nodes,
            "edges": edges,
            "viewport": {"x": 184.25, "y": 23.5, "zoom": 0.5},
        },
    }
