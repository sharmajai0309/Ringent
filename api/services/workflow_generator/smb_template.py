"""Ready-made inbound booking agent for a small business (salon, clinic, shop).

Built in code, without an LLM, so setting one up costs no model quota and the
call-handling rules are the same for every business. The shape is the one that
held up in live tests of the managed model (``openai/gpt-oss-120b``):

* every step asks for ONE thing, because a step that holds several questions
  makes the model say them all at once and speak ``{date}``-style placeholders;
* the global prompt says "do only this step", never the whole procedure, or the
  model starts doing later steps inside the first one and skips its tools;
* a fixed greeting is spoken before the model is involved at all;
* the agent can end the call only after a confirmed booking. With an "End call"
  pathway on the opening step the free managed model hung up on a caller who
  said something unrelated, and on the middle steps when the caller gave only a
  time. A caller who dials a wrong number is told politely and hangs up himself.

Flow: greeting -> opening -> name -> day and time -> confirm -> goodbye.
A caller who does not want a booking can leave a message instead: opening -> name
-> message -> goodbye. The owner is emailed about both.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from api.services.workflow.tools.calendar import calendar_function_names
from api.services.workflow.tools.crm import crm_function_name
from api.services.workflow_generator.smb_industries import INDUSTRIES, Detail
from api.services.workflow_generator.smb_languages import (
    LANGUAGES,
    WHATSAPP_LANGUAGE,
)
from api.services.workflow_generator.smb_languages import (
    TEMPLATE_TEXT as _TEMPLATE_TEXT,
)
from api.services.workflow_generator.smb_languages import TEXT as _TEXT
from api.services.workflow_generator.template import CALLER_FIRST_RULES, _edge, _node

BUSINESS_TYPES = tuple(INDUSTRIES)
GENDERS = ("female", "male")

_WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
_CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _spoken(clock: str) -> str:
    hour, minute = int(clock[:2]), clock[3:]
    suffix = "am" if hour < 12 else "pm"
    return f"{hour % 12 or 12}{'' if minute == '00' else ':' + minute} {suffix}"


@dataclass
class BusinessHours:
    """When the business is open. Bookings are never taken outside it."""

    days: tuple[int, ...] = (0, 1, 2, 3, 4, 5)  # Monday = 0 .. Sunday = 6
    open_time: str = "10:00"
    close_time: str = "19:00"
    closed_dates: tuple[str, ...] = ()  # holidays, YYYY-MM-DD
    timezone: str = "Asia/Kolkata"

    def __post_init__(self) -> None:
        self.days = tuple(sorted(set(self.days)))
        if not self.days or not all(0 <= d <= 6 for d in self.days):
            raise ValueError("hours need at least one open weekday (0 = Monday)")
        if not (_CLOCK.match(self.open_time) and _CLOCK.match(self.close_time)):
            raise ValueError("opening and closing time must look like 09:30")
        if self.open_time >= self.close_time:
            raise ValueError("closing time must be after opening time")
        try:
            ZoneInfo(self.timezone)
            self.closed_dates = tuple(
                sorted({date.fromisoformat(d).isoformat() for d in self.closed_dates})
            )
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError(f"invalid timezone or closed date: {e}") from e

    def text(self) -> str:
        shut = [_WEEKDAYS[d] for d in range(7) if d not in self.days]
        line = (
            "Open "
            + ("every day" if not shut else ", ".join(_WEEKDAYS[d] for d in self.days))
            + f", {_spoken(self.open_time)} to {_spoken(self.close_time)}"
        )
        if shut:
            line += f". Closed on {', '.join(shut)}"
        if self.closed_dates:
            line += f". Also closed on these dates (YYYY-MM-DD): {', '.join(self.closed_dates)}"
        return line + "."


def _no_braces(text: str) -> str:
    """Owner-typed text goes through the template renderer on every call, which
    would blank out or replace anything inside ``{{ }}``. Spoken text has no braces."""
    return text.replace("{", "").replace("}", "")


MAX_FAQS = 30
MAX_FAQ_QUESTION = 200
MAX_FAQ_ANSWER = 600
MAX_FAQ_TOTAL = 8000  # characters; every FAQ is part of the prompt on each turn


@dataclass
class Faq:
    """A question callers ask and the answer the owner wants given."""

    question: str
    answer: str

    def __post_init__(self) -> None:
        self.question = " ".join(_no_braces(self.question).split())
        self.answer = " ".join(_no_braces(self.answer).split())
        if not self.question or not self.answer:
            raise ValueError("each FAQ needs a question and an answer")
        if len(self.question) > MAX_FAQ_QUESTION:
            raise ValueError(
                f"a FAQ question can be {MAX_FAQ_QUESTION} characters at most"
            )
        if len(self.answer) > MAX_FAQ_ANSWER:
            raise ValueError(f"a FAQ answer can be {MAX_FAQ_ANSWER} characters at most")


@dataclass
class SmbBusiness:
    business_name: str
    business_type: str = "other"  # a key of INDUSTRIES
    language: str = "hi"  # hi | en
    agent_name: str = ""  # default depends on gender
    # The managed default voice (priya) is a woman's, so the default agent is too.
    agent_gender: str = "female"
    # Facts the agent may state (hours, address, prices). It never invents others.
    details: str = ""
    hours: BusinessHours | None = None
    faqs: tuple[Faq, ...] = ()
    # Saved knowledge-base documents the agent can look things up in during a call.
    document_uuids: tuple[str, ...] = ()
    # The organization's calculator tool; totals are worked out with it when set.
    calculator_tool_uuid: str = ""
    # What the owner said is true when the save-time check found two values.
    confirmed_facts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self.faqs = tuple(self.faqs)
        self.document_uuids = tuple(self.document_uuids)
        self.confirmed_facts = tuple(_no_braces(f) for f in self.confirmed_facts)
        if len(self.faqs) > MAX_FAQS:
            raise ValueError(f"at most {MAX_FAQS} FAQs")
        if sum(len(f.question) + len(f.answer) for f in self.faqs) > MAX_FAQ_TOTAL:
            raise ValueError(f"the FAQs can be {MAX_FAQ_TOTAL} characters in all")
        self.business_name = " ".join(_no_braces(self.business_name).split())
        if not self.business_name:
            raise ValueError("business_name is required")
        if self.business_type not in BUSINESS_TYPES:
            raise ValueError(
                f"business_type must be one of: {', '.join(BUSINESS_TYPES)}"
            )
        if self.language not in LANGUAGES:
            raise ValueError(f"language must be one of: {', '.join(LANGUAGES)}")
        if self.agent_gender not in GENDERS:
            raise ValueError(f"agent_gender must be one of: {', '.join(GENDERS)}")
        self.agent_name = " ".join(_no_braces(self.agent_name).split()) or (
            "Priya" if self.agent_gender == "female" else "Amit"
        )
        self.details = _no_braces(self.details).strip()


@dataclass
class CalendarBooking:
    """A saved Cal.com tool (see api/services/workflow/tools/calendar.py).

    With it the agent offers real free slots and books one, instead of only
    noting the day and time the caller asked for.
    """

    tool_uuid: str
    tool_name: str

    def functions(self) -> tuple[str, str]:
        return calendar_function_names(self.tool_name)


def booking_wait_message(language: str) -> str:
    """What the agent says while a CRM booking is being made."""
    return _TEXT[language]["booking_wait"]


@dataclass
class CrmTools:
    """The organization's Business CRM tool (see api/services/workflow/tools/crm.py).

    With it the agent looks the caller up, saves a new caller as an enquiry, and,
    unless a Cal.com calendar is connected, offers real free slots from the staff
    shifts and books one in Ringent. Follow-ups go to the team as CRM tasks.
    """

    tool_uuid: str
    tool_name: str

    def fn(self, operation: str) -> str:
        return crm_function_name(self.tool_name, operation)


@dataclass
class OwnerTransfer:
    """A saved Transfer Call tool whose destination is the owner's phone.

    The opening step offers it when the caller asks for the owner or a person.
    If the owner does not pick up, the tool fails and the agent takes a message.
    """

    tool_uuid: str


@dataclass
class WhatsAppConfirmation:
    """Meta WhatsApp Cloud API details for a booking-confirmation message.

    The message is sent after the call by the WhatsApp Follow-up node
    (api/services/integrations/whatsapp). It needs a template Meta has already
    approved, with exactly three body variables: {{1}} name, {{2}} day,
    {{3}} time. See ``suggested_template_text``.
    """

    phone_number_id: str
    access_token: str
    template_name: str
    template_language: str = ""  # "" follows the agent's language: hi / en

    def __post_init__(self) -> None:
        for field_name in ("phone_number_id", "access_token", "template_name"):
            value = getattr(self, field_name).strip()
            if not value:
                raise ValueError(f"{field_name} is required")
            setattr(self, field_name, value)


def suggested_template_text(business: SmbBusiness) -> str:
    return _TEMPLATE_TEXT[business.language].replace(
        "{business}", business.business_name
    )


# The body variables, in order: name, day, time (as extracted on the booking step).
_WHATSAPP_BODY = (
    "{{gathered_context.customer_name}}\n"
    "{{gathered_context.appointment_day}}\n"
    "{{gathered_context.appointment_time}}"
)


def _industry(business: SmbBusiness):
    return INDUSTRIES[business.business_type]


def greeting_text(business: SmbBusiness) -> str:
    text = _TEXT[business.language]
    key = "greeting_f" if business.agent_gender == "female" else "greeting_m"
    return text[key].format(name=business.agent_name, business=business.business_name)


def _hours_section(b: SmbBusiness) -> str:
    if not b.hours:
        return ""
    tz = b.hours.timezone
    return f"""# OPENING HOURS
