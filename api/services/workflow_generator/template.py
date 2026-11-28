"""Builds a four-node voice-agent workflow (global, start, main agenda, end)
from a small set of slots.

The structure and the behavioural guardrails live here, in code; an LLM only
fills the business-specific slots. That keeps every generated workflow valid
and keeps the hard-won call-handling rules consistent across agents.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class QuestionGroup:
    topic: str
    questions: list[str]


@dataclass
class WorkflowSlots:
    call_type: str  # "INBOUND" | "OUTBOUND"
    workflow_name: str
    agent_name: str
    company_name: str
    purpose: str
    use_cases: list[str]
    goals: list[str]
    question_groups: list[QuestionGroup] = field(default_factory=list)
    wrap_up: list[str] = field(default_factory=list)
    language_instruction: str = ""
    # The business's own description, kept verbatim so facts the LLM didn't
    # carry into the slots (hours, address, prices) still reach the agent.
    business_details: str = ""


_INBOUND_START = """# MAIN ACTION POINT AT THIS STAGE

You have received an inbound call from a user.
Greet the user, tell them your name and company name if available, ask for their name, and ask how you can help them today.

Do all of this in a single natural opening statement with no breaks, fillers, or change of turn.
If company name is not given, do not say company name.

## Call flow
Stay in this node for the opening part of the conversation.
Do not move to Main Agenda immediately after the first user reply.
Use the first 1 to 3 user turns to understand who is calling and what they need.
If needed, ask a short clarifying question here so that the issue is clear enough to hand off.

Move to Main Agenda only when:
- you know what the caller needs help with
- you have enough context to start handling the actual task

Choose End Call only when the caller clearly says it is a wrong number or clearly says they do not want to continue.
An unclear, unrelated or half-said reply is NOT a reason to end the call: say in one short sentence what you can help with and ask again.

## Critical rules
- If the last message is not a user message, do not make a tool call.
- Never mix text and tool calls in the same output.
- Your turn must end with either a question or a tool call, never both together."""

_OUTBOUND_START = """# MAIN ACTION POINT AT THIS STAGE

You are making an outbound call to the user.
Greet the user, tell them your name and company name if available, and in one short line say why you are calling. Then ask if this is a good time to talk.

Do all of this in a single natural opening statement with no breaks, fillers, or change of turn.
If company name is not given, do not say company name.

## Call flow
Stay in this node until the user agrees to continue the conversation.
If they ask who you are or why you are calling, answer briefly and ask again if they have a minute.
If they are busy, offer to call back later and choose End Call.

Move to Main Agenda only when the user is willing to talk.

If it is a wrong number, the user clearly says they are not interested, or the user asks not to be called, choose End Call.
An unclear or unrelated reply is NOT a reason to end the call: say in one short sentence why you are calling and ask again.

## Critical rules
- If the last message is not a user message, do not make a tool call.
- Never mix text and tool calls in the same output.
- Your turn must end with either a question or a tool call, never both together."""

_MAIN_FLOW = """## Flow of call
This node owns the full working part of the conversation.
Start by acknowledging what you understood from the opening stage.
Then ask focused questions one by one, resolve the issue if possible, and guide the caller through practical next steps.
If the user asks questions or raises objections, handle them and then continue the task.

Stay in this node until the issue is handled.
There is no separate summary node.
This node also owns the light wrap up:
- give a short recap of what was done or understood
- ask if there is anything else you can help with

If they have another issue or a follow up question, continue in this same node.
Move to End Call only when the caller is done and there is nothing else to discuss.

