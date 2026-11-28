# Ringent: what you get (for business owners)

Ringent answers your business phone with a calling agent that talks like a polite receptionist.
It books appointments, takes messages, answers simple questions and tells you what happened.
You do not need to know anything technical.

This file is written in plain words. Status tags used below:

- **Ready**: built and checked by tests.
- **Ready, needs a real-life check**: built and tested, but not yet tried with a real phone call or a real account.
- **Coming soon**: planned, not built yet.

---

## 1. Getting started

| What | How it works | Status |
|---|---|---|
| Create your account | Sign up with email, or with Google or GitHub. It takes three short steps: your account, you and your company, and what your business does. | Ready (Google and GitHub need our login keys to be switched on) |
| Free trial credit | New business accounts can get free call credit once their profile is complete. We decide the amount. | Ready |
| Warning when callers cannot get through | A red box on your Overview says in plain words what is wrong (empty wallet, the agent was switched off, the phone account was switched off, lost call outcomes) and links to the fix. | Ready |
| Setup checklist | On your Overview, a short list of what is left before real callers: agent, number, wallet money, a browser test, your first real call. Optional extras follow: opening hours, email, your phone, FAQ. Each item opens the right page, and the list disappears when you are done. | Ready |
| Quick setup | Four short steps: your business, your phone number, a few extras, review. At the end your number answers calls. Nothing is left to do in another website. | Ready, needs a real-life check with a real Plivo account |
| Safe to repeat | You can run Quick setup again. It updates the same agent. It never creates a second copy and never replaces an agent you built by hand. | Ready |

## 2. Your ready-made agent

Quick setup builds an agent for your kind of business. We have ready-made versions for:
salon, clinic, real estate, restaurant, gym, coaching class, car service, shop and "other".

| What the agent does | Details | Status |
|---|---|---|
| Greets the caller | Says hello with your business name, in a woman's or a man's voice. You pick the agent's name and the language: Hindi, English, Hinglish (Hindi and English mixed, and it answers in English if the caller does), Marathi, Tamil, Telugu, Bengali or Kannada. | Hindi and English: Ready. The others: Ready, new (see below) |
| Books appointments | Asks the name, asks one or two questions that suit your business (for example "which service?"), asks the day and time, repeats it back and confirms. | Ready |
| Real calendar booking | If you connect Cal.com, the agent offers real free times and books into your calendar. | Ready, needs a real-life check |
| Takes a message | A caller who does not want a booking can leave a message or ask for a call back. The agent asks the name and the message. | Ready |
| Knows your opening hours | You set open days, open and close time and holidays. The agent tells callers when you are open and never books a time when you are closed. | Ready |
| Puts callers through to you | Add your own phone number. When a caller asks for the owner, the agent calls you and connects them. If you do not pick up, the agent offers to take a message. | Ready, needs a real-life check |
| Facts about your business | You can write prices, address and rules. The agent only says what you wrote and never invents facts. | Ready |
| Answers common questions (FAQ) | You add questions (for example "Do you take UPI?") and the answers you want given. The agent answers in a sentence, then offers to book. | Ready |

## 3. Telling you what happened

| What | How it works | Status |
|---|---|---|
| Email for every booking and message | Name, day, time or message, sent to your email right after the call. | Ready, needs a real mail service switched on |
| WhatsApp confirmation to the caller | After a booking the caller gets a WhatsApp message. You need a message template approved by Meta. | Ready, needs a real-life check |
| Your dashboard | On the Overview page: calls answered, bookings made and minutes used for the last 7 or 30 days, a bar for each day and your latest calls. Test calls from your browser are not counted. | Ready |
| Every call in one list | Date, caller, length, what was said (transcript) and the recording. | Ready |
| Flag a bad call | One button on a call: "this call went wrong", with a short note. Flagged calls show on your Overview under "Calls to look at". | Ready |

## 4. Changing your agent

