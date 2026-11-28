# Financial Decision Report (no-loss pricing audit)

Date: 2026-11-04. Status: **audit and model only. No price, bonus tier, GST, invoice or ledger rule was changed. Nothing is committed, pushed or deployed.**
Model: `scripts/finance/unit_economics.py` (Decimal and integer paise; run it to regenerate every table). Guards: `api/tests/test_unit_economics.py`.

**Zero-loss is NOT claimed.** Critical cost components are still UNKNOWN or ESTIMATED (no provider invoice, no Plivo CDR export, no payment-gateway statement was available). What the evidence does say: at today's prices, answered calls of 10 seconds or more, and every pack and plan, stay above break-even in all three cost scenarios below. Very short answered calls and crashed calls can lose money, and nothing stops a wallet from going negative or from being over-committed by concurrent calls.

Status labels: VERIFIED (invoice or account record), OBSERVED (our own recorded calls, small local sample), PUBLIC_REFERENCE (provider public price), ESTIMATED, OWNER (owner policy), UNKNOWN.

## A. Provider cost table

| Component | Unit | Rate used | Status | Note |
|---|---|---|---|---|
| Plivo voice (Voice API, XML `<Stream>`; not SIP) | per 30 s pulse | 19.95 paise (about Rs 0.40/min) | OBSERVED, 6 calls | `TotalCost` USD from the hangup callback, converted at an assumed 84 INR/USD. All 6 calls fit a 30 s pulse exactly (35 s and 45 s both = 2 pulses = 39.90 p; 249 s = 9 pulses). A 60 s pulse does not fit. Public page says Rs 0.38/min (PUBLIC_REFERENCE), a little below what was billed. |
| Plivo number rental | per number per month | Rs 200 | PUBLIC_REFERENCE | How many numbers per org: UNKNOWN. Not in per-minute cost. |
| Plivo recording, transfers, extra legs | | | UNKNOWN | Not stored. Only `TotalCost` is kept; BillDuration, ParentCallUUID and legs are dropped. |
| Deepgram STT nova-3 (one language) | per minute of audio | $0.0077 | PUBLIC_REFERENCE | Our 64.3 p/min is our rate times our duration, so it is **not** independent proof of the real bill. Real billed seconds vs call seconds: UNKNOWN. |
| Sarvam TTS bulbul:v3 | per 10,000 characters | 3,000 paise, GST extra | PUBLIC_REFERENCE | Characters are counted by us. Whether the 18% GST is claimable as input credit: ask the CA. Without credit, TTS costs 18% more (+24 p/min). Retries and unused audio: UNKNOWN. |
| Sarvam bulbul v4 flash (not in use) | per 1,000 characters | Rs 2 regular; Rs 1 only until 12 Nov 2026 (v3: Rs 3) | PUBLIC_REFERENCE (sarvam.ai/api-pricing, read 2026-11-04) | At the regular price TTS falls from about 134 to about 89 p/min (saves about 44 p/min); the Rs 1 promo (about 45 p/min) ends in days and must not be planned on. Needs a voice quality and latency test first. Not switched. Correction: an earlier version of this row used the promo price and said 89 p/min. See `12-cost-breakdown-and-model-options.md`. |
| DeepSeek LLM | per 1M tokens | peak and off-peak, USD | PUBLIC_REFERENCE | About 10 p/min measured. Small. Post-call LLM work (summaries, dispositions) is not confirmed to be metered: UNKNOWN. |
| USD to INR | | 84 | ESTIMATED | Real rate plus card or bank spread is not captured. |
| Embeddings (local MiniLM) | | 0 variable | ESTIMATED | Uses our own CPU; not free, not measured. |
| Knowledge-base ingestion, retrieval, recordings, storage, object storage | | | UNKNOWN | |
| Servers, Postgres, Redis, workers, monitoring, email, egress | monthly | | UNKNOWN | Fixed costs, kept out of per-minute numbers on purpose. |
| Razorpay | share of payment | 2.5% | OWNER, UNVERIFIED | Real fee by method, GST on the fee, refund and chargeback cost: UNKNOWN. Stress case uses 2.95%. |
| GST | | 18% included in price | OWNER | Timing and treatment of advance payment: see F. |

## B. Cost per minute

Managed call, paise per answered minute (AI parts measured on 25 managed voice calls of 30 s or more, 2,440 s in total):