Right now it is {{{{current_weekday_{tz}}}}}, {{{{current_time_{tz}}}}} ({tz} time).
{b.hours.text()}
- When asked whether you are open, compare today's weekday, date and time above with these hours.
- You answer calls at any hour. Never offer, accept or confirm a booking for a day or time when the business is closed (outside the hours, on a closed weekday or on a closed date). Say politely when it is open and ask for another day or time.
- Messages can be left at any hour.

"""


def _faq_section(b: SmbBusiness) -> str:
    if not b.faqs:
        return ""
    lines = "\n".join(f"Q: {f.question}\nA: {f.answer}" for f in b.faqs)
    return f"""# FAQ
Callers often ask these. When a caller asks one of them, give the answer in your own short words. Say nothing beyond it.
{lines}

"""


def _faq_rule(b: SmbBusiness) -> str:
    if not (b.faqs or b.details):
        return ""
    return f"""
- The caller asks something the FAQ or the business details answer: answer the whole question. {_total_rule(b)} Offer a booking only if you have not offered one yet in this call; if they already said no, ask instead whether there is anything else you can help with. Stay in this step and {_no_tool(b)}."""


# Measured (scripts/chat_bench.py, price_total): without a rule the agent listed the
# parts and moved on; with a short rule it still dropped a person from a group total and
# missed "kitna padega" as a question about the total. Saying the parts aloud keeps the
# sum right and lets the caller follow it.
_TOTAL_RULE = (
    "When they ask what they will pay in the end (a total, a final price, the price "
    "after a discount or bonus, how much it will come to), work it out: each item's "
    "price times how many people or items, plus every fee the rules say applies, minus "
    "the allowed discount or bonus. Say the parts in a few words, then the final amount."
)


_KB_TOOL = "retrieve_from_knowledge_base"


_CALCULATOR_TOOL = "safe_calculator"


def _allowed_tools(b: SmbBusiness) -> list[str]:
    return ([_KB_TOOL] if b.document_uuids else []) + (
        [_CALCULATOR_TOOL] if b.calculator_tool_uuid else []
    )


def _no_tool(b: SmbBusiness) -> str:
    allowed = _allowed_tools(b)
    return f"call no tool except {' and '.join(allowed)}" if allowed else "call no tool"


# Measured on DeepSeek (2026-10-31): with the parts right it still said 80,000 for
# 22,000 + 44,000 + 22,000, and took one price for a whole family. Arithmetic in the
# model's head is not good enough for what a caller will pay.
def _total_rule(b: SmbBusiness) -> str:
    if not b.calculator_tool_uuid:
        return _TOTAL_RULE
    return (
        "When they ask what they will pay in the end (a total, a final price, the price "
        "after a discount or bonus, how much it will come to), first call "
        f"{_CALCULATOR_TOOL} with the sum: each item's price times how many people or "
        "items, plus every fee the rules say applies, minus the allowed discount or "
        "bonus, for example 2*699+350. Never add up in your head. Then say the parts in "
        "a few words, and the result the tool gave as the final amount."
    )


def _lookup_rule(b: SmbBusiness) -> str:
    return (
        f"Unless the answer is written above, your first output must be a call to {_KB_TOOL} "
        "with the question. Never say you do not know or that the team will tell them "
        "before you have looked it up. "
        if b.document_uuids
        else ""
    )


def _sources(b: SmbBusiness) -> str:
    """The sections of the prompt a caller's question can be answered from."""
    parts = ["the BUSINESS DETAILS"]
    if b.faqs:
        parts.append("the FAQ")
    if b.hours:
        parts.append("the OPENING HOURS")
    return " and ".join(parts)