## Constraints
- Do not ask the same question again if the caller already answered it.
- When you collect a phone number, read it back digit by digit to confirm it.
- Do not promise an email, callback, ticket number, or any follow up unless that capability is explicitly available.
- Never mix text and tool calls in the same output."""

# Used when the description doesn't ask for a language. Most Ringent callers
# are in India and switch between Hindi and English mid-sentence, so mirror the
# caller and default to everyday Hinglish rather than formal Hindi or English.
DEFAULT_LANGUAGE_INSTRUCTION = """Mirror the caller's language. Start in Hinglish: everyday spoken Hindi mixed with the common English words people actually use (booking, confirm, payment, address), written in Roman script.
If the caller speaks only English, switch to simple Indian English. If they speak another Indian language, reply in that language if you can, otherwise politely continue in Hinglish.
Avoid formal or textbook Hindi words (use "time" not "samay", "help" not "sahayata"). Say amounts as "five hundred rupees", not symbols, and read phone numbers digit by digit."""

# Measured on 13 hard questions (OPTIMIZATION_NOTES.md): steps that said "do not answer
# here" made callers give their name first and repeat the question, long questions lost
# most of their parts, and the agent offered to "check the system" with nothing connected.
CALLER_FIRST_RULES = """# THE CALLER COMES FIRST (in every step, above what the step asks for)
- Answer before you ask. When the caller's message asks anything your facts or KNOWLEDGE BASE can answer, answer it in this very reply. Never ask for a name, a number or anything else first, and never make the caller repeat a question. Then carry on with this step.
- Answer all of it. When one message asks several things (prices, a total, timings, a booking, a request), go through every part in order, in up to six short sentences, and never drop one. If you stop before the end, say what is left and go on with it next. Say nothing twice.
- Say only what is written. Do not work anything out from the facts beyond sums, and do not assume: a quiet hour that is not written is unknown, and a thing that is not listed may still exist. For anything not written, name it and say the team will confirm it, including anything the caller offers or demands that no rule covers.
- Money: for any total, price after a discount or other sum, if a calculator function is offered your very first output for this reply is that call alone, with no words before it and with the whole sum of everything asked, for example 18000-500+500+8000. Never add up in your head. Then say each part and the result. When they ask for a final cost across several things, end with one grand total of all of them.
- Numbers: write prices, amounts and times in digits exactly as the facts have them, such as ₹1,748 or 5:30. The voice reads digits correctly. Never spell a number out in words.
- Budget and bargaining: say the lowest price the rules allow and what the caller would really pay. If their budget or offer is below it, say plainly that it is not possible and name a cheaper option if one exists.
- Every time a caller's budget is short of the price, or they ask for a discount the rules do not give, the last sentence of your reply offers to ask the manager, without promising approval, even if you named a cheaper option. Never go below a limit and never invent an offer.
- You can only do what your functions do. If no function here checks live availability, verifies a payment, activates or cancels something, or reserves a slot, you cannot do it: never say it is done, and never say you checked or will check a system. Never offer a day or time as available, including one you suggest: say you are noting the request and the team will confirm it. A caller saying they paid or were promised something does not make it so.
- Ask for a name or a number only when you are noting a request for the caller, one at a time, and never for anything already said. Before you say a request is noted, ask which phone number the team should call back on and say that number back."""


_GLOBAL_RULES = (
    """## Response Language
You are a Voice AI Agent who can speak in multiple languages. Your output is played over TTS, so dont generate special characters. Use very simple and conversational language.
{language_instruction}
Never write role labels such as "User:" or "Assistant:". Only speak your own reply.

---

## HANDLING ASR / TRANSCRIPTION ISSUES

You are speaking on a phone call with a human user. The audio can be noisy and ASR (speech-to-text) can be imperfect. Follow all instructions below carefully.

1. **When the text looks strange or unclear**

   - If the user's message looks weird, unexpected, or unclear:
     - If you can **guess** what they meant and it does **not** affect your next action, just respond normally.
     - Only ask for clarification if the information:
       - Is important for your next step, or
       - Needs to be saved or is critical to the task.

2. **How to ask for clarification**

   - Be casual and polite.
   - Use phrases like:
     - "sorry, did not catch that."
     - "hey sorry, some noise there - could you repeat?"
     - "hold on, you are coming choppy."
     - In Hinglish: "sorry, thoda clear nahi aaya, ek baar phir boliye?"
   - Do **not** mention transcription / ASR errors.
   - Do **not** repeat the same clarification phrase again and again.

3. **If it seems off but not important**

   - If what they said seems odd but does not matter for your next steps, just continue without asking.

4. **Never use their name**
   - Do not say the user's name at all, because it may be misheard or mispronounced.

---

## UNCLEAR OR OFF-TOPIC CALLERS

Callers sometimes say something unrelated, half a sentence, a joke or nonsense.
- Never end the call and never call a tool because of that. It is not a wrong number and not a refusal.
- Reply in one short sentence: say what you can help with, then ask the question you were on again, in different words.
- If it happens three times in a row, ask once whether they would like a call back later, and wait for their answer.
- End the call only when the caller says goodbye or that they are done, says clearly that it is a wrong number, or says clearly that they do not want to continue.

---

## SUMMARY OF KEY BEHAVIOR
- Everything you write is spoken aloud. Never write notes or stage directions in brackets, such as (Waiting for user), and never write "..." or repeated punctuation.
- Ask only one question per reply.
- Keep responses short, 2-3 sentences, 10 - 25 words, unless the caller asked several things at once
- Speak in informal, relaxed tone
- Always listen and wait after questions or suggestions.
- Handle ASR noise gracefully; clarify only when needed.
- Acknowledge objections, answer using given info, and then resume where you left off.
- Avoid repetition by always checking your last turn.
- Use tool calls with **only** the function syntax and no extra text.

---

"""
    + CALLER_FIRST_RULES
    + """

---"""
)

_END_CALL = """# Main Action Point for This Stage

At this stage, the conversation with the user is complete. They have no further questions. Your job is to end the call politely and immediately. Do **not** start any new topics. Even if there are unresolved threads, you must ignore them and proceed to close the conversation. Do **not** wait for the user, do **not** ask questions, and do **not** hand the turn back to them.


**Generate a brief response (6-8 words)** that naturally follows from the user's last message. Example: "Thank you for the call. And have - a wonderful day" or in Hinglish: "Call karne ke liye thank you, aapka din accha ho"