- LLM 9.9 + STT 64.3 + TTS 133.6 = **207.8**
- Plivo: 39.9 for a long call; about 49 at the observed 65 s average call because every call is rounded up to a 30 s pulse.
- Scenarios used everywhere: **owner 275** (owner policy), **measured 256.8** (207.8 + 49), **stress 350** (AI +30% for FX, price or retries; phone doubled; fee 2.95% in the extra column).
- The owner's Rs 2.75/min holds against measured data (it is 7% above it). It is **not** proven against invoices.

Own keys (Rs 2/min): the customer pays all AI providers; Ringent pays the phone line only. Net revenue 164.5 p/min after GST and a 2.5% fee. Margin 75.7% (phone 40 p), 70.2% (phone 49 p), 51.4% (phone 80 p). No critical finding: Rs 2 does not lose money on call cost. It does not cover number rental or infrastructure, which are UNKNOWN. `is_managed` is a whole-configuration switch, so there is no half-managed tier to price; the code does not let one provider be managed and another own-key.

## C. Actual call analysis

Data: the local development database (test calls, not customers; billing was off, so wallet debits are 0). **Insufficient to price on its own.** It is only used to measure shape and cost split.
- 1,802 runs: 1,763 text-chat, 21 browser voice, 18 Plivo. 39 completed voice runs with a duration.
- Duration: average 65.4 s, median 53 s, P90 158 s, P95 249 s, P99 332 s.
- Cost per call-minute in the 25 managed calls of 30 s or more: 207.8 p AI. Short calls cost more per minute: run with 20 s total 39 p (118 p/min); one 249 s Plivo call 955 p (230 p/min, of which phone 179.6).
- Plivo: 6 calls with a cost, billed in 30 s pulses; one 58 s run was billed 3 pulses (89.7 s), so the provider's duration can be longer than our run duration. Provider vs customer-billed duration cannot be compared properly because the provider duration is not stored.
- Estimate vs actual variance: cannot be computed (no invoices). Needed from the owner: one month of Plivo CDR export, Deepgram and Sarvam usage pages, DeepSeek balance history.

## D. Pricing safety (margin on net revenue, every credit and every included minute consumed)

Net revenue = payment / 1.18 minus 2.5% of the payment.

### Top-up packs, every credit consumed (margin %)
| Pay Rs | bonus | credit Rs | minutes | Rs/min | net Rs | owner 275 | measured | stress | stress+fee 2.95% |
|---|---|---|---|---|---|---|---|---|---|
| 100 | 0 | 100.00 | 16.7 | 6.00 | 82.25 | 44.3 | 48.0 | 29.0 | 28.7 |
| 499 | 0 | 499.00 | 83.2 | 6.00 | 410.41 | 44.3 | 48.0 | 29.0 | 28.7 |
| 500 | 0 | 500.00 | 83.3 | 6.00 | 411.23 | 44.3 | 48.0 | 29.0 | 28.7 |
| 999 | 0 | 999.00 | 166.5 | 6.00 | 821.64 | 44.3 | 48.0 | 29.0 | 28.7 |
| 1,000 | 50 | 1,050.00 | 175.0 | 5.71 | 822.46 | 41.5 | 45.4 | 25.5 | 25.1 |
| 1,500 | 75 | 1,575.00 | 262.5 | 5.71 | 1233.69 | 41.5 | 45.4 | 25.5 | 25.1 |
| 2,499 | 125 | 2,623.95 | 437.3 | 5.71 | 2055.32 | 41.5 | 45.4 | 25.5 | 25.1 |
| 2,500 | 250 | 2,750.00 | 458.3 | 5.45 | 2056.14 | 38.7 | 42.8 | 22.0 | 21.5 |
| 3,000 | 300 | 3,300.00 | 550.0 | 5.45 | 2467.37 | 38.7 | 42.8 | 22.0 | 21.5 |
| 4,999 | 500 | 5,498.90 | 916.5 | 5.45 | 4111.47 | 38.7 | 42.8 | 22.0 | 21.5 |
| 5,000 | 750 | 5,750.00 | 958.3 | 5.22 | 4112.29 | 35.9 | 40.2 | 18.4 | 18.0 |
| 7,000 | 1,050 | 8,050.00 | 1341.7 | 5.22 | 5757.20 | 35.9 | 40.2 | 18.4 | 18.0 |
| 9,999 | 1,500 | 11,498.85 | 1916.5 | 5.22 | 8223.75 | 35.9 | 40.2 | 18.4 | 18.0 |
| 10,000 | 2,000 | 12,000.00 | 2000.0 | 5.00 | 8224.58 | 33.1 | 37.6 | 14.9 | 14.4 |
| 15,000 | 3,000 | 18,000.00 | 3000.0 | 5.00 | 12336.86 | 33.1 | 37.6 | 14.9 | 14.4 |
| 25,000 | 5,000 | 30,000.00 | 5000.0 | 5.00 | 20561.44 | 33.1 | 37.6 | 14.9 | 14.4 |

