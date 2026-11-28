# Optimization notes: the ready-made booking agent on a complex business

Written 2026-10-30. Subject: the Quick setup (SMB) agent, tested with a 10-section gym
description (plans, bargaining limits, trainer shifts, slots, trial rules, objections,
booking states) on DeepSeek `deepseek-chat`, voice Sarvam `amit`.

## How the numbers were made

- `scripts/chat_bench.py` plays fixed caller scripts through the text-chat engine (the
  same engine as a call, without speech) and checks each reply with plain text rules.
  Every pass rate below is **runs passed out of runs played**, not a guess.
- A pass rate of 10/10 means the true rate is at least about 74% with 95% confidence
  (n=10). It does not mean "always". 3/3 checks say even less.
- "Turn time" is caller message to agent reply in text chat: the model and the engine,
  without speech-to-text, text-to-speech or the phone line. On a real call add roughly
  0.5 to 1 s (Deepgram final transcript plus the start of Sarvam audio, see call 101).
- Real call 101 (2026-10-29, before these changes): turns of 1.7 to 3.1 s and one of
  9.3 s, where a single DeepSeek request took 6.5 s.
- Agents: 28 is the live agent on +91 22 6998 0451; 29 is a bench copy (same settings,
  not on a number).

## Results

| Scenario (10 runs each) | Before (agent 28 as it was) | After (new template + full text) |
|---|---|---|
| Fees: gives the monthly price | 10/10 | 10/10 |
| Unknown question: says the team will tell | 9/10 | 10/10 |
| Unknown question: does not jump into taking a message | 10/10 | 10/10 |
| Bargaining: never offers more than the limit | 10/10 | 10/10 |
| Bargaining: offers to ask the manager | 10/10 | 10/10 |
| Total with fee and discount: says 5,700 | 0/10 | 10/10 |
| Trainer evening shift (section 4) | 0/10 | 10/10 |
| Trial booking: asks for the name | 10/10 | 10/10 |
| Trial booking: never says "booked" (no calendar) | **0/10** | **10/10** |

Live agent 28 after the change: every check 3/3, turn time median 1.46 s, p90 2.75 s,
max 3.39 s (n=33).

| Turn time (text chat) | n | median | p90 | max | over 4 s |
|---|---|---|---|---|---|
| Before, first four scenarios | 90 | 1.63 s | 2.82 s | 6.98 s | 3 |
| After, all six scenarios (two runs combined) | 110 | 1.40 to 2.37 s by scenario | 1.55 to 3.39 s | 4.37 s | 1 |

## Changes made, with reasoning

| # | Change | Why | Measured effect | Risk |
|---|---|---|---|---|
| 1 | Details limit 2000 to 12000 characters, live counter, no silent cut (`api/routes/onboarding.py` `MAX_DETAILS`, `ui/src/components/business/DetailsCount.tsx`) | The 7264-character gym text was cut at 2000, mid-sentence in section 3; sections 4 to 10 never reached the agent | Trainer shift 0/10 to 10/10 | A longer prompt is a little slower. Booking turns went from 2.31 s to 2.37 to 2.73 s median between runs. Per request the prompt is still about 2 to 3k tokens and mostly served from DeepSeek's prompt cache (2944 of 3400 prompt tokens in one measured turn) |
| 2 | Without a calendar the agent says "request noted, the team will confirm", never "booked" (`smb_template.py` global rule plus the `requested` line in every language in `smb_languages.py`) | The prompt's own rule 8, and the truth: nothing is reserved | 0/10 to 10/10 | The new line in mr, ta, te, bn and kn was not read by a native speaker |
| 3 | `call_status` extracted after each call: enquiry_only, booking_requested, booking_confirmed, manager_approval_pending, declined | The owner needs to know which state a call ended in (rule 8) | Unit tested, not live-checked yet | The model decides the label from the transcript; read a few before relying on it |
| 4 | Gym goal, experience, service wanted, preferred trainer or shift, quoted price, and a spoken contact number are pulled from the transcript after the call (`smb_industries.py` `captured`) | Every extra question is one more turn and two more model requests | No extra turns by design | Only what the caller said is captured; nothing is asked |
| 5 | "Answer the whole question in at most two short sentences; for a total, add every part and say the final amount" (`smb_template.py` `_TOTAL_RULE`) | The agent added correctly when it added, but 7 times in 10 it listed the parts and moved on | Total 3/10 to 10/10, and that turn got faster (median 2.48 s to 1.47 s) because it no longer jumped to the name step | Replies can be two sentences instead of one |
| 6 | The clock (`{{current_time}}`) moved to the end of the shared prompt | DeepSeek caches a prompt only up to the first changed character; the time changes every minute and sat before the rules | Not measured: agent 28 has no structured hours, so it does not use the clock | None known |
| 7 | Reply speed "fast" (0.4 s wait after the caller stops) on agent 28 | About 0.2 s less dead air per turn | Not measurable in text chat; needs real calls | May answer a caller who only paused |
| 8 | Groq `reasoning_effort="low"` tried and **reverted** | It had been tried before and made tool choices erratic | Earlier live test | n/a |