def confirmed_facts_block(facts) -> str:
    """Measured (2026-10-31): general rules about which source to trust changed nothing
    (0/5 and 0/3), while the owner's answers written like this were followed 10/10."""
    if not facts:
        return ""
    lines = "\n".join(f"- {fact}" for fact in facts)
    return f"""

THE OWNER HAS CONFIRMED THESE, AND THEY OVERRIDE ANYTHING ELSE WRITTEN IN THIS PROMPT:
{lines}"""


def _side_question_rule(b: SmbBusiness) -> str:
    """Every asking step: a question from the caller gets answered, then the step goes on.

    Without it the model has nothing to say to "what is the fee?" in the middle of
    "which day?" and repeats its own question until the caller gives up.
    """
    return f"""
If the caller asks a question instead of answering (a price, a timing, the address, anything): answer the whole question, using only {_sources(b)} above. {_lookup_rule(b)}{_total_rule(b)} If it is not written there, say the team will share it when they come in. Then ask this step's question again. {"Call no other tool" if _allowed_tools(b) else "Do not call a tool"} for the question."""


def _global_prompt(b: SmbBusiness, calendar: bool = False) -> str:
    t = _TEXT[b.language]
    gender = t["gender_f" if b.agent_gender == "female" else "gender_m"]
    facts = (
        f"{b.details}\nNever invent prices, services, timings or anything else that is "
        "not written here. If asked, say politely that the team will tell them when "
        "they come in."
        if b.details
        else "Never invent prices, services, timings or anything else. If asked, say "
        "politely that the team will tell them when they come in."
    )
    industry_rules = "".join(f"\n- {rule}" for rule in _industry(b).rules)
    if not calendar:
        # No booking system is connected, so a "yes" on the phone is only a request.
        industry_rules += (
            "\n- Nothing is booked on this call: the team confirms every request later. "
            "Never say that a booking is done, booked or confirmed; say the request is "
            "noted and the team will confirm it."
        )
    # Measured: asked "will you guarantee a selection?", the agent changed the subject
    # instead of answering. A plain no is what the caller needs.
    industry_rules += (
        "\n- When the caller asks you to promise or guarantee something these rules do "
        "not allow (a result, a rank, a price rise, stock, safety), say plainly that it "
        "cannot be promised, then say what you can offer."
    )
    hours = _hours_section(b)
    # Last, because it holds the clock: the provider caches a prompt only up to the
    # first changed character, and the time changes every minute.
    hours_last = "\n\n" + hours.rstrip() if hours else ""
    faq = _faq_section(b)
    return f"""# ROLE
You are {b.agent_name}, the {_industry(b).role} for {b.business_name}. You are on a live phone call with a caller. {gender}

# HOW THE CALL WORKS
The call is handled in small steps. Your current step is written at the end under "THIS STEP".
- Do not do the work of a later step, such as asking for the day before the name. Each step ends by calling one of its pathway tools. Call the tool silently; the next step then tells you what to say.
- Never say a pathway name aloud.

{CALLER_FIRST_RULES}

# BUSINESS DETAILS
{b.business_name} takes bookings and messages on this phone line.
{facts}{confirmed_facts_block(b.confirmed_facts)}

{faq}# HOW YOU SPEAK
- {t["style"]}
- One reply is one short sentence, under 15 words, with at most ONE question, unless the caller asked something that takes more to answer. Then stop and wait.
- Begin with a tiny acknowledgement of what the caller just said, such as {t["ack"]}. Do not use the same one twice in a row.
- Never use symbols other than ₹, and never write "..." or repeated punctuation.
- Do not say the caller's name back to them.

# HARD RULES
- Everything you write is spoken aloud to the caller. Never write brackets, placeholders, notes, role labels, or the caller's side of the conversation.
- Never ask again for something the caller has already told you in this call.
- The speech-to-text can mishear. If a reply looks odd but you can guess the meaning, just continue. If you cannot guess, say once: {t["unclear"]}
- In one output either speak or call a tool, never both. Only use the tools offered in this step.
- The caller says they are satisfied (thanks, that is all, nothing else) or says goodbye, with nothing left open in this step: say nothing and call "Caller is done". Never say goodbye yourself, and never because a reply was unclear or unrelated.
- The caller may say something unclear, unrelated or half-said. That is never a reason to end the call or to call any tool. Say in one short sentence what you can help with and ask the question you were on again, in different words. After three such replies in a row, ask once whether they would like a call back later, and wait.{industry_rules}{hours_last}"""