### Max safe cost per minute (paise) before a pack loses money
- Rs 100: break-even 493.47; 30% margin 345.43
- Rs 1,000: break-even 469.98; 30% margin 328.98
- Rs 2,500: break-even 448.61; 30% margin 314.03
- Rs 5,000: break-even 429.11; 30% margin 300.38
- Rs 10,000: break-even 411.23; 30% margin 287.86

### Plans, every included minute consumed (margin %)
| plan | Rs | minutes | Rs/min | owner 275 | measured | stress |
|---|---|---|---|---|---|---|
| Starter | 1,999 | 350 | 5.71 | 41.5 | 45.3 | 25.5 |
| Growth | 4,999 | 1,000 | 5.00 | 33.1 | 37.5 | 14.8 |
| Business | 14,999 | 3,000 | 5.00 | 33.1 | 37.5 | 14.8 |

### Own-keys Rs 2/min: Ringent pays the phone line only (margin %)
- phone 40 p/min (long calls): net 164.49 p/min, margin 75.7% (number rental and infrastructure not included)
- phone 49 p/min (65 s average): net 164.49 p/min, margin 70.2% (number rental and infrastructure not included)
- phone 80 p/min (stress): net 164.49 p/min, margin 51.4% (number rental and infrastructure not included)

Reading it: the cheapest minute is the Rs 10,000+ pack at Rs 5.00 effective; it still earns 33% (owner cost), 38% (measured), 15% (stress). Plans at Rs 5.00/Rs 5.71 per minute behave the same. **Nothing is below break-even in any scenario.** A pack stops being profitable only above 411 p/min of cost (Rs 10,000 pack) or 493 p/min (Rs 100 pack), i.e. 50% over the owner estimate. Custom amounts and the bonus ladder boundaries (Rs 999.99 vs 1,000, 2,499.99 vs 2,500, and so on) were checked in integer paise: the margin steps down by about 2.5 to 3 points at each boundary and never goes negative. Bonus is computed once per paid order (existing tests, duplicate webhook does not double-grant). Bonus is promotional credit that costs real minutes; its worst case is the 20% tier, already inside the table.

### Short calls, transfers, retries (model, paise per answered call)

| sec | revenue | cost | result | with transfer leg | TTS retry | crash (customer not billed) |
|---|---|---|---|---|---|---|
| 1 | 8.22 | 51.19 | -42.96 | -62.91 | -72.96 | -51.19 |
| 5 | 41.12 | 56.13 | -15.01 | -34.96 | -45.01 | -56.13 |
| 10 | 82.25 | 62.32 | 19.93 | -0.02 | -10.07 | -62.32 |
| 15 | 123.37 | 71.90 | 51.47 | 31.52 | 18.07 | -71.90 |
| 29 | 238.51 | 120.39 | 118.13 | 98.18 | 53.55 | -120.39 |
| 30 | 246.74 | 123.85 | 122.89 | 102.94 | 56.09 | -123.85 |
| 31 | 254.96 | 147.26 | 107.70 | 87.75 | 38.67 | -147.26 |
| 59 | 485.25 | 244.24 | 241.01 | 201.11 | 109.64 | -244.24 |
| 60 | 493.47 | 247.70 | 245.77 | 205.87 | 112.17 | -247.70 |
| 61 | 501.70 | 271.11 | 230.59 | 190.69 | 94.76 | -271.11 |
| 90 | 740.21 | 371.55 | 368.66 | 308.81 | 168.26 | -371.55 |
| 120 | 986.95 | 495.40 | 491.55 | 411.75 | 224.35 | -495.40 |
| 300 | 2467.37 | 1238.50 | 1228.87 | 1029.37 | 560.87 | -1238.50 |

Answered call is loss-making below 8 s. Unanswered calls: customer billed 0 s; Plivo cost for ring time UNKNOWN.

Assumptions in this table: Plivo 30 s pulses (OBSERVED), a greeting of about 100 characters is always synthesized (ESTIMATED, 30 p), billing is per second rounded up in paise. Meaning: an answered call under about 8 seconds loses money (a caller who hangs up during the greeting); a transfer leg costs a full extra phone leg and turns a 10 s call negative; a crash where Plivo keeps the line but the customer is not billed loses the whole cost. Unanswered calls and voicemail: customer billed 0 s; whether Plivo charges ring time is UNKNOWN. Duplicate callbacks cannot double-charge: usage events are unique per organization and key (existing tests).