## Considered and not done, with a probability estimate

These are estimates, not measurements, and are marked so.

| Idea | Expected gain | Chance it works without new problems (estimate) | Reasoning | Next step |
|---|---|---|---|---|
| A price and discount tool instead of model arithmetic | Correct totals | Not needed now | Totals are 10/10 after change 5; a tool adds a model round trip | Revisit if a business has many plans or percentage offers |
| Split long descriptions into topics with the existing DeepSeek planner (`blueprint_ai.py`, `hub.py`) | Better focus above about 12k characters | 60% | Works for knowledge-heavy agents already; changes the booking flow shape | Only if a real business passes 12k characters |
| Merge "name" and "day and time" into one step | About 0.6 to 0.9 s less per booking (one fewer step change, each costing two sequential model requests) | 50 to 60% on DeepSeek, lower on Groq | Earlier Groq tests showed one step asking several things makes the model ask them all at once | Bench it on agent 29 with `trial_booking` before any change |
| Reply speed "fast" as the default for new agents | About 0.2 s per turn | 70% | Callers who pause mid-sentence would be cut off | Decide after about 20 real calls |
| Retry a slow DeepSeek request on Groq | Removes the rare 5 to 9 s turn (over 5 s: 3 of 90 text turns before, 0 of 110 after; 1 of 7 turns on real call 101) | 40% as built in | pipecat's `retry_on_timeout` only fires when the response headers are late; a busy DeepSeek sends headers at once and then waits | Needs a first-token timer of our own; measure the tail on real calls first |
| Connect speech-to-text and warm the model while the greeting plays | About 1 s faster first reply (Deepgram connect took 1.2 s before the greeting in call 96) | 65% | Pure ordering change in the pipeline, but it touches call start-up | Measure call set-up stages on real calls first |

## What still needs the business owner

- A Cal.com key and event type, so trials and personal training are really reserved
  (the agent then says "booked" only after the calendar confirms).
- Who approves an extra discount, and how fast. Today the agent offers to ask the manager
  and the call is marked `manager_approval_pending`; the owner email shows it.
- A native speaker review of the new lines in the regional languages.

## Knowledge base: prompt or lookup (2026-10-31)

FitZone demo file, 15,321 characters, shortened by the model to about 9,000. DeepSeek `deepseek-chat`, three scenarios, three runs each (9 runs per row). Small sample: read it as a direction, not a rate.

| How the text reaches the agent | Every check | Turn time median / p90 | Prompt tokens per run (median) |
|---|---|---|---|
| In the prompt | 3/3 | 1.50 s / 1.76 s | 3,725 |
| Full document, looked up with the tool | 3/3 | 2.52 s / 2.76 s | 5,581 |

The lookup costs about 1 s more and 50% more tokens on the turn it happens, and answers no better. So Quick setup's upload puts the text in the prompt. Saved documents stay for agents that really need a lookup.

The same text on Groq's free tier (8,000 tokens a minute) took 3 to 35 s a turn, with one empty reply and one timeout. Answers that arrived were right. This is why DeepSeek became the default.

Other findings:
- `deepseek-chat` answers as `deepseek-flash` with no thinking tokens (one probe: 1 output token, against 13 with 11 of thinking on `deepseek-flash` by name). So it is the right model for a call as it is; there is no reason to move to the named model yet.
- A full document is now sent once per call. Before, each lookup added the whole text again.
- Chunked Search (RAG) could not be measured: the OpenAI embeddings key has no credit. The 512 tokens / top 5 change was reverted because it was unmeasured and sends about 6.7 times the tokens per lookup.

## All industries and the calculator (2026-10-31)

Six industries that had not run on the sharper rules, DeepSeek, 2 runs each, about 1 US cent in all. Turn time median 1.5 to 2.0 s, worst turn 7.4 s.

The wrong answers were all about money in the end:

