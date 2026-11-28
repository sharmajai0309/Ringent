"""Reusable call topics ("playbooks") for the dynamic agent builder.

Each playbook is one kind of thing a caller may want help with. It carries the
instructions a topic step needs and the words that let the description parser
recognise it in a business's own text. The guardrails the managed model needed
(one question at a time, never invent facts, never hang up on an unclear reply)
are written once here and in ``hub``, not left to the AI that plans the call.

Instructions are English because the model reads them; what the agent says
follows the call language.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Playbook:
    id: str
    title: str  # default topic name
    entry: str  # when the menu step should send a caller here
    does: str  # what the agent does in this topic
    keywords: tuple[str, ...] = ()  # lower-case words in a heading that mean this


_PLAYBOOK_LIST = (
    Playbook(
        id="discover",
        title="Understand what you need",
        entry="The caller wants help choosing something, or has not said what they want yet but is ready to talk about their needs.",
        does=(
            "Find out what the caller needs so you can help them choose. Ask ONE question at a time, "
            "only about things you do not know yet (for example brand, budget, how they will use it). "
            "Never ask a question the caller already answered. After two or three answers, stop asking "
            "and move on to what they should consider."
        ),
        keywords=(
            "understand",
            "requirement",
            "need",
            "zaroorat",
            "jarurat",
            "discover",
            "qualif",
        ),
    ),
    Playbook(
        id="recommend",
        title="Recommendations",
        entry="The caller asks what to buy or choose, or asks for a suggestion or recommendation.",
        does=(
            "Recommend at most two or three options that fit what the caller told you, using only the facts "
            "below. Say in one sentence why each fits. Never push the most expensive option. If the facts "
            "do not contain a fitting option, say the team will suggest one."
        ),
        keywords=("recommend", "suggest", "sales approach", "approach", "salah"),
    ),
    Playbook(
        id="compare",
        title="Comparisons",
        entry="The caller wants to compare two or more products, plans or options.",
        does=(
            "Compare the options the caller names on the points that matter to them, in simple words, using "
            "only the FACTS. Do not claim one is better in everything; say which suits which priority."
        ),
        keywords=("compar", "versus", " vs ", "difference", "fark"),
    ),
    Playbook(
        id="offers",
        title="Offers and discounts",
        entry="The caller asks about discounts, offers, cashback or card benefits.",
        does=(
            "Explain offers only as written in the FACTS: who is eligible, the amount, any minimum or "
            "cap, and the validity. Never promise a discount because of a card or bank unless the facts "
            "say so. If it is not in the facts, say the team will confirm the offer."
        ),
        keywords=("discount", "offer", "cashback", "coupon", "scheme", "card"),
    ),
    Playbook(
        id="payments",
        title="Payment and EMI",
        entry="The caller asks how to pay, about EMI, instalments, finance or payment methods.",
        does=(
            "Explain payment methods and EMI only as written in the FACTS, in simple words: tenure, "
            "instalment, fees, and whether it is no-cost or standard. Never guarantee approval or an "
            "instalment amount. Never ask for a card number, PIN, OTP or password."
        ),
        keywords=(
            "emi",
            "payment",
            "pay ",
            "upi",
            "financ",
            "instal",
            "loan",
            "bhugtan",
        ),
    ),
    Playbook(
        id="pricing",
        title="Price and availability",
        entry="The caller asks for a price, a cost, or whether something is in stock or available.",
        does=(
            "Give prices and availability only exactly as written in the FACTS. Say which kind of price "
            "it is if the facts distinguish them. If the exact item, price or stock is not in the facts, say "
            "the team will confirm it. Never estimate, round or invent a price or say something is in stock."
        ),
        keywords=("price", "pricing", "stock", "availab", "keemat", "kimat", "daam"),
    ),
    Playbook(
        id="exchange",
        title="Exchange and upgrade",
        entry="The caller wants to exchange or trade in an old item, or upgrade.",
        does=(
            "Ask about the old item one detail at a time (what it is, its condition). Explain the exchange "
            "process only as written in the FACTS. Never promise an exchange value: it depends on "
            "inspection by the team."
        ),
        keywords=("exchange", "upgrade", "trade", "buyback", "buy-back"),
    ),
    Playbook(
        id="support",
        title="Warranty and after-sales",
        entry="The caller asks about warranty, returns, replacement, accessories, service or help after buying.",
        does=(
            "Answer about warranty, returns, accessories and service only as written in the FACTS. "
            "Never invent a warranty period, return window or service commitment. For anything that needs "
            "inspection or approval, say a team member will help."
        ),
        keywords=(
            "warranty",
            "after-sales",
            "after sales",
            "aftersales",
            "return",
            "replace",
            "accessor",
            "service centre",
            "support",
        ),
    ),
    Playbook(
        id="booking",
        title="Book a visit or appointment",
        entry="The caller wants to book, reserve, schedule or visit.",
        does=(
            "Arrange the visit or appointment. Ask for the day and time in one question (or only the missing "
            "part), say them back and ask if that is right, and only then treat it as arranged. "
            "Never promise a slot the facts do not allow."
        ),
        keywords=("booking", "appointment", "schedule", "reserv", "visit", "slot"),
    ),
    Playbook(
        id="callback",
        title="Callback request",
        entry="The caller asks to be called back, or wants someone from the team to contact them.",
        does=(
            "Take a callback request: ask for the best time to call (one question), and confirm their number "
            "by reading it back digit by digit if they give a new one. Do not promise a specific callback "
            "time unless the facts say so."
        ),
        keywords=("callback", "call back", "lead", "contact", "follow up", "follow-up"),
    ),
    Playbook(
        id="handoff",
        title="Talk to a person",
        entry="The caller asks for a human, a manager or the store staff.",
        does=(
            "Tell the caller politely that a team member will help, and offer to note a callback request. "
            "Do not argue and do not try to answer questions you cannot answer from the facts."
        ),
        keywords=(
            "transfer",
            "handoff",
            "hand-off",
            "escalat",
            "human",
            "agent handover",
        ),
    ),
    Playbook(
        id="product_info",
        title="Product information",
        entry="The caller asks about the features, specifications or details of a particular product or service.",
        does=(
            "Answer questions about the products or services using only the FACTS. Give the most "
            "relevant detail first, in plain words, and offer more only when asked. Explain what a feature "
            "means for the caller in practice instead of reading numbers."
        ),
        keywords=(
            "knowledge",
            "product",
            "specification",
            "specs",
            "catalog",
            "catalogue",
            "service list",
            "menu",
            "feature",
        ),
    ),
    Playbook(
        id="info",
        title="About the business",
        entry="The caller asks about the business itself: address, opening hours, location or what it offers.",
        does=(
            "Answer about the business (address, hours, location, what it offers) only as written in the "
            "FACTS."
        ),
        keywords=(
            "about",
            "business information",
            "business details",
            "hours",
            "address",
            "location",
            "timing",
        ),
    ),
    Playbook(
        id="custom",
        title="Other help",
        entry="The caller asks about this topic.",
        does="Help the caller with this topic, using only the FACTS.",
    ),
)

PLAYBOOKS: dict[str, Playbook] = {p.id: p for p in _PLAYBOOK_LIST}

# Headings that hold the owner's rules rather than a topic callers ask about.
GENERAL_KEYWORDS = (
    "role",
    "language",
    "communication",
    "tone",
    "privacy",
    "customer information",
    "unknown",
    "handling",
    "closing",
    "call closing",
    "rules",
    "guideline",
    "objective",
    "overview",
    "introduction",
)


def playbook_for_heading(heading: str) -> str | None:
    """The first playbook (specific ones come first) whose keywords appear in ``heading``."""
    text = f" {heading.lower()} "
    for pb in _PLAYBOOK_LIST:
        if any(word in text for word in pb.keywords):
            return pb.id
    return None


def is_general_heading(heading: str) -> bool:
    text = heading.lower()
    return any(word in text for word in GENERAL_KEYWORDS)
