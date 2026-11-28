export interface Faq {
  id: string;
  question: string;
  answer: string;
}

// Answers describe behaviour that exists in the product today. Avoid promises about
// accuracy, speed or availability that depend on a customer's own providers.
export const FAQS: Faq[] = [
  {
    id: "coding",
    question: "Do I need to know how to code?",
    answer:
      "No, not for the common path. You describe your business, review the topics the agent will handle and test it in your browser. Connecting a phone line means adding your phone provider's credentials in the app, which is configuration rather than code. Developers can go further with the API and SDKs.",
  },
  {
    id: "models",
    question: "Can I use my own models and API keys?",
    answer:
      "Yes. You can choose the language model, speech-to-text and voice providers and bring your own API keys, or use a speech-to-speech model. Which providers are available is listed in the app's model settings. Where a deployment offers Ringent-managed models, those are billed from your wallet instead.",
  },
  {
    id: "languages",
    question: "Which languages are supported?",
    answer:
      "Hindi, Hinglish and English are the focus, and the defaults are tuned for them. Other languages depend on what your chosen speech-to-text and voice providers support. Recognition quality varies with audio quality and accents, so test with your own callers.",
  },
  {
    id: "test",
    question: "Can I test an agent before connecting a phone number?",
    answer:
      "Yes. Every agent can be tested in the browser by voice, or by chatting with it as text, without a phone line.",
  },
  {
    id: "outbound",
    question: "Can I make outbound calls?",
    answer:
      "Yes. You can place a test call from an agent, or run an outbound campaign against a list of contacts. Calls go out through your own phone provider, and the consent and calling-hour rules that apply to you remain your responsibility.",
  },
  {
    id: "team",
    question: "Can multiple employees manage agents?",
    answer:
      "Yes. A workspace has an owner and can have admins, developers, supervisors and viewers, each with scoped permissions. Admins can review an audit log of changes.",
  },
  {
    id: "self-host",
    question: "Can the platform be self-hosted?",
    answer:
      "Yes. Ringent can be self-hosted with Docker and is released under the BSD 2-Clause licence. When you self-host, you run the infrastructure and supply your own provider keys.",
  },
  {
    id: "billing",
    question: "How are calls billed?",
    answer:
      "From a prepaid wallet, per second of call time, at a per-minute rate shown on the Billing page in the app. You top up the wallet with Razorpay. Your phone provider, and any model providers whose keys you bring, bill you separately.",
  },
  {
    id: "unknown",
    question: "What happens when an agent cannot answer a question?",
    answer:
      "Agents drafted with Plan My Agent are instructed to answer from the facts you gave them and to say a team member will follow up when the answer is not there, instead of guessing. You can also add a callback step or transfer the call to a person.",
  },
];