## E. Scale and loss risk

Contribution before fixed costs (Rs per month; minutes per org are ASSUMPTIONS, not forecasts):

| orgs | low 200 min | expected 1,000 min | high 3,000 min | all at top pack Rs 5/min, 1,000 min |
|---|---|---|---|---|
| 10 | 4,369 | 21,847 | 65,542 | 13,622 |
| 50 | 21,847 | 109,237 | 327,711 | 68,114 |
| 100 | 43,694 | 218,474 | 655,423 | 136,228 |
| 500 | 218,474 | 1,092,372 | 3,277,118 | 681,144 |
| 1,000 | 436,949 | 2,184,745 | 6,554,237 | 1,362,288 |
| 5,000 | 2,184,745 | 10,923,728 | 32,771,186 | 6,811,440 |
| 10,000 | 4,369,491 | 21,847,457 | 65,542,372 | 13,622,881 |

Fixed costs (servers, database, workers, monitoring, support staff, number rental) are UNKNOWN, so no break-even org count is claimed. The table shows how much room exists to pay them. Findings:
- **Most expensive call profile**: short answered calls, calls with transfers, and calls the customer is not billed for. A call-center style customer making thousands of 5 to 10 second calls is the loss case.
- **Provider and currency dependency**: about half of the cost (123 of 257 p/min: Deepgram, DeepSeek, Plivo's USD `TotalCost`) is priced in dollars; a 10% rupee fall adds about 12 p/min. Sarvam is INR.
- **Subscription overuse**: plans are safe only because included minutes are priced at least Rs 5.00 each; a plan used to the limit earns 33 to 41% (owner cost).
- **Bonus exposure**: a Rs 10,000 payment gives Rs 12,000 of calls. Safe at today's cost. A refund after minutes were used needs the bonus reversed (another session added reversal; not re-verified by me).
- **Loss-prevention gaps found in code (not changed by me; billing code is being edited by another session)**:
  1. `authorize_call` only checks `balance >= Rs 2`. There is no reservation, so many parallel calls on a small balance all start, and the wallet can end negative (no clamp found; not proven by a test).
  2. No spend circuit breaker, daily or monthly organization cap, or high-cost call alert.
  3. Provider billed duration, legs, and number rental are not stored, so estimates can never be reconciled against actual provider cost.
  4. FX is a fixed 84.
  5. Post-call LLM work, embeddings, recordings and storage are not metered.

## F. Owner decisions needed

1. **Billing pulse and minimum call charge.** Options: (a) none, keep per-second (loses on calls under 8 s); (b) minimum charge of 10 s (about Rs 1); (c) minimum 30 s matching the phone pulse. Not applied.
2. **Target margin.** Owner policy floor is 30%; at stress cost the Rs 10,000 pack drops to 15%. Choose whether to keep, or raise the buffer.
3. **Voice and ears**: test Sarvam v4 flash (about 44 p/min saving at the regular price) and cheaper speech-to-text (Soniox about 47 p/min, Sarvam STT about 15 p/min). Needs listening and accuracy tests on our own Hindi/Hinglish audio; nothing was switched. Full comparison in `12-cost-breakdown-and-model-options.md`.
4. **Wallet reservation and circuit breaker** (gaps 1 and 2 above): approve building them once the other session's billing edits are merged.
5. **GST questions for the CA**: is GST due when the wallet is topped up (advance) or when minutes are used; how are bonus credits and unused or expired credits treated; refund and credit-note handling; whether input credit is claimable on Sarvam, Deepgram and Plivo; invoice format for top-ups.
6. **Existing balances**: any wallet balance bought at the old Rs 4/min would now buy fewer minutes; options are grandfather by minute, keep old price for old balance, or accept. Local data has none; production not checked.
7. **BYOK**: keep Rs 2/min, or add number rental and a minimum monthly fee (not needed on call cost alone).
8. **Provider plan upgrades or volume discounts** (Plivo, Deepgram, Sarvam): decide once real monthly minutes are known.
9. **Pricing config version and effective date**: not implemented (price and bonus tiers are environment values). Needed before any future price change.

## G. Approval gate

No change to customer-facing prices, bonus tiers or tax handling is made or proposed here. Next work needs explicit approval for each of: decisions 1, 3, 4 and 9. Evidence still required to upgrade any ESTIMATED figure to VERIFIED: one month of Plivo CDRs, provider invoices or usage pages, Razorpay settlement report, and the CA's answers.