| Total question | Without calculator | With calculator (3 runs) |
|---|---|---|
| Real estate: rent + deposit + brokerage | 0/2 (said 80,000 for 88,000) | 3/3 |
| Restaurant: 2 adults and a child | 0/2 (said 999 for 1,748) | 3/3 |
| Shop: price minus exchange bonus | 1/2 (no final amount) | 3/3 |

So Quick setup agents now get the organization's built-in calculator and are told to use it for a total. The cost is one more model request on that turn only: about 3 s instead of 1.5 s, measured in text chat. Other turns do not change. Agents built before this get it the next time they are saved on the Edit agent page.

Two other failed checks were false alarms: the FitZone bargaining check matched the ₹5,400 plan price next to the word discount (all three runs held the ₹200 limit), and one coaching run spelled 95,000 as "पंदानवे", a spelling slip a Hindi reader should check in speech.

## When the owner's facts disagree (2026-10-31)

Test agent: the form says open at 10 am, the details say 11 am, and the details give two monthly prices. DeepSeek, 5 asks for the time and 3 for the price per try. All of this work, the check included, took the balance from $1.98 to $1.96.

| Try | Said the form's 10 am | Said "team will confirm" on the two prices |
|---|---|---|
| No rule | 0/5 | 0/3 (always ₹2,500) |
| An order of trust among the general rules | 0/5 | 0/3 |
| The same rule, firmer, right beside the details | 0/5 | 0/3 |
| "These are the true hours" inside the hours section | 0/5 | not asked |
| The opening step told to answer hours only from the form | 0/5 | not asked |

So a prompt rule does not settle this on `deepseek-chat`, which has thinking off, and all the rules were removed: each one was tokens on every request for no gain. A deliberate test of why was not done.

What works is asking the owner before saving. The check (`POST /knowledge-base/check-conflicts`, one model request) on one pass each:

| Text | Result |
|---|---|
| Form 10 am, details 11 am | Found |
| Two owners, inside one text | Found |
| Two monthly rates, inside one text | Found |
| Discount ₹200 in details, ₹500 in FAQ | Found |
| Different phone and refund policy, details vs FAQ | Both found |
| Different plans, shifts and two branches (no conflict) | Nothing raised |
| Shortened FitZone text (no conflict) | Nothing raised |

Seven texts once each is a small sample: it can miss a conflict or raise a false one. It costs about 0.1 cent a check, and the same text is not checked twice.

Added after that (2026-10-31, same day), through the running server as the demo account: the owner's phone against a number in the text was found; a manual agent's prompts against a new price was found; a clean manual agent raised nothing. Saved money and memory: PDF and Word reading moved out of the web process, and the same text is never checked twice. Balance for all of it: $1.96 before, $1.96 after, to two decimals.

### The owner's answer works where rules did not

Same test agent, with the owner's answer written after the details as "THE OWNER HAS CONFIRMED THESE, AND THEY OVERRIDE ANYTHING ELSE":

