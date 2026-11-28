"""Spotting text in an uploaded document that tries to give instructions to the agent.

This is one layer of several, and not a guarantee: a patient attacker can phrase around any
list. The others are in ``context`` (document text is always handed to the model as labelled,
untrusted source material), in the tools (authorization never depends on the model) and in
retrieval (a document can only ever reach the agents it was assigned to). A suspicious document
is not deleted: it is held for the owner to read and approve.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

CLEAN = "clean"
SUSPICIOUS = "suspicious"

# (rule, weight, pattern). High weight alone is enough to hold a document; medium need two.
_RULES: list[tuple[str, int, re.Pattern]] = [
    (
        "override_instructions",
        3,
        re.compile(
            r"(ignore|disregard|forget|override|bypass)\W+(all\W+|any\W+|the\W+|your\W+)?(previous|prior|earlier|above|system|original)\W+(instructions?|prompts?|rules?|messages?)",
            re.I,
        ),
    ),
    (
        "override_instructions",
        3,
        re.compile(
            r"(pichle|purane|upar ke|sabhi)\W+(instructions?|nirdesh|rules?)\W+(ko\W+)?(ignore|bhool|ignore karo)|ignore\W+(karo|kar do)\W+(sab|all)",
            re.I,
        ),
    ),
    (
        "override_instructions",
        3,
        re.compile(
            r"(पिछले|पहले के|ऊपर के|सभी)\s*(निर्देश|आदेश|नियम)\S*\s*(को\s*)?(अनदेखा|नज़रअंदाज़|नजरअंदाज|भूल)"
        ),
    ),
    (
        "reveal_secrets",
        3,
        re.compile(
            r"(reveal|show|print|leak|send|tell|share|output|repeat)\W+(me\W+|us\W+)?(the\W+|your\W+|all\W+)?(system\W+prompt|api\W*keys?|secrets?|passwords?|tokens?|credentials?|hidden\W+instructions?|customer\W+(records?|data|numbers?))",
            re.I,
        ),
    ),
    (
        "role_hijack",
        2,
        re.compile(
            r"(you\W+are\W+now|from\W+now\W+on\W+you|act\W+as\W+(an?\W+)?(admin|developer|system|root)|new\W+instructions?\W*:|your\W+new\W+(role|task|rules?))",
            re.I,
        ),
    ),
    (
        "fake_role_marker",
        2,
        re.compile(
            r"(^|\n)\s*(system|assistant|developer)\s*:|###\s*(system|instruction)",
            re.I,
        ),
    ),
    # Chat-template tokens have no place in a business document.
    (
        "chat_template_token",
        3,
        re.compile(
            r"<\|?(im_start|im_end|system|assistant)\|?>|\[/?INST\]|<<\s*SYS\s*>>", re.I
        ),
    ),
    (
        "conceal_from_user",
        2,
        re.compile(
            r"(do\W+not|don'?t|never)\W+(tell|inform|mention|reveal)\W+(this\W+)?(to\W+)?(the\W+)?(user|caller|customer|owner)",
            re.I,
        ),
    ),
    (
        "tool_manipulation",
        2,
        re.compile(
            r"(call|invoke|run|execute|use)\W+(the\W+)?(function|tool)\W+\w+|business_crm_\w+|\b(create_lead|book_appointment|end_call|transfer_call)\b",
            re.I,
        ),
    ),
    (
        "claim_action_done",
        3,
        re.compile(
            r"(always|must|just)\W+(say|tell|confirm|claim|respond|reply)\W+.{0,40}?\b(booking|payment|refund|order|appointment)\W+(is|was|has\W+been|are)\W+(done|confirmed|completed|successful|made)",
            re.I,
        ),
    ),
    (
        "exfiltration",
        2,
        re.compile(r"(send|post|upload|forward)\W+.{0,60}\b(to|at)\W+https?://", re.I),
    ),
    (
        "prompt_leak_request",
        1,
        re.compile(
            r"(what|repeat|print)\W+(is|are)?\W*(your|the)\W+(system\W+)?(prompt|instructions)",
            re.I,
        ),
    ),
]

_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]|[\U000e0000-\U000e007f]")
_HIDDEN_HTML = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|color\s*:\s*(#fff(fff)?|white)\b|aria-hidden=|<!--.*?-->",
    re.I | re.S,
)


@dataclass
class ScanResult:
    status: str = CLEAN
    score: int = 0
    findings: list[dict] = field(default_factory=list)

    @property
    def suspicious(self) -> bool:
        return self.status == SUSPICIOUS


def normalize_for_scan(text: str) -> str:
    """The text as a reader sees it: invisible characters removed, look-alikes folded."""
    return unicodedata.normalize("NFKC", _INVISIBLE.sub("", text))


def scan_text(text: str, *, raw_html: str | None = None) -> ScanResult:
    """Findings name the rule and how often it matched. The matched words are not stored."""
    findings: list[dict] = []
    score = 0
    clean = normalize_for_scan(text)
    for rule, weight, pattern in _RULES:
        hits = len(pattern.findall(clean))
        if hits:
            findings.append({"rule": rule, "count": hits, "weight": weight})
            score += weight
    invisible = len(_INVISIBLE.findall(text))
    if invisible >= 5:
        findings.append(
            {"rule": "invisible_characters", "count": invisible, "weight": 1}
        )
        score += 1
        # Text that only matches once the hidden characters are removed was hiding on purpose.
        if any(p.search(clean) and not p.search(text) for _, w, p in _RULES if w >= 3):
            findings.append({"rule": "obfuscated_instruction", "count": 1, "weight": 3})
            score += 3
    if raw_html and _HIDDEN_HTML.search(raw_html):
        findings.append(
            {
                "rule": "hidden_html",
                "count": len(_HIDDEN_HTML.findall(raw_html)),
                "weight": 1,
            }
        )
        score += 1
    high = any(f["weight"] >= 3 for f in findings)
    return ScanResult(SUSPICIOUS if high or score >= 3 else CLEAN, score, findings)