| What | How it works | Status |
|---|---|---|
| Edit your agent later | The "Edit my agent" page changes the agent's name, language, details, FAQ, opening hours, your email and your phone number, without doing Quick setup again. Your Plivo number, calendar and WhatsApp stay as they are. | Ready |
| Basic settings you can change | "Longest call" (2 to 20 minutes, so one stuck call cannot use up your wallet) and "How quickly the agent replies" (fast, normal or patient). Every agent always has them; if one is missing or broken, saving the page puts it back. | Ready |
| Delete agents | "Delete" on the Agents page asks for your password. To delete several, tick them and choose "Delete selected": one password covers all of them, and with folders you delete from one folder at a time. An agent leaves your list and moves to Settings, "Deleted agents". You can restore it there for 30 days; after that it is removed for good, together with its call history and recordings. An agent that answers a phone number cannot be deleted until you move the number to another agent. An agent that one of your campaigns still uses is kept until the campaign is removed. | Ready |
| Test before real callers | The "Test my agent" button on Overview lets you talk or chat with your agent in the browser. | Ready |

## 5. Phone numbers

| What | How it works | Status |
|---|---|---|
| Use your own Plivo number | Give your Plivo Auth ID, Auth Token and number. Ringent checks the number is yours and connects it. | Ready, needs a real-life check |
| More providers | Twilio, Vonage, Telnyx, Exotel, Vobiz, Cloudonix and Asterisk can be set up on the Telephony page. | Ready (not tested with real accounts) |
| Buy a number inside Ringent | Search, buy and manage numbers without leaving Ringent. India needs business papers (KYC). | Coming soon, waiting for our telephony partner's answers |

## 6. Money

| What | How it works | Status |
|---|---|---|
| Prepaid wallet | Add money with Razorpay. Each call is charged per minute from the wallet. You see every charge. | Ready, needs a real payment test |
| Low balance warning | A warning on the wallet card and an email when you have about 10 minutes left, and again when calls start being refused. | Ready |
| Plans and prices | Not decided yet. Today there is only the wallet with a per-minute price. | Coming soon |

## 7. Your team and your account

| What | How it works | Status |
|---|---|---|
| Team members | Invite people with a role. Each role can only do what it should. | Ready |
| Change history | A list of who changed what. | Ready |
| Account type | Business, developer or enterprise. It changes the start screen and the menu. | Ready |
| Company details | Company name, phone and business type, editable in Settings. | Ready |

## 8. For bigger needs (optional)

You do not need these to start. They are there when you grow.

- **Build your own agent** step by step on a canvas (greeting, questions, tools, goodbye), or describe it in words and let Ringent draw it.
- **Outbound calling campaigns**: upload a list of numbers and the agent calls them, with a do-not-call list.
- **Tools**: call your own system, transfer to a person or another agent, book in a calendar, connect other apps.
- **Knowledge files**: upload documents the agent can read.
- **Put the agent on your website** as a call or chat button.
- **Reports and recordings** of every call, and call quality checks (QA).
- **Connect to other software** with web links (webhooks), CRM, WhatsApp and email.

## 9. Safe and private

- Your calls and data belong to your company account and are not shown to other companies.
- Passwords are stored in a scrambled form. Sign-in tries are limited.
- A platform admin approves new companies.
- If your sign-in stops being valid, you are signed out and asked to sign in again.

## 10. Limits you should know

- When a call cannot be taken (empty wallet, agent switched off, all lines busy), the caller hears one short polite sentence in English ("Sorry, we cannot take your call right now. Please try again later.") and the call ends. They never hear anything about wallets, plans or settings. The sentence is not translated yet.

- Hinglish, Marathi, Tamil, Telugu, Bengali and Kannada are new. Their fixed sentences (greeting, confirmation, goodbye) have not been read by a native speaker yet, so try your agent in the browser first. Gujarati, Malayalam and Punjabi are not offered yet because our listening service does not support them well.

- The agent follows its script: it books, takes messages, answers what you wrote and passes calls to you. It does not take payments.
- If the agent is not sure, it takes a message instead of guessing.
- Indian phone numbers need KYC papers (company registration and GST) from the phone company.
- Calls need a good internet connection on our side; we run in India for speed and rules.