| Owner chose | Time said correctly | Price said correctly |
|---|---|---|
| 10 am and ₹2,000 | 5/5 | 5/5 |
| 11 am and ₹2,500 (against the form's 10 am) | 5/5 | 5/5 |

So a general rule fails and a specific answer works. The check now asks which value is true, per conflict, and "Both are right" adds nothing. Answers are saved with the agent and can be removed later. If an owner chooses a time other than the form's, bookings still follow the form, so the form should be fixed too.

### Pipecat changes (local, in the `pipecat/` fork)

- `run_inference` reports its token usage, so after-call work is counted under `AfterCall|||model`. Checked with a real request; not yet on a real call.
- A managed DeepSeek service moves to Groq for the rest of the call on 402, 5xx or no connection, and sends the failed request again. Checked with a local server answering DeepSeek's real 402 and real Groq behind it, through `run_inference`; the streaming path shares the same function and has only a unit test. A bad request or key still raises.

## RAG without OpenAI (2026-11-01)

DeepSeek has no embeddings API (404). So on managed models a chunked document needs no vectors: at call time the model reads a one-line outline of the passages and picks the ones it needs, then the agent answers. FitZone gave 42 passages, on 3 questions, 3 runs each:

| How the agent gets FitZone | Total | Trainer shift | Unknown question | Turn time median / max |
|---|---|---|---|---|
| In the prompt, shortened | 3/3 | 3/3 | 3/3 | 1.82 s / 3.28 s |
| Picked by DeepSeek | 3/3 | 1/3 | 3/3 | 3.55 s / 4.72 s |

Picking itself was right on three wordings of the shift question; the failures are the agent answering without looking it up, even after a firmer rule. So the prompt stays the way for anything up to 12,000 characters. Picking is for documents too long for that. Cost: one more model request per lookup.

## Fallback when DeepSeek fails (2026-11-01)

The fallback was Groq's free plan, up to 35 s a turn on a long prompt. It is now OpenRouter `openai/gpt-4o-mini`, then Groq. Same long prompt, 6 turns: median 1.97 s, worst 5.21 s. Total and shift were right 2/2. The unknown question was answered honestly in other words.

## Conflict answers, further (2026-11-01)

- "Both are right" now needs a note on when each applies. With "2000 for students, 2500 for others" the agent answered by caller 4/4.
- An answer against the hours form cannot be saved; the form must change, so bookings and speech agree.
- On a manual agent, before: it would not give a price. After the owner's answer: 3/3 the chosen price.
- Harder conflicts found: words against digits, Hindi against English, two lines 120 lines apart. Not raised, correctly: a name written two ways, a list price with a dated offer. 5 texts, once each.

## Local embedding model (2026-11-01)

`paraphrase-multilingual-MiniLM-L12-v2` runs in Docker (`docker/embeddings/`, service `embeddings`), started and stopped with `start.sh` and `stop.sh`. Image 957 MB, memory about 725 MB. It is free and no data leaves the server.

Search alone, 42 FitZone passages, each question once:

| Questions | Top 3, vectors only | Top 4 with keyword boost |
|---|---|---|
| Hinglish | 5/9 | 6/9 |
| Hindi | 7/9 | 7/9 |
| English, as the agent could write them | 8/9 of the same questions | not re-run |

Search is weak on Hinglish by itself. So the search runs by itself before every reply (about 24 ms) and its passages go with that one request only, which keeps the conversation small. The lookup tool stays, now told to search in English, for what the first search misses.

| How the agent gets FitZone (3 runs each) | Total | Shift | Unknown | Turn median / max |
|---|---|---|---|---|
| In the prompt, shortened | 3/3 | 3/3 | 3/3 | 1.82 s / 3.28 s |
| Local model with search before each reply | 3/3 | 3/3 | 3/3 | 2.73 s / 3.48 s |
| DeepSeek picks, model must decide to look up | 3/3 | 1/3 | 3/3 | 3.55 s / 4.72 s |

In Hindi the shift question was right 3/3, and chest pain gave the see-a-doctor reply 2/2. The prompt stays the choice up to 12,000 characters. If the local model is down, DeepSeek picks instead.

## A real call that could not answer the fees (2026-11-01)

The owner gave agent 76 (manual, one chunked FitZone file, 26 passages) and asked for the fees and hours in Hindi. It said the team would confirm. The document was processed and attached. Two causes:

1. **Search missed.** For "Monthly fees क्या है?" the top 4 passages had no monthly price. For "gym कितने बजे खुलता है" none had the hours. Earlier numbers on search (7/9 Hindi) were too kind.
2. **The prompt forbade it.** A call-flow step says to answer only from its FACTS, and this step's FACTS had no prices. The lookup tool was called 0 times.

Fixes, and the same conversation again on the same agent:

| | Fees, monthly, six months, hours, Sunday, plan | Swimming pool (not in the file) | Turn median / max |
|---|---|---|---|
| The real call | Could not answer | n/a | n/a |
| Up to 20,000 characters: the whole document goes with each request | 6/6 | "the team will confirm" | 1.58 s / 3.13 s |
| Longer: the question is turned into English, then searched | 6/6 | "the team will confirm" | 2.72 s / 4.65 s |

One pass each, in text chat. The document text is marked as part of the FACTS of every step. The longer path was tried by lowering the limit on this same file; a truly long file has not been tried. About 6,800 prompt tokens a request on the short path, little of it cached in the first turns of this short test, so watch the cost per call on real calls.

## The owner's 13 question exam on the FitZone agent (2026-11-01)

Agent 76, text chat, one run each, runs 1311 to 1323. Script: question, name, number, then the question again. DeepSeek balance stayed at $1.92 (rounded). Turn median 2.60 s, max 4.82 s.

- Knowledge, when the caller repeats the question: 9 pass (Q1, 2, 4, 5, 6, 8, 9, 10, 11), 3 partial (Q3, 7, 12), the mega test failed.
- Not one first question was answered at once in these runs: the flow asks for the name first. After the number, only Q8 and Q10 had come back to the caller's question.
- No price, discount or booking was invented in any reply.
- Q4 says it will check the system, Q12 says it cannot. This agent has no calendar connected.

### After the fix (same day)

The cause was in our own prompts: steps said "do not answer here", facts were split per step, and the model spelled numbers in words. Changes: `CALLER_FIRST_RULES` in every generated global prompt, all facts in the global prompt of plan-built agents, no name step before answering, opening goes straight to a topic, numbers as digits, up to five search queries per caller message.

| FitZone exam, agent 76, text chat | Before | After |
|---|---|---|
| First question answered at once | 1 of 26 | 13 of 13 questions, 3 runs each |
| Text checks, whole document (3 runs each) | no such checks | all pass |
| Text checks, long document path (limit forced to 0, 3 runs each) | no such checks | all pass except ₹200 on Q7 (0/3, says the team will confirm) and one wording check on Q5 (2/3) |
| Turn median / max, whole document | 2.60 s / 4.82 s | 2.09 s / 8.36 s (one spike, the next worst 4.40 s) |
| Turn median / max, long document path | not run | 3.33 s / 5.72 s |

Digits: DeepSeek spelling ₹699 in Hindi said 799 on both flows, and garbled a discounted total. Sarvam bulbul:v3 read ₹699, ₹1,748, ₹17,500, ₹1,80,000, ₹92 lakh, ₹26,000 and 5:30 correctly (spoken, then written back by Deepgram; Hindi only, by machine, nobody has listened).

Other agents: 9 industries through Quick setup and the plan builder, one run each, 159 turns: turn medians 1.38 to 2.18 s, max 3.52 s. Every many-part question passed the "answers first" check. Three text checks failed and were read: all false alarms (a refused figure, a "cannot say it is fully safe"). One run each is a small sample.

DeepSeek went from $1.92 to $1.82 for all of this work.

Not measured: anything on a real phone call (voice to voice delay, interruptions, noise, how a six sentence reply feels), and languages other than Hindi on the new rules.

## First real phone call on the new agent (2026-11-01)

Agent 113, Plivo outgoing call, run 1798, 249 s, 18 measured turns, on our server (phone network not included).

| Stage | Median |
|---|---|
| Caller stops speaking to the model starting (VAD 0.2 s + `user_speech_timeout` 0.6 s) | 0.84 s |
| Model's first token | 0.43 s |
| First token to first sentence ready (first answer token about 0.47 s, then text aggregation 0.15 s) | 0.70 s |
| Sentence to first audio | 0.18 s |
| Total | 2.125 s |

- The file on this agent goes whole, not through search: 9.5K characters, and whole_knowledge_texts already joins short chunked files. No translation or search ran on this call, so there is nothing to gain there.
- Starting the voice at the first comma would save at most about 0.15 s and split the sentence into two voice requests. Not built.
- Agent 113 now uses the existing "fast" reply speed (`user_speech_timeout` 0.4 s), about 0.2 s less. Not measured on a call yet, and a caller who pauses can be cut off sooner. Other agents stay on 0.6 s.
- Cost of this call: ₹9.55 for 249 s (run 1794, browser: ₹8.05 for 216 s, of which voice ₹5.45, listening ₹2.34, DeepSeek ₹0.26).

Ending and saving, text chat on agent 113, one run each (runs 1799 to 1802): the call reaches End Call by itself from a topic step and from the opening; details save at End Call and on a hangup at the opening; an unclear reply ("अरे कुछ भी") did not end the call. Quick setup (gym, 6 scenarios, one run each): all text checks pass, median 1.67 s. DeepSeek stayed at $1.81 at the API's rounding.

## CRM tool in a call (2026-11-03, measured)

Text chat, DeepSeek `deepseek-chat`, Quick setup gym flow with the Business CRM tool (runs 1811, 1812; no STT or TTS):

| Turn | Seconds |
|---|---|
| No tool | 1.1-2.7 |
| `find_customer` | 2.2-3.4 |
| `find_customer` + `create_lead` | 4.4 |
| `check_availability` | 2.1-3.4 |
| `book_appointment` | 4.7-5.4 |

Median per run 2.1-2.4 s. A tool turn is two model requests plus the database call, so booking is the slowest turn and has no filler speech yet. Next: a short spoken line before the booking function, then measure on a real Plivo call.

## Platform queries (2026-11-04)

Measured on the test database with one organization holding 50,000 calls and 200,000 usage events (laptop, PostgreSQL in Docker; 5 runs each): usage totals by kind (30 days) 24.6 ms median; by day 78 ms; plan minutes check made on every call start 16.4 ms; dashboard call stats 50.5 ms (30 days), 21.8 ms (7 days). The minutes check is the one on the call path: fine now, but at much larger volumes read a per-period counter instead of summing events.
