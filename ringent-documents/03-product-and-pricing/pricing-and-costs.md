# Pricing and costs: what a call costs Ringent and what customers pay

> **Superseded on 2026-11-05.** The managed price is now **Rs 6 per minute, GST included** (`BILLING_MANAGED_PRICE_PER_MINUTE_MINOR=600`), with top-up bonus tiers and included plan minutes. The Rs 4 figures below are the earlier analysis, kept as history. Current numbers: `architecture/11-financial-decision-report.md` and `architecture/12-cost-breakdown-and-model-options.md`.

Written 2026-10-31. Covers calls on Ringent-managed AI (our Groq, DeepSeek, Deepgram and
Sarvam keys). Code: `api/services/billing/costs.py` (rates), `workflow_runs.cost_info`
(cost per run), `/superadmin/costs` (per customer and type), `scripts/backfill_run_costs.py`.

## 1. Provider rates (from the official pages, read 2026-10-31)

| Provider | Official rate | Rate in our code | Confidence | Notes |
|---|---|---|---|---|
| **Sarvam TTS** `bulbul:v3` | ₹30 per 10k characters pay as you go; Pro ₹28.50, Growth ₹27; **GST extra** | ₹30 (3000 paise) | ~95% | Per character, rounded to the nearest character. `bulbul:v2` is not on the page, so it has no rate (shows as unpriced) |
| **Deepgram STT** `nova-3` | One language (hi, en): **$0.0077/min**; multilingual: $0.0092; Growth $0.0065 / $0.0078; billed per second | $0.0077 | ~90% | Managed agents send one language (`_stt_language`, `hi-IN` → `hi`), so the one-language rate applies. An agent on `multi` costs $0.0092 |
| **Groq** `openai/gpt-oss-120b` | $0.15 per 1M input tokens, $0.075 cached, $0.60 output | Same | ~95% | `gpt-oss-20b` priced at half (not re-checked) |
| **DeepSeek** `deepseek-flash` (V4.1 Flash) | Peak: $0.30 per 1M input (cache miss), $0.006 (cache hit), $1.20 output. Off-peak: half | Peak rate | ~95% for `deepseek-chat` | Peak is 01:00–04:00 and 06:00–10:00 UTC, Mon–Fri (06:30–09:30 and 11:30–15:30 IST), so most Indian business hours are peak. `deepseek-chat` is not on DeepSeek's page, but its replies name `deepseek-flash` with no thinking tokens (checked 2026-10-31) |
| **DeepSeek** `deepseek-v4-pro` | Peak: $1.32 / $0.044 / $3.96. Off-peak: half | Peak rate | ~90% | Not used by any agent |
| **Plivo India** | **₹0.38/min** inbound and outbound, **30-second pulse**, number **₹200/month** | Plivo's own charge from the hangup callback | ~90% | Our real calls were charged $0.00475/min, about ₹0.40/min. Paid by the number's owner today, so it is not in our cost |
| **Dollar rate** | — | ₹84 (`BILLING_USD_INR`) | Assumption | At ₹88 the dollar-priced parts (STT, LLM) cost about ₹0.04/m
Change any rate without a deploy: `BILLING_PROVIDER_PRICES` in `api/.env` (JSON in paise, for example
`{"tts": {"bulbul:v3": 2700}}`), restart, then `scripts/backfill_run_costs.py --all`.

## 2. What a call minute costs us (measured)

From 18 real voice calls (2026-10-09 to 2026-10-31, mostly test calls), after the rate fix:

| Part | Median per minute | P90 per minute |
|---|---|---|
| Voice (TTS) | ₹1.12 | ₹2.42 |
| Listening (STT) | ₹0.64 | ₹0.66 |
| Thinking (LLM) | ₹0.13 | ₹0.18 |
| **Total** | **₹1.87** | **₹3.11** |

- Mean ₹2.11 per minute. Average call 1.56 minutes (median 1.03).
- 5 of 18 calls cost more than ₹2/min, 3 more than ₹2.50, 2 more than ₹3.
- Real call 101 (115 s, DeepSeek): ₹3.45 in all (TTS ₹2.12, STT ₹1.19, LLM ₹0.14).
- **TTS is about 60% of the cost**, so cost follows how much the agent talks. The two calls above ₹3/min
  spoke 807 and 1353 characters a minute, against a median of 369.
- STT runs for the whole call (about 1.0× the call length).
- Not counted: after-call model work (variable extraction, disposition, summary, transfer intro,
  voicemail check), about ₹0.05 per call. QA is counted.

## 3. What we charge and where we break even

- Managed calls: **₹4 per minute**, billed per second (`BILLING_MANAGED_PRICE_PER_MINUTE_MINOR=400`).
  Own-key calls: ₹2.
- If ₹4 includes 18% GST, we keep ₹3.39. Razorpay takes about 2% plus GST on its fee (≈₹0.09).
- **Break-even: ₹3.30 of our cost per minute.** 1 of the 18 calls passed it (₹4.87/min, a very talkative agent).
- Text chat and the website widget are not charged today, but they use our model.

