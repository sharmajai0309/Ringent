"""Unit economics for Ringent voice pricing. Read-only model: changes no price.

All money is integer paise or Decimal paise; nothing here touches billing code.
Every input carries a status: OBSERVED (our own recorded calls, small sample),
PUBLIC_REFERENCE (provider public price), ESTIMATED or OWNER (owner policy).
Run: python scripts/finance/unit_economics.py
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

GST = D("1.18")  # OWNER: prices include 18% GST
FEE = D(
    "0.025"
)  # OWNER assumption, UNVERIFIED: Razorpay fee as a share of the gross payment
FEE_STRESS = D("0.0295")  # 2.5% + 18% GST on the fee, if no input credit
PRICE_MANAGED, PRICE_BYOK = 600, 200  # OWNER, paise per minute, GST included
BONUS_TIERS = [
    (50000, 0),
    (100000, 5),
    (250000, 10),
    (500000, 15),
    (1000000, 20),
]  # OWNER

# Measured on 25 managed voice calls of 30 s or more (2,440 s), local data, paise per call-minute.
LLM_PM, STT_PM, TTS_PM = (
    D("9.9"),
    D("64.3"),
    D("133.6"),
)  # OBSERVED; rates are PUBLIC_REFERENCE
AI_PM = LLM_PM + STT_PM + TTS_PM
PULSE_SEC, PULSE_PAISE = (
    30,
    D("19.95"),
)  # OBSERVED: 6 Plivo TotalCost callbacks fit this exactly
GREETING_TTS = D(
    30
)  # ESTIMATED: ~100 characters at 0.3 paise/char, billed even if caller hangs up
TTS_PER_SEC = TTS_PM / 60
OTHER_PER_SEC = (LLM_PM + STT_PM) / 60

PHONE_AVG_PM = D(49)  # OBSERVED/ESTIMATED: Plivo at a ~65 s average call, 30 s pulses
CHARS_PER_MIN = TTS_PM / D("0.3")  # OBSERVED: characters spoken per call-minute (445)
LLM_RATIO_SARVAM_105B = D(
    "0.595"
)  # ESTIMATED: Sarvam 105B list price / DeepSeek list price (input and output both ~0.6); cache ignored
STACKS = {  # (llm, stt, tts) paise per call-minute. Prices PUBLIC_REFERENCE, read 2026-11-04 from each vendor's pricing page.
    "A. today: Deepgram + Sarvam Bulbul v3 + DeepSeek": (LLM_PM, STT_PM, TTS_PM),
    "B. Sarvam STT (Rs 0.49/min) instead of Deepgram": (LLM_PM, D(49), TTS_PM),
    "C. B + Bulbul v4 Flash at regular Rs 2.00/1k chars": (
        LLM_PM,
        D(49),
        CHARS_PER_MIN * D("0.2"),
    ),
    "D. B + v4 Flash at promo Rs 1.00/1k (ends 12 Nov)": (
        LLM_PM,
        D(49),
        CHARS_PER_MIN * D("0.1"),
    ),
    "E. C + Sarvam 105B instead of DeepSeek": (
        LLM_PM * LLM_RATIO_SARVAM_105B,
        D(49),
        CHARS_PER_MIN * D("0.2"),
    ),
    "F. Soniox STT ($0.12/h) + Bulbul v3": (LLM_PM, D("16.8"), TTS_PM),
    "G. Soniox STT + Bulbul v4 Flash regular": (
        LLM_PM,
        D("16.8"),
        CHARS_PER_MIN * D("0.2"),
    ),
    "H. G + Sarvam 105B instead of DeepSeek": (
        LLM_PM * LLM_RATIO_SARVAM_105B,
        D("16.8"),
        CHARS_PER_MIN * D("0.2"),
    ),
}

COST_SCENARIOS = {  # paise per answered minute
    "owner 275": D(275),
    "measured": AI_PM
    + D(49),  # 49 = Plivo cost per minute at a ~65 s average call with 30 s pulses
    "stress": AI_PM * D("1.3")
    + D(80),  # AI +30% (FX, price, retries), phone +100% (pulse unknown)
}


def bonus_minor(amount: int) -> int:
    pct = 0
    for floor, p in BONUS_TIERS:
        if amount >= floor:
            pct = p
    return amount * pct // 100


def net_revenue(gross: D, fee: D = FEE) -> D:
    """What Ringent keeps of a gross GST-inclusive payment: ex-GST amount minus gateway fee."""
    return gross / GST - gross * fee


def margin(net: D, cost: D) -> D:
    return (net - cost) / net * 100


def pack(amount: int, cost_pm: D, fee: D = FEE):
    credit = amount + bonus_minor(amount)
    minutes = D(credit) / PRICE_MANAGED
    net = net_revenue(D(amount), fee)
    cost = minutes * cost_pm
    return credit, minutes, net, cost, margin(net, cost)


def plan(price: int, minutes: int, cost_pm: D, fee: D = FEE):
    net = net_revenue(D(price), fee)
    cost = D(minutes) * cost_pm
    return net, cost, margin(net, cost)


def max_safe_cost_pm(gross_per_min: D, fee: D = FEE, floor_pct: D = D(0)) -> D:
    return net_revenue(gross_per_min, fee) * (1 - floor_pct / 100)


def call_cost(sec: int, legs: tuple[int, ...] = (), tts_retry: bool = False) -> D:
    """Cost of one answered call in paise. legs = extra transferred legs' seconds."""
    pulses = math.ceil(sec / PULSE_SEC) + sum(math.ceil(s / PULSE_SEC) for s in legs)
    tts = max(GREETING_TTS, TTS_PER_SEC * sec) * (2 if tts_retry else 1)
    return OTHER_PER_SEC * sec + tts + PULSE_PAISE * pulses