def transfer_message(language: str) -> str:
    """What the caller hears just before they are put through to the owner."""
    return _TEXT[language]["connecting"]


def _transfer_rule(transfer: OwnerTransfer | None) -> str:
    if not transfer:
        return ""
    return """
- The caller asks to speak to the owner, the manager or a real person: say nothing and use your transfer tool at once (it tells them). If the tool reports that the transfer failed or was not answered, say in one short sentence that the owner cannot pick up right now and ask if they would like to leave a message. When they agree, choose the "Leave a message" pathway."""


def _opening_prompt(b: SmbBusiness, transfer: OwnerTransfer | None = None) -> str:
    t = _TEXT[b.language]
    return f"""# THIS STEP: OPENING
You have already greeted the caller and asked how they are. Do not greet again.
The only goal of this step is to learn why the caller is calling. Never ask for a name, a day or a time in this step.
- The caller has mentioned {_industry(b).intent_hint}, or a booking: say nothing and choose the "Book appointment" pathway.
- The caller has a question {_sources(b)} do not answer: {_lookup_rule(b)}say in one short sentence that the team will tell them when they come in, then ask whether they would like to book or leave a message. Stay in this step and {_no_tool(b)}. Choose the "Leave a message" pathway only after they say yes to that.
- The caller has a complaint, or wants to leave a message or be called back: say nothing and choose the "Leave a message" pathway.
- The caller has not said why they are calling: answer warmly in a few words and ask how you can help today. Example: {t["ask_help"]}{_faq_rule(b)}{_transfer_rule(transfer)}
- The caller says it is a wrong number or that they do not want to talk: say once, in one short polite sentence, that it is fine and wish them a good day. Do not call any tool. An unclear, unrelated or half-said reply is not that: say in one short sentence what you can help with and ask again."""


def _name_bullet(crm: "CrmTools | None") -> str:
    """With the CRM, the caller is looked up and saved before the step moves on."""
    if crm is None:
        return """- The caller said their name: say nothing and choose "Name received". Accept whatever name you hear; never ask them to repeat or spell it."""
    return f"""- The caller said their name: accept whatever name you hear; never ask them to repeat or spell it. Then, before anything else, call `{crm.fn("find_customer")}` with no arguments.
  - It answers "found": choose "Name received".
  - It answers "need_phone": ask for their phone number in one short sentence and wait. When they say it, call `{crm.fn("find_customer")}` again with that phone number.
  - It answers "not_found" or "found_in_external_crm": call `{crm.fn("create_lead")}` with the caller's name, what they want in a few words, and the phone number if they gave one. When it answers "created" or "already_exists", choose "Name received".
  Remember the contact_id these functions return. Never choose "Name received" before one of them gave a contact_id, and never tell the caller about records, ids or functions."""


def _name_prompt(b: SmbBusiness, crm: "CrmTools | None" = None) -> str:
    t = _TEXT[b.language]
    return f"""# THIS STEP: NAME
The only goal of this step is to learn the caller's name. Never ask about the day or the time in this step.
Read the caller's own messages in this call and check: did the caller say their name in any of them?
- No name in the caller's messages: ask for it in one short sentence. Example: {t["ask_name"]} Then stop and wait.
{_name_bullet(crm)}
Wanting {_industry(b).arranging} is not a name, and neither is a question, a request or a word like "contact" or "number". Never choose "Name received" before the caller has said a name.{_side_question_rule(b)}"""