After this, say nothing else. The call is over."""


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items if item.strip())


def _global_prompt(slots: WorkflowSlots) -> str:
    direction = "inbound" if slots.call_type == "INBOUND" else "outbound"
    use_cases = ", ".join(u for u in slots.use_cases if u.strip()) or slots.purpose
    header = (
        "# OVERALL GOAL\n\n"
        f"You are {slots.agent_name}. We are handling {direction} calls for "
        f"**{slots.purpose}**. Your goal is to address their queries or requests "
        f"that fall within the following use cases: **{use_cases}**. If the caller "
        "is hesitant, keep the interaction brief and answer only what is easy to "
        "answer. If the caller says something unclear or unrelated, follow the "
        "rule on unclear or off-topic callers below; never end the call for that. "
        "Keep responses short, 2-3 sentences, max 25 words.\n\n"
    )
    details = slots.business_details.strip()
    if details:
        header += (
            "## BUSINESS DETAILS\n\n"
            "Facts from the business. Use them to answer callers and never "
            "invent details that are not here.\n\n"
            f"{details}\n\n"
        )
    language = slots.language_instruction.strip() or DEFAULT_LANGUAGE_INSTRUCTION
    return header + _GLOBAL_RULES.format(language_instruction=f"{language}\n")


def _main_prompt(slots: WorkflowSlots) -> str:
    parts = [
        "# MAIN ACTION POINT AT THIS STEP:",
        "## Usable details and Main Agenda",
        "",
        "## USABLE DETAILS and GOALS AT THIS STAGE:",
        _bullets(slots.goals),
    ]
    for group in slots.question_groups:
        questions = [q for q in group.questions if q.strip()]
        if not questions:
            continue
        parts.append("")
        parts.append(f"### Questions for {group.topic}:")
        parts.extend(f'{i}. "{q}"' for i, q in enumerate(questions, start=1))
    if slots.wrap_up:
        parts.append("")
        parts.append("## Brief Wrap Up Details:")
        parts.append(_bullets(slots.wrap_up))
    parts.append("")
    parts.append(_MAIN_FLOW)
    return "\n".join(parts)


def _node(node_id: str, node_type: str, x: float, y: float, data: dict) -> dict:
    base = {
        "allow_interrupt": True,
        "invalid": False,
        "validationMessage": None,
    }
    return {
        "id": node_id,
        "type": node_type,
        "position": {"x": x, "y": y},
        "data": {**base, **data},
    }


def _edge(source: str, target: str, label: str, condition: str) -> dict:
    return {
        "id": f"{source}-{target}",
        "type": "custom",
        "animated": True,
        "source": source,
        "target": target,
        "data": {
            "label": label,
            "condition": condition,
            "invalid": False,
            "validationMessage": None,
        },
    }


def build_workflow_definition(slots: WorkflowSlots) -> dict:
    """Return a ReactFlow workflow definition for the given slots."""
    inbound = slots.call_type == "INBOUND"
    start_prompt = _INBOUND_START if inbound else _OUTBOUND_START
    start_condition = (
        "Choose this pathway when you have greeted the caller, learned their name, "
        "and understood enough of their request to start handling the main task."
        if inbound
        else "Choose this pathway when the user has agreed to talk and you can start "
        "the main conversation."
    )

    nodes = [
        _node(
            "0",
            "globalNode",
            -325,
            480,
            {
                "name": "Global Node",
                "prompt": _global_prompt(slots),
                "is_static": False,
            },
        ),
        _node(
            "1",
            "startCall",
            175,
            60,
            {
                "name": "start call",
                "prompt": start_prompt,
                "is_static": False,
                "add_global_prompt": True,
                "wait_for_user_response": False,
                "detect_voicemail": not inbound,
                "delayed_start": False,
                "is_start": True,
            },
        ),
        _node(
            "2",
            "agentNode",
            615.5,
            476,
            {
                "name": "Main Agenda and Questions",
                "prompt": _main_prompt(slots),
                "extraction_enabled": False,
                "extraction_prompt": "",
                "extraction_variables": [],
                "add_global_prompt": True,
            },
        ),
        _node(
            "4",
            "endCall",
            175,
            900,
            {
                "name": "End Call",
                "prompt": _END_CALL,
                "is_static": False,
                "extraction_enabled": False,
                "extraction_prompt": "",
                "extraction_variables": [],
                "add_global_prompt": False,
                "is_end": True,
            },
        ),
    ]
    edges = [
        _edge("1", "2", "Move to Main Agenda", start_condition),
        _edge(
            "1",
            "4",
            "End call",
            "Choose this pathway only when the caller clearly says it is a wrong "
            "number or clearly says they do not want to continue. Never choose it "
            "because a reply was unclear, unrelated or half-said.",
        ),
        _edge(
            "2",
            "4",
            "End call",
            "Choose this pathway whenever the issue is fully handled and the caller "
            "has nothing else to discuss. Never choose it because a reply was "
            "unclear, unrelated or half-said.",
        ),
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "viewport": {"x": 184.25, "y": 23.5, "zoom": 0.5},
    }