def call_revenue(sec: int, price: int = PRICE_MANAGED, fee: D = FEE) -> D:
    return net_revenue(D(-(-sec * price // 60)), fee)  # per-second, rounded up in paise


def r(x: D, places: str = "0.01") -> D:
    return x.quantize(D(places), ROUND_HALF_UP)


def tables() -> str:
    out = []
    w = out.append
    w("### Per-minute cost (paise) by scenario")
    w(
        f"AI measured: llm {LLM_PM}, stt {STT_PM}, tts {TTS_PM} = {AI_PM}. "
        + ", ".join(f"{k}={r(v)}" for k, v in COST_SCENARIOS.items())
    )
    w("")
    w("### Top-up packs, every credit consumed (margin %)")
    w(
        "| Pay Rs | bonus | credit Rs | minutes | Rs/min | net Rs | "
        + " | ".join(COST_SCENARIOS)
        + " | stress+fee 2.95% |"
    )
    w("|---|---|---|---|---|---|---|---|---|---|")
    for amt in (
        10000,
        49900,
        50000,
        99900,
        100000,
        150000,
        249900,
        250000,
        300000,
        499900,
        500000,
        700000,
        999900,
        1000000,
        1500000,
        2500000,
    ):
        row = [pack(amt, c)[4] for c in COST_SCENARIOS.values()]
        credit, minutes, net, _, _ = pack(amt, COST_SCENARIOS["owner 275"])
        stress_fee = pack(amt, COST_SCENARIOS["stress"], FEE_STRESS)[4]
        w(
            f"| {amt / 100:,.0f}{'' if amt % 100 == 0 else '.' + str(amt % 100)} | {bonus_minor(amt) / 100:,.0f} | {credit / 100:,.2f} | {r(minutes, '0.1')} | {r(D(amt) / 100 / minutes)} | {r(net / 100)} | "
            + " | ".join(f"{r(m, '0.1')}" for m in row)
            + f" | {r(stress_fee, '0.1')} |"
        )
    w("")
    w("### Max safe cost per minute (paise) before a pack loses money")
    for amt in (10000, 100000, 250000, 500000, 1000000):
        credit, minutes, net, _, _ = pack(amt, D(0))
        w(
            f"- Rs {amt // 100:,}: break-even {r(net / minutes)}; 30% margin {r(net / minutes * D('0.7'))}"
        )
    w("")
    w("### Plans, every included minute consumed (margin %)")
    w("| plan | Rs | minutes | Rs/min | " + " | ".join(COST_SCENARIOS) + " |")
    w("|---|---|---|---|---|---|---|")
    for name, price, mins in (
        ("Starter", 1999, 350),
        ("Growth", 4999, 1000),
        ("Business", 14999, 3000),
    ):
        ms = [plan(price * 100, mins, c)[2] for c in COST_SCENARIOS.values()]
        w(
            f"| {name} | {price:,} | {mins:,} | {r(D(price) / mins)} | "
            + " | ".join(f"{r(m, '0.1')}" for m in ms)
            + " |"
        )
    w("")
    w("### Own-keys Rs 2/min: Ringent pays the phone line only (margin %)")
    net_b = net_revenue(D(PRICE_BYOK))
    for label, tel in (
        ("phone 40 p/min (long calls)", D(40)),
        ("phone 49 p/min (65 s average)", D(49)),
        ("phone 80 p/min (stress)", D(80)),
    ):
        w(
            f"- {label}: net {r(net_b)} p/min, margin {r(margin(net_b, tel), '0.1')}% (number rental and infrastructure not included)"
        )
    w("")
    w("### One answered managed call, Rs 6/min, by length (paise; negative = loss)")
    w(
        "| sec | revenue | cost | result | with transfer leg | TTS retry | crash (customer not billed) |"
    )
    w("|---|---|---|---|---|---|---|")
    for sec in (1, 5, 10, 15, 29, 30, 31, 59, 60, 61, 90, 120, 300):
        rev, c = call_revenue(sec), call_cost(sec)
        tr = call_cost(sec, legs=(max(sec - 10, 1),))
        w(
            f"| {sec} | {r(rev)} | {r(c)} | {r(rev - c)} | {r(rev - tr)} | {r(rev - call_cost(sec, tts_retry=True))} | {r(-c)} |"
        )
    be = next(
        s
        for s in range(1, 600)
        if all(call_revenue(x) >= call_cost(x) for x in range(s, 601))
    )
    w(
        f"\nAnswered call is loss-making below {be} s. Unanswered calls: customer billed 0 s; Plivo cost for ring time UNKNOWN."
    )
    w("")
    w(
        "### Scale (contribution before fixed costs, paise converted to Rs per month; minutes per org are ASSUMPTIONS)"
    )
    w(
        "| orgs | low 200 min | expected 1,000 min | high 3,000 min | all at top pack Rs 5/min, 1,000 min |"
    )
    w("|---|---|---|---|---|")
    net_m = net_revenue(D(PRICE_MANAGED))
    net_top = net_revenue(D(500))
    cost = COST_SCENARIOS["owner 275"]
    for n in (10, 50, 100, 500, 1000, 5000, 10000):
        cells = [D(n) * m * (net_m - cost) / 100 for m in (200, 1000, 3000)]
        cells.append(D(n) * 1000 * (net_top - cost) / 100)
        w(f"| {n:,} | " + " | ".join(f"{int(c):,}" for c in cells) + " |")

    w("")
    w(
        "### Provider stacks: cost per answered call-minute (paise) and margin at Rs 6/min"
    )
    w(
        "Phone line fixed at 49 p/min (30 s pulses, 65 s average call). TTS = 445 characters per call-minute (measured)."
    )
    w(
        "| stack | LLM | STT | TTS | phone | total | margin % | price for 30% margin (Rs) |"
    )
    w("|---|---|---|---|---|---|---|---|")
    net6 = net_revenue(D(PRICE_MANAGED))
    for name, (llm, stt, tts) in STACKS.items():
        total = llm + stt + tts + PHONE_AVG_PM
        price30 = total / D("0.7") / (1 / GST - FEE) / 100
        w(
            f"| {name} | {r(llm, '0.1')} | {r(stt, '0.1')} | {r(tts, '0.1')} | {PHONE_AVG_PM} | {r(total, '0.1')} | {r(margin(net6, total), '0.1')} | {r(price30)} |"
        )
    return "\n".join(out)


def _check() -> None:
    assert [
        bonus_minor(a)
        for a in (10000, 99999, 100000, 249999, 250000, 499999, 500000, 999999, 1000000)
    ] == [0, 0, 5000, 12499, 25000, 49999, 75000, 149999, 200000]
    assert math.ceil(35 / PULSE_SEC) * PULSE_PAISE == D("39.90")  # observed 35 s call
    credit, _minutes, _net, _cost, m = pack(1000000, COST_SCENARIOS["owner 275"])
    assert credit == 1200000 and m > 0
    assert call_revenue(1) < call_cost(
        1
    )  # a 1 s answered call loses money: the open owner decision


if __name__ == "__main__":
    _check()
    print(tables())