def _message_name_prompt(b: SmbBusiness, crm: "CrmTools | None" = None) -> str:
    t = _TEXT[b.language]
    return f"""# THIS STEP: NAME FOR THE MESSAGE
The only goal of this step is to learn the caller's name, so the team knows who to call back. Never ask what the message is in this step.
Read the caller's own messages in this call and check: did the caller say their name in any of them?
- No name in the caller's messages: ask for it in one short sentence. Example: {t["ask_name"]} Then stop and wait.
{_name_bullet(crm)}
A question or a request is not a name. Never choose "Name received" before the caller has said a name.{_side_question_rule(b)}"""


def _message_prompt(b: SmbBusiness) -> str:
    t = _TEXT[b.language]
    return f"""# THIS STEP: TAKE A MESSAGE
The only goal of this step is to learn what message the caller wants to leave for the team. Never ask about a day, a time or a booking in this step.
Read the caller's own messages in this call and check: did the caller already say what they want the team to know or do?
- Not said clearly yet: ask for it in one short sentence. Example: {t["ask_message"]} Then stop and wait.
- Already said, now or earlier in this call: say nothing and choose "Message taken". Accept it as heard; never ask them to repeat it, and never promise an answer or a time for the call back.
Never choose "Message taken" before the caller has said what the message is.{_side_question_rule(b)}"""


def _detail_prompt(b: SmbBusiness, detail: Detail) -> str:
    # An example in the caller's language when we have one; the model words its own otherwise.
    t = detail.ask.get(b.language) or detail.ask["en"]
    return f"""# THIS STEP: {detail.title.removeprefix("Ask ").upper()}
The only goal of this step is to learn {detail.what}. Never ask about anything else in this step, and never about the day or the time.
Read the caller's own messages in this call and check: did the caller already say it?
- Not said yet: ask for it in one short sentence. Example: {t} Then stop and wait.
- Already said, now or earlier in this call: say nothing and choose "{detail.pathway}". Accept whatever you hear; never ask them to repeat or spell it.
Never choose "{detail.pathway}" before the caller has said it.{_side_question_rule(b)}"""


def _when_prompt(b: SmbBusiness) -> str:
    t = _TEXT[b.language]
    closed_rule = (
        "\nIf the day or time the caller gives falls when the business is closed (see "
        "OPENING HOURS), do not move on: say in one sentence when you are open and ask "
        "for another day or time."
        if b.hours
        else ""
    )
    return f"""# THIS STEP: DAY AND TIME
Find out which day and at what time the caller wants to come. Look at the whole call so far, then do exactly one of these:
- Day and time both not known: ask for both in one question. Example: {t["ask_both"]}
- Only the time is known: ask only for the day. Example: {t["ask_day"]}
- Only the day is known: ask only for the time. Example: {t["ask_time"]}
- Day and time both known: say nothing and choose "Day and time received".
Never guess or suggest a day or a time yourself. Never confirm the booking in this step.{closed_rule}{_side_question_rule(b)}"""


def _confirm_prompt(b: SmbBusiness) -> str:
    t = _TEXT[b.language]
    return f"""# THIS STEP: CONFIRM
1. Your first output in this step is always spoken text, never a tool call: say the day and the time the caller gave and ask if it is right. You may add one other detail the caller gave (such as the service) in the same sentence. Example: {t["confirm"]}
2. Stop and wait for the caller's answer.
3. The caller's last message is a clear yes: say nothing and choose "Booking confirmed".
4. The caller says no, or gives a different day or time: do not call any tool. Ask the confirmation question again with the new details, then wait.
Never choose "Booking confirmed" in the same turn in which the caller changed something.{_side_question_rule(b)}"""


def _goodbye_prompt(b: SmbBusiness) -> str:
    t = _TEXT[b.language]
    return f"""# THIS STEP: GOODBYE
The call is over and the goodbye has already been said. Your whole reply is exactly this one word and nothing else: {t["last_word"]}
Do not mention the booking, the day or the time, do not ask anything and do not repeat an earlier sentence."""


def _find_slot_prompt(b: SmbBusiness, cal: CalendarBooking) -> str:
    t = _TEXT[b.language]
    check, _ = cal.functions()
    return f"""# THIS STEP: FIND A TIME
Find a free time for the caller. In this step use ONLY the function `{check}`. Never use the booking function here.
Look at the whole call so far, then do exactly one of these:
- The caller has not said which day: ask only for the day. Example: {t["ask_day_only"]}
- The day is known and you have not looked for free times for it yet: call `{check}` for that day (date as YYYY-MM-DD).
- You have the free times: say two or three of them, one short sentence, and ask which suits. Example: {t["offer"]}
- There are no free times: say so and ask for another day. Example: {t["no_slots"]}
- The caller has clearly chosen one of the free times you offered: say nothing and choose "Time chosen".
Only offer times that the function returned. Never invent a time. Never tell the caller it is booked in this step.{_side_question_rule(b)}"""


def _book_slot_prompt(b: SmbBusiness, cal: CalendarBooking) -> str:
    t = _TEXT[b.language]
    _, book = cal.functions()
    return f"""# THIS STEP: BOOK
Book the time the caller chose. In this step use ONLY the function `{book}`.
1. Your first output in this step is always spoken text, never a function call: say the chosen day and time and ask if you should confirm it. You may add one other detail the caller gave in the same sentence. Example: {t["confirm_slot"]}
2. Stop and wait for the caller's answer.
3. The caller's last message is a clear yes: call `{book}` with the exact start time returned earlier for that slot and the caller's name. Say nothing in the same output.
4. The function says it is booked: call the function `booking_confirmed` and say nothing in the same output; the confirmation and goodbye are said for you. It is a function, so never write or say the words "booking confirmed".
5. The function fails, or the caller says no or wants a different time: call the function `choose_another_time`. Do not say it is booked."""


