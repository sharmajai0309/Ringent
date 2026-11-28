# Cost breakdown and model options (a beginner's guide)

Written 2026-11-04 for anyone who has to understand what one minute of a Ringent call costs, and what changes if we use a different speech, voice or language model. Companion to [11-financial-decision-report.md](11-financial-decision-report.md). Numbers come from `scripts/finance/unit_economics.py` (run it to regenerate the tables). **Nothing here changes a price or a model; it is information for decisions.**

Labels: **MEASURED** (our own recorded calls, small local sample), **PUBLIC** (the vendor's own pricing page, read on the date above), **ESTIMATED** (calculated by us from other numbers), **NOT VERIFIED** (a third-party site said so, or we could not read the vendor page).
Dollar prices are converted at 84 INR per USD (our assumed rate, not a real bank rate).

## 1. What happens during a call, and who sends us a bill

A phone call to a Ringent agent is a loop that repeats every time the caller speaks:

```
caller's phone  -->  phone company (Plivo)  -->  Ringent server
   ^                                                  |
   |                                  1. STT: speech to text (caller's voice becomes words)
   |                                  2. LLM: the "brain" reads the words and writes the reply
   |                                  3. TTS: text to speech (reply becomes a voice)
   +----------------- voice goes back through the phone company
```

Each part is a different company with a different way of counting. This is why the cost has to be added up piece by piece:

| Part | What it does | What the vendor counts | Our vendor today (managed) | Where in code |
|---|---|---|---|---|
| Phone line | carries the call | **30-second blocks** ("pulses"); a 35 s call is billed as 2 blocks (60 s) | Plivo | `api/services/telephony/providers/plivo` |
| STT | listens to the caller | **minutes of audio** streamed to them | Deepgram `nova-3` | `api/services/configuration/managed.py` |
| LLM | decides what to say | **tokens** (small pieces of words; about 3 to 4 characters each), input and output priced separately | DeepSeek | same |
| TTS | speaks the reply | **characters** of text we send | Sarvam `bulbul:v3` | same |
| Payment | takes the customer's money | a **percentage** of every top-up | Razorpay (assumed 2.5%) | `api/services/billing` |

`api/services/billing/costs.py` multiplies what each call used by the vendor's rate and stores the result in paise on the call record (`cost_info`). A model with no rate in that file is listed as "unpriced" and is never counted as free.

## 2. One real call, line by line (MEASURED)

A 249-second Plivo call (4 minutes 9 seconds), managed models:

| Part | How it was counted | Cost (paise) |
|---|---|---|
| LLM (DeepSeek) | tokens | 23 |
| STT (Deepgram) | 249 s of audio | 269 |
| TTS (Sarvam) | characters spoken by the agent | 663 |
| Phone (Plivo) | 9 blocks of 30 s = 270 s | 180 |
| **Total** | | **1,135** (Rs 11.35, which is 273 paise per minute) |

Reading it: **the voice (TTS) is more than half of the bill**, listening (STT) about a quarter, the phone line about one sixth, and the "brain" (LLM) only 2%.

## 3. Average cost of one call-minute today (MEASURED on 25 managed calls of 30 s or more)

| Part | Paise per call-minute | Share |
|---|---|---|
| TTS (Sarvam bulbul:v3) | 133.6 | 52% |
| STT (Deepgram nova-3) | 64.3 | 25% |
| Phone (Plivo, at a 65 s average call) | 49 | 19% |
| LLM (DeepSeek) | 9.9 | 4% |
| **Total** | **256.8** | |

Three numbers help in every calculation below:
- The agent speaks about **445 characters** per call-minute (so TTS cost = 445 x the price per character).
- STT is billed for roughly **1 minute of audio per call-minute** (our measured 64.3 p matches Deepgram's 64.7 p list price, so little is wasted).
- The phone line costs more per minute on short calls because every call is rounded up to a 30-second block: a 5-second call still pays 30 s.

## 4. Why short calls and tiny details change the cost

- **Rounding on the phone**: 30 s blocks (observed on 6 calls; a 60 s pulse did not fit any of them).
- **The greeting is paid even if the caller hangs up**: about 100 characters of TTS (about 30 paise, ESTIMATED).
- **Retries and failures** (TTS retry, STT reconnect, a crash where the phone line stays open but the customer is not billed) add cost with no revenue.
- **Dollar prices move with the rupee**: Deepgram, DeepSeek and Plivo are priced in dollars; roughly half of our cost per minute. A 10% weaker rupee adds about 12 paise per minute.
- **Tax**: Indian vendors (Sarvam) add 18% GST on top of their listed price; whether we can claim that back, and how foreign vendors are taxed, is a question for the CA (see report 11, part F).
- **Payment fee**: Razorpay 2.5% (assumed) of what the customer pays, plus GST on that fee if it cannot be claimed.

## 5. Speech to text (STT): options

Price per minute of audio, converted to paise, then the extra cost per call-minute is the same number (we stream about 1 minute of audio per call-minute).

| Option | List price | Paise per minute | Hindi / Hinglish | Notes |
|---|---|---|---|---|
| **Deepgram Nova-3 monolingual** (today) | $0.0077/min | 64.7 | Not named on the page; "60+ languages" | PUBLIC. Billed per second. Cheaper $0.0065 on the Growth plan (about $4,000/year prepaid). |
| Deepgram Nova-3 multilingual | $0.0092/min | 77.3 | Not named | PUBLIC. Our code falls back to this "multi" mode when a language has no code; the code comment says it can mishear short Hindi replies (heard as Spanish). |
| Deepgram Flux multilingual | $0.0078/min | 65.5 | Not named | PUBLIC. |
| **Sarvam real-time STT** (`saarika:v2.5`, `saaras:v3`; already supported in our provider list) | Rs 0.49/min | 49 | Indian languages are its focus | PUBLIC. Cheaper tiers (Rs 0.45 / 0.41 / 0.38) need a monthly minimum of Rs 9,999 or more that returns as credits. Rs 100 free credits at sign-up. |
| **Soniox** (already in our provider list) | $0.12/hour real-time | 16.8 | Hindi named, "mid-sentence code-switching" between Hindi and English stated on their page | PUBLIC price. The quality claim is the vendor's own marketing. Lowest price found, about 4 times cheaper than Deepgram. |
| AssemblyAI Universal-Streaming Multilingual | $0.15/hour | 21.0 | Not named on the page we could read | PUBLIC. Billed on connection time, so idle time counts. A better model, Universal-3.6 Pro Realtime, is $0.45/hour (63 p). |
| Google Chirp 3 | not read | not read | | NOT VERIFIED (page did not load). |
| Gladia, ElevenLabs Scribe v2 | third-party sites only | | | NOT VERIFIED. |

What to take from this: STT can fall from 64 to 17 paise per minute (a saving of 47 p, about 18% of the whole call cost) if Soniox is as accurate as Deepgram on phone-quality Hinglish. **Price is not the hard part; accuracy on 8 kHz phone audio with Hindi and English mixed is.** No independent Hindi benchmark was found.

## 6. Text to speech (TTS): options

Price per 1,000 characters, then the cost of 445 characters (one call-minute).

| Option | List price per 1k chars | Paise per call-minute | Hindi | Notes |
|---|---|---|---|---|
| **Sarvam Bulbul v3** (today) | Rs 3.00 | 133.6 | Yes, Indian-language focus | PUBLIC. GST extra (not stated on the page; Sarvam charges it on invoices). |
| **Sarvam Bulbul v4 Flash** | Rs 2.00 regular; **Rs 1.00 only until 12 Nov** ("limited time, 50% off") | 89.1 regular / 44.5 promo | 11 Indian languages; Hinglish works if each language is written in its own script; first audio under 250 ms (vendor claim) | PUBLIC. **Plan on the regular price.** The promo ends in 8 days. Needs a listening test before switching. |
| Deepgram Aura-2 | $0.030 (Rs 2.52) | 112.2 | One source says 7 languages; Hindi NOT VERIFIED | PUBLIC price. |
| ElevenLabs Flash / Turbo | $0.04 (Rs 3.36) | 149.6 | Page gives only language counts (32), Hindi not named | PUBLIC. ~75 ms latency claimed. |
| ElevenLabs Multilingual v2 | $0.08 (Rs 6.72) | 299 | 29 languages, Hindi not named | PUBLIC. Too expensive for Rs 6/min pricing. |
| Cartesia Sonic | 1 credit per character; credits cost $0.038 to $0.065 per 1k depending on plan | 142 (Scale) to 243 (Pro) | Hindi not named on the page | PUBLIC. Plans: $5/mo for 100k credits up to $299/mo for 8M. |
| AssemblyAI TTS | $0.015 (Rs 1.26) | 56.1 | Not named | PUBLIC price only, quality and Hindi unknown. |
| Google Chirp 3 HD, Azure Neural, OpenAI TTS | page did not load or showed no numbers | | | NOT VERIFIED. |

What to take from this: v4 Flash at the **regular** price saves about 44 paise per minute (not 89; the 89 figure in an earlier version of report 11 used the promo price). Everything else found is the same price or dearer than what we pay now, except unproven options.

## 7. The "brain" (LLM): options

Price per 1 million tokens, input then output (peak hours).

| Option | Input / output | Notes |
|---|---|---|
| **DeepSeek `deepseek-flash`** (today) | $0.30 / $1.20; half price off-peak (outside 01:00-04:00 and 06:00-10:00 UTC on weekdays) | PUBLIC. Cached input $0.006. |
| DeepSeek `deepseek-v4-pro` | $1.32 / $3.96 | PUBLIC. Smarter, 4 times dearer. |
| Sarvam 105B | Rs 15 / Rs 60 (about $0.18 / $0.71) | PUBLIC. About 40% cheaper than DeepSeek; already supported (`sarvam-105b-conversations`). Quality for our prompts untested. |
| Gemini 3.5 Flash-Lite | $0.30 / $2.50 | PUBLIC. |
| Gemini 3.1 Flash-Lite | $0.25 / $1.50 | PUBLIC. |
| Gemini 3.8 Flash | $0.75 / $3.75 until 31 Dec 2026, then $1.50 / $7.50 | PUBLIC. Price doubles on 1 Jan 2027. |
| Groq `gpt-oss-120b` | $0.15 / $0.60 | Used in our own tests; the Groq page did not show prices (NOT VERIFIED today). Fast. |
| OpenAI mini models | not read (page refused) | NOT VERIFIED. |

What to take from this: the LLM is only about **10 paise of the 257** per minute. Switching to the cheapest option saves 3 to 6 paise; switching to a dearer one (Gemini 3.8 Flash) adds about 20. **Choose the LLM for quality and speed of the first word, not price.** (Savings here are ESTIMATED by scaling DeepSeek's measured token mix; caching is ignored.)

## 8. Embeddings (searching the knowledge base)

We use a local model (MiniLM, 384 numbers per passage). It costs no vendor fee but uses our server's CPU and memory, and it is the weakest of the options for Hindi and Hinglish.

| Option | Price | Notes |
|---|---|---|
| Local MiniLM (today) | 0 vendor fee | English-leaning. |
| Local `multilingual-e5-large` | 0 vendor fee, needs about 1.7 GiB RAM, about 4x slower | Our own test: Hinglish recall 0.79 to 0.93 (see `architecture/10-rag-hardening.md`). |
| Local `BGE-M3` | 0 vendor fee | Best documented for Hindi retrieval in public research (Hindi-BEIR: 47.3 vs 39.9 for e5). Not tested by us. |
| Local Qwen3-Embedding | 0 vendor fee | Top of the public multilingual leaderboard; licence and Hindi retrieval not confirmed. |
| Gemini embedding | about $0.15 per 1M tokens | NOT VERIFIED (third-party summary). |

Cost reality: an average document of 25,000 tokens costs about **Rs 0.31** to embed even on a paid API, and a search query is a few tokens. **Embedding price never matters; quality and server memory do.** Keep local models; evaluate BGE-M3 on real Hinglish questions with `scripts/rag_eval/run_eval.py` when memory allows.

## 9. What the cost of a call-minute becomes with different choices (ESTIMATED from the tables above)

Phone line held at 49 p. Margin is at the current Rs 6/min price after GST and the assumed 2.5% payment fee.

| Stack | LLM | STT | TTS | Phone | Total p/min | Margin | Lowest price for 30% margin |
|---|---|---|---|---|---|---|---|
| A. Today: Deepgram + Bulbul v3 + DeepSeek | 9.9 | 64.3 | 133.6 | 49 | 256.8 | 48.0% | Rs 4.46 |
| B. Sarvam STT instead of Deepgram | 9.9 | 49.0 | 133.6 | 49 | 241.5 | 51.1% | Rs 4.19 |
| C. B + Bulbul v4 Flash at the regular price | 9.9 | 49.0 | 89.1 | 49 | 197.0 | 60.1% | Rs 3.42 |
| D. B + v4 Flash at the promo price (ends 12 Nov) | 9.9 | 49.0 | 44.5 | 49 | 152.4 | 69.1% | Rs 2.65 |
| E. C + Sarvam 105B instead of DeepSeek | 5.9 | 49.0 | 89.1 | 49 | 193.0 | 60.9% | Rs 3.35 |
| F. Soniox STT + Bulbul v3 | 9.9 | 16.8 | 133.6 | 49 | 209.3 | 57.6% | Rs 3.64 |
| G. Soniox STT + Bulbul v4 Flash regular | 9.9 | 16.8 | 89.1 | 49 | 164.8 | 66.6% | Rs 2.86 |
| H. G + Sarvam 105B | 5.9 | 16.8 | 89.1 | 49 | 160.8 | 67.4% | Rs 2.79 |

The phone line then becomes the second biggest cost (49 of 160 to 197 paise). It is the next thing to look at once the voice and the ears are cheaper: Plivo's volume pricing, or fewer wasted seconds on short calls.

## 10. How to try a new model safely (the checklist)

1. **Price first, on paper.** Take the vendor's price, convert to paise per call-minute with the numbers in section 3 (445 characters, 1 audio minute), add it to `STACKS` in `scripts/finance/unit_economics.py`, run the script.
2. **Tell the cost engine the price.** Add the model's rate in `api/services/billing/costs.py` (`_DEFAULTS`) or the `BILLING_PROVIDER_PRICES` environment variable. Until then the call is listed as "unpriced" and its cost looks too low.
3. **Quality on our own audio.** Record or take 30 to 50 real Hindi and Hinglish phone-quality clips. For STT, the harness in `evals/stt` already compares providers (Deepgram and Speechmatics are written; a Sarvam or Soniox provider file is a small addition). For TTS, listen to the same 20 sentences, including numbers, names and addresses.
4. **Speed.** Measure time to first word (STT), first token (LLM) and first audio (TTS); a voice agent feels slow above about one second of silence.
5. **One test call on a test organization**, then compare the stored `cost_info` with the vendor's usage page the next day. If they differ by more than a few percent, find out why before real customers use it.
6. **Check the fine print**: promo deadlines (Sarvam v4 Flash 12 Nov, Gemini 3.8 Flash 31 Dec 2026), minimum monthly commitments, rate limits and concurrent-call limits, where audio is stored (India data-protection rules), GST treatment (ask the CA).
7. **Switch for new organizations or one workflow first**, never all customers at once, and keep the old model as a fallback.

## 11. What is still unknown

- Real invoices from every vendor (all numbers above are list prices plus our own counting).
- Hindi / Hinglish accuracy of Soniox, Sarvam STT and AssemblyAI against Deepgram on our own calls.
- Voice quality and latency of Bulbul v4 Flash; whether callers notice the difference.
- Prices not read: Google (Chirp 3 STT and TTS), Azure TTS, OpenAI (TTS, mini models, embeddings), Groq official table, Voyage and Cohere embeddings.
- Plivo volume pricing and the exact billed seconds per call (not stored today).

Sources read on 2026-11-04: [Sarvam API pricing](https://www.sarvam.ai/api-pricing), [Deepgram pricing](https://deepgram.com/pricing), [Soniox pricing](https://soniox.com/pricing), [Soniox Hindi](https://soniox.com/speech-to-text/hindi), [AssemblyAI pricing](https://www.assemblyai.com/pricing), [ElevenLabs API pricing](https://elevenlabs.io/pricing/api), [Cartesia pricing](https://cartesia.ai/pricing), [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing), [Google AI Studio pricing](https://aistudio.google.com/docs/pricing), [Hindi-BEIR](https://arxiv.org/pdf/2408.09437). Anything marked NOT VERIFIED came only from search-result summaries on third-party sites.