## 4. A customer's monthly bill (calls of about 2 minutes)

| Business | Minutes a month | To Ringent (₹4/min) | To Plivo (₹0.38/min with 30 s pulses + ₹200 number) | **Customer's total** |
|---|---|---|---|---|
| Small (10 calls a day) | 600 | ₹2,400 | ₹462 | **₹2,862** |
| Medium (30 calls a day) | 1,800 | ₹7,200 | ₹987 | **₹8,187** |
| Large (100 calls a day) | 6,000 | ₹24,000 | ₹2,822 | **₹26,822** |

## 5. Our monthly cost and margin (after GST and Razorpay)

| Business | Our cost (median / mean) | Margin at median | Margin at mean | Talkative agent (P90) |
|---|---|---|---|---|
| Small | ₹1,122 / ₹1,266 | ₹855 (42%) | ₹711 (35%) | ₹111 (5%) |
| Medium | ₹3,366 / ₹3,798 | ₹2,566 (42%) | ₹2,134 (35%) | ₹334 (5%) |
| Large | ₹11,220 / ₹12,660 | ₹8,553 (42%) | ₹7,113 (35%) | ₹1,113 (5%) |

Over a month of hundreds of calls the cost settles near the mean (₹2.11/min), so **a 35–42% margin is
the most likely outcome**. The P90 column is for a business whose agent gives long answers on every call.

**How sure this is:** 18 calls, most of them test calls by the team. Real callers will make longer and
different calls. Re-read `/superadmin/costs` after the first 50 to 100 real calls before fixing prices.

## 6. Ways to lower the cost

| Change | Saving | Risk |
|---|---|---|
| Shorter agent replies (TTS is 60% of cost) | Up to 30–50% on talkative agents | Answers may feel curt; check in the bench |
| Sarvam Growth plan (₹27 per 10k characters) | 10% of TTS ≈ ₹0.11/min | Needs a plan commitment |
| Sarvam STT (₹0.49/min) instead of Deepgram (≈₹0.65/min) | ≈25% of STT ≈ ₹0.16/min | Hindi quality must be tested first |
| Deepgram Growth plan ($0.0065/min) | ≈15% of STT | Needs prepaid credit |
| DeepSeek off-peak hours | Half the LLM cost (LLM is only ~7%) | Little effect; not worth routing for |

## 7. Pricing decisions left to the owner

Nothing below is switched on; each is a config value.

- Whether ₹4/min includes GST (the margins above assume it does).
- A phone-line rate when Ringent supplies the number (suggested ₹5/min), and number rent
  (Plivo charges ₹200/month; suggested ₹250).
- Text chat and the website widget (suggested ₹0.25 per conversation, or free up to a monthly limit).
- A ceiling or surcharge for very talkative agents, the only case that loses money.

## Sources

- DeepSeek: https://api-docs.deepseek.com/quick_start/pricing
- Groq: https://console.groq.com/docs/model/openai/gpt-oss-120b
- Deepgram: https://deepgram.com/pricing
- Sarvam: https://docs.sarvam.ai/api-reference-docs/getting-started/pricing
- Plivo India: https://www.plivo.com/voice/pricing/in/

## 8. Rates checked against what the providers really recorded (2026-11-01)

| Provider | What was compared | Result |
|---|---|---|
| **DeepSeek** | Tokens since the top-up, priced by our table at off-peak rates (those hours), against the fall in balance | 3.4 cents against 3 cents, to two decimals. Rates hold. It also showed off-peak is half, so costs now use the time of the run |
| **Deepgram** | Usage API (0.5416 hours) against our records (0.5434 hours) | 0.3% apart. The key cannot read billing, so the rate is from the price page |
| **Plivo** | Its own charge on 8 calls: ₹2.99 for 5.30 minutes, about ₹0.56 a minute | Short calls cost more than ₹0.38 because of 30-second pulses. Real charges are what we store |
| **Sarvam** | No usage API | Rate from the price page only. Compare with the dashboard once |
| **Groq, OpenRouter** | Rate from their pages | Not compared; used only on fallback |

No invoice was read: a real invoice can still differ by tax.

## 9. Pricing decisions, made on the owner's request (2026-11-01)

The owner asked for these to be decided. All are config values and can change.

| Question | Decision | Why |
|---|---|---|
| Does ₹4/min include GST? | **Yes**, shown as an all-in price | A small business compares one number. Margin stays about 40%, as in section 5. Check the invoice format with a CA |
| Knowledge base limit | **12,000 characters** | 12,000 words is about 70,000 characters on every model request |
| Phone line when Ringent supplies the number | **₹5/min and ₹250/month, when that exists** | Ringent does not supply numbers today, so nothing changes now |
| Text chat and website widget | **Free for now** | About ₹0.02 a message, and visible on `/superadmin/costs`. Revisit if one customer's cost stands out |