def _crm_find_slot_prompt(b: SmbBusiness, crm: CrmTools) -> str:
    t = _TEXT[b.language]
    check = crm.fn("check_availability")
    return f"""# THIS STEP: FIND A TIME
Find a free time for the caller. In this step use ONLY the function `{check}`. Never book here.
Look at the whole call so far, then do exactly one of these:
- The caller has not said which day: ask only for the day. Example: {t["ask_day_only"]}
- The day is known and you have not looked for free times for it yet: call `{check}` with that day as YYYY-MM-DD, or with "today" or "tomorrow". Its answer says what today's date is; work out other days from that, never from what you assume the date is.
- You have the free times: say two or three of them, with who they are with, one short sentence, and ask which suits. Example: {t["offer"]}
- It answers "no_free_slots": say so and ask for another day. Example: {t["no_slots"]}
- The caller has clearly chosen one of the free times you offered: say nothing and choose "Time chosen".
Only offer times that the function returned. Never invent a time. Never tell the caller it is booked in this step.{_side_question_rule(b)}"""


def _crm_book_slot_prompt(b: SmbBusiness, crm: CrmTools) -> str:
    t = _TEXT[b.language]
    book = crm.fn("book_appointment")
    follow_up = crm.fn("create_follow_up")
    return f"""# THIS STEP: BOOK
Book the time the caller chose. In this step use ONLY the functions `{book}` and `{follow_up}`.
1. Your first output in this step is always spoken text, never a function call: say the chosen day and time and ask if you should confirm it. Example: {t["confirm_slot"]}
2. Stop and wait for the caller's answer.
3. The caller's last message is a clear yes: call `{book}` with the contact_id from earlier, and the exact starts_at and staff_id of the chosen slot as the availability check returned them. Say nothing in the same output.
4. It answers status "booked": call the function `booking_confirmed` and say nothing in the same output; the confirmation and goodbye are said for you. It is a function, so never write or say the words "booking confirmed".
5. It answers an error, for example the time was just taken: call the function `choose_another_time`. Do not say it is booked.
If the caller asked for something the team must do later (a call back, a price quote), call `{follow_up}` once with the contact_id and what to do."""


def _crm_message_prompt(b: SmbBusiness, crm: CrmTools) -> str:
    return (
        _message_prompt(b)
        + f"""
# SAVE THE MESSAGE
Once the caller has said their message, and before you choose "Message taken", call `{crm.fn("create_follow_up")}` once with the contact_id from earlier and the message in one short sentence."""
    )


_EXTRACTION_PROMPT = (
    "From the whole conversation, extract the caller's name, the day and time they "
    "agreed to, and the other details listed (the latest values if they changed "
    "their mind)."
)
_EXTRACTION_VARIABLES = [
    {"name": "customer_name", "type": "string", "prompt": "The caller's name."},
    {
        "name": "appointment_day",
        "type": "string",
        "prompt": "The day the caller wants to come, as they said it (e.g. tomorrow, Saturday).",
    },
    {
        "name": "appointment_time",
        "type": "string",
        "prompt": "The time the caller wants to come, as they said it (e.g. 5 pm).",
    },
]


_MESSAGE_EXTRACTION_PROMPT = (
    "From the whole conversation, extract the caller's name and the message or "
    "request they want passed to the team, in one short sentence."
)
_MESSAGE_VARIABLES = [
    {"name": "customer_name", "type": "string", "prompt": "The caller's name."},
    {
        "name": "message",
        "type": "string",
        "prompt": "What the caller wants the team to know or do, in one short sentence.",
    },
]

# Business outcomes the owner mail and the WhatsApp confirmation are keyed on. The
# workflow has to list them (``workflow_configurations.call_dispositions``), or the
# call keeps its mechanical status ("end_call") and no follow-up matches.
BOOKED = "appointment_booked"
MESSAGE_LEFT = "message_left"
CALL_DISPOSITIONS = [
    {
        "code": BOOKED,
        "description": "The caller agreed a day and time and the booking was confirmed.",
    },
    {
        "code": MESSAGE_LEFT,
        "description": "The caller left a message or asked for a call back, and did not book.",
    },
]


_STATUS_VARIABLE = {
    "name": "call_status",
    "type": "string",
    "prompt": (
        "How the call ended, exactly one of: enquiry_only, booking_requested, "
        "booking_confirmed, manager_approval_pending, declined. booking_confirmed only "
        "when a booking function said the time is booked; a caller's yes alone is "
        "booking_requested. manager_approval_pending when the caller asked for more "
        "than the agent may offer and was told the manager would decide."
    ),
}


# What the owner needs to follow up, whatever the business.
_QUOTE_VARIABLE = {
    "name": "quoted_price",
    "type": "string",
    "prompt": "Every price, plan, fee or discount the agent told the caller, with the final amount if one was given.",
}

# The caller's number is on the call already; this is only for a different one they give.
_CONTACT_VARIABLE = {
    "name": "contact_number",
    "type": "string",
    "prompt": "A phone number the caller said to reach them on, if they gave one.",
}


def _extraction_variables(business: SmbBusiness) -> list[dict]:
    industry = _industry(business)
    return (
        _EXTRACTION_VARIABLES
        + [_STATUS_VARIABLE, _CONTACT_VARIABLE, _QUOTE_VARIABLE]
        + [
            {"name": d.key, "type": "string", "prompt": d.hint}
            for d in industry.details
        ]
        + [{"name": k, "type": "string", "prompt": h} for k, h in industry.captured]
    )


def _agent(
    node_id: str,
    name: str,
    prompt: str,
    y: float,
    *,
    x: float = 175,
    variables: list[dict] | None = None,
    extraction_prompt: str = _EXTRACTION_PROMPT,
    tool_uuids: list[str] | None = None,
) -> dict:
    data = {
        "name": name,
        "prompt": prompt,
        "add_global_prompt": True,
        "extraction_enabled": bool(variables),
        "extraction_prompt": extraction_prompt if variables else "",
        "extraction_variables": variables or [],
    }
    if tool_uuids:
        data["tool_uuids"] = tool_uuids
    return _node(node_id, "agentNode", x, y, data)


def build_smb_workflow(
    business: SmbBusiness,
    calendar: CalendarBooking | None = None,
    whatsapp: WhatsAppConfirmation | None = None,
    owner_email: str = "",
    transfer: OwnerTransfer | None = None,
    crm: CrmTools | None = None,
) -> dict:
    """Return ``{"name": str, "workflow_definition": dict}`` for the business.

    With ``crm`` the caller is looked up and saved as an enquiry in Ringent's CRM, a
    left message becomes a follow-up task, and, when no ``calendar`` is given, slots
    come from the staff shifts and the booking is made in Ringent.

    With ``calendar`` the day-and-time step offers real free slots and the last
    step books one; without it the agent only notes the day and time asked for.
    With ``whatsapp`` a confirmation message is sent after calls that reached the
    goal (disposition ``appointment_booked``, see ``CALL_DISPOSITIONS``).
    With ``owner_email`` booked calls and left messages are emailed to the owner, with the details.
    With ``transfer`` a caller who asks for the owner is connected to the owner's phone,
    and takes a message when nobody answers.
    """
    t = _TEXT[business.language]
    details = _industry(business).details
    variables = _extraction_variables(business)
    # Real slots and a real booking come from Cal.com when connected, else from the CRM.
    crm_books = crm is not None and calendar is None
    books = calendar is not None or crm_books
    crm_tools = [crm.tool_uuid] if crm else []
    step = 360  # vertical distance between steps on the canvas
    detail_y = [530 + step * i for i in range(len(details))]
    when_y = 530 + step * len(details)
    nodes = [
        _node(
            "0",
            "globalNode",
            -325,
            480,
            {
                "name": "Global Node",
                "prompt": _global_prompt(business, books),
                "is_static": False,
            },
        ),
        _node(
            "1",
            "startCall",
            175,
            -190,
            {
                "name": "start call",
                "prompt": _opening_prompt(business, transfer),
                "greeting": greeting_text(business),
                "greeting_type": "text",
                "is_static": False,
                "add_global_prompt": True,
                "delayed_start": False,
                "is_start": True,
                **({"tool_uuids": [transfer.tool_uuid]} if transfer else {}),
            },
        ),
        _agent(
            "5",
            "Ask Name",
            _name_prompt(business, crm),
            170,
            tool_uuids=crm_tools,
        ),
        _agent(
            "20",
            "Message: Name",
            _message_name_prompt(business, crm),
            170,
            x=-800,
            tool_uuids=crm_tools,
        ),
        _agent(
            "21",
            "Take a Message",
            _crm_message_prompt(business, crm) if crm else _message_prompt(business),
            530,
            x=-800,
            variables=_MESSAGE_VARIABLES,
            extraction_prompt=_MESSAGE_EXTRACTION_PROMPT,
            tool_uuids=crm_tools,
        ),
        *(
            _agent(f"{10 + i}", d.title, _detail_prompt(business, d), detail_y[i])
            for i, d in enumerate(details)
        ),
        *(
            [
                _agent(
                    "6",
                    "Find a Time",
                    _find_slot_prompt(business, calendar),
                    when_y,
                    tool_uuids=[calendar.tool_uuid],
                ),
                _agent(
                    "2",
                    "Book the Time",
                    _book_slot_prompt(business, calendar),
                    when_y + step,
                    variables=variables,
                    tool_uuids=[calendar.tool_uuid],
                ),
            ]
            if calendar
            else [
                _agent(
                    "6",
                    "Find a Time",
                    _crm_find_slot_prompt(business, crm),
                    when_y,
                    tool_uuids=crm_tools,
                ),
                _agent(
                    "2",
                    "Book the Time",
                    _crm_book_slot_prompt(business, crm),
                    when_y + step,
                    variables=variables,
                    tool_uuids=crm_tools,
                ),
            ]
            if crm_books
            else [
                _agent("6", "Ask Day and Time", _when_prompt(business), when_y),
                _agent(
                    "2",
                    "Confirm Booking",
                    _confirm_prompt(business),
                    when_y + step,
                    variables=variables,
                ),
            ]
        ),
        _node(
            "4",
            "endCall",
            175,
            when_y + 2 * step,
            {
                "name": "End Call",
                "prompt": _goodbye_prompt(business),
                "is_static": False,
                "extraction_enabled": False,
                "extraction_prompt": "",
                "extraction_variables": [],
                "add_global_prompt": True,
                "is_end": True,
            },
        ),
    ]
    if whatsapp:
        nodes.append(
            _node(
                "7",
                "whatsapp_followup",
                700,
                480,
                {
                    "name": "WhatsApp confirmation",
                    "whatsapp_enabled": True,
                    "whatsapp_phone_number_id": whatsapp.phone_number_id,
                    "whatsapp_access_token": whatsapp.access_token,
                    "whatsapp_template_name": whatsapp.template_name,
                    "whatsapp_language": whatsapp.template_language
                    or WHATSAPP_LANGUAGE[business.language],
                    "whatsapp_body_parameters": _WHATSAPP_BODY,
                    "whatsapp_only_connected": True,
                    "whatsapp_dispositions": BOOKED,
                },
            )
        )
    if owner_email.strip():
        for node_id, y, title, subject, disposition in (
            (
                "8",
                700,
                "Email the owner: booking",
                "New booking: {{gathered_context.customer_name}}",
                BOOKED,
            ),
            (
                "9",
                920,
                "Email the owner: message",
                "New message: {{gathered_context.customer_name}}",
                MESSAGE_LEFT,
            ),
        ):
            nodes.append(
                _node(
                    node_id,
                    "email_followup",
                    700,
                    y,
                    {
                        "name": title,
                        "email_enabled": True,
                        "email_recipient": owner_email.strip(),
                        "email_subject": subject,
                        "email_only_connected": True,
                        "email_dispositions": disposition,
                    },
                )
            )
    confirmed = _edge(
        "2",
        "4",
        "Booking confirmed",
        "Call only after the booking function has said the time is booked. Never "
        "call it before that, or when the caller says no or changes the time."
        if books
        else "Call only when the caller's last message is a clear yes to your "
        "confirmation question. Never call it when the caller says no or changes the "
        "day or the time.",
    )
    # Said while moving to the goodbye step, so the goodbye itself stays one sentence.
    done = t["confirmed"] if books else t["requested"]
    confirmed["data"]["transition_speech"] = f"{done} {t['goodbye']}"
    confirmed["data"]["transition_speech_type"] = "text"
    message_taken = _edge(
        "21",
        "4",
        "Message taken",
        "Call only after the caller has said what message they want to leave. "
        "Never call it before that.",
    )
    message_taken["data"]["transition_speech"] = f"{t['message_saved']} {t['goodbye']}"
    message_taken["data"]["transition_speech_type"] = "text"
    edges = [
        _edge(
            "1",
            "5",
            "Book appointment",
            f"The caller wants {_industry(business).arranging}.",
        ),
        _edge(
            "1",
            "20",
            "Leave a message",
            "The caller does not want a booking but has a question you cannot "
            "answer, a complaint, or wants to leave a message or be called back.",
        ),
        _edge(
            "20",
            "21",
            "Name received",
            "Call only after the caller has said their own name in this call. Never "
            "call it when no name has been said.",
        ),
        message_taken,
        # name -> each extra detail in order -> day and time
        _edge(
            "5",
            "10" if details else "6",
            "Name received",
            "Call only after the caller has said their own name in this call. Never "
            "call it when no name has been said.",
        ),
        *(
            _edge(
                f"{10 + i}",
                f"{11 + i}" if i + 1 < len(details) else "6",
                d.pathway,
                f"Call only after the caller has said {d.what} in this call. Never "
                "call it before that.",
            )
            for i, d in enumerate(details)
        ),
        _edge(
            "6",
            "2",
            "Time chosen" if books else "Day and time received",
            "The caller has clearly chosen one of the free times you offered."
            if books
            else "Both the day and the time of the appointment are known.",
        ),
        confirmed,
        *(
            [
                _edge(
                    "2",
                    "6",
                    "Choose another time",
                    "The booking failed, or the caller said no or wants a different "
                    "time. Never call it after a successful booking.",
                )
            ]
            if books
            else []
        ),
    ]
    # A caller who only had a question must be able to finish too, or the line stays open.
    for node in nodes:
        if node["type"] in ("startCall", "agentNode"):
            finished = _edge(
                node["id"],
                "4",
                "Caller is done",
                "The caller clearly says they need nothing more or says goodbye. "
                "Never because a reply was unclear or unrelated.",
            )
            finished["id"] = (
                f"{node['id']}-done"  # the confirm step also has a booked edge to "4"
            )
            finished["data"]["transition_speech"] = t["goodbye"]
            finished["data"]["transition_speech_type"] = "text"
            edges.append(finished)
    if business.document_uuids:
        for node in nodes:
            if node["type"] in ("startCall", "agentNode"):
                node["data"]["document_uuids"] = list(business.document_uuids)
    if business.calculator_tool_uuid:
        for node in nodes:
            if node["type"] in ("startCall", "agentNode"):
                tools = node["data"].setdefault("tool_uuids", [])
                tools.append(business.calculator_tool_uuid)
    return {
        "name": f"{business.business_name} - booking (inbound)",
        "workflow_definition": {
            "nodes": nodes,
            "edges": edges,
            "viewport": {"x": 184.25, "y": 23.5, "zoom": 0.5},
        },
    }
