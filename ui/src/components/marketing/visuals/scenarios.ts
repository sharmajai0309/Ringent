// Illustrative call scenarios used by the marketing visuals. Every name, number and
// line here is made up for the page: no real customer, store or caller. The
// visuals that render them say so on screen ("Illustrative example").

export interface Turn {
  who: "caller" | "agent";
  text: string;
}

export interface Scenario {
  businessLabel: string;
  agentName: string;
  agentRole: string;
  direction: "Inbound" | "Outbound";
  languages: string;
  timer: string;
  turns: Turn[];
  /** The same call in Hindi. Only the home-page hero offers it (see CallConsole). */
  hindiTurns?: Turn[];
  topics: string[];
  activeTopic: number;
  captured: { label: string; value: string }[];
  outcome: string;
}

export const PHONE_STORE: Scenario = {
  businessLabel: "Example phone store",
  agentName: "Priya",
  agentRole: "Phone store assistant",
  direction: "Inbound",
  languages: "Hindi + English",
  timer: "00:42",
  turns: [
    { who: "agent", text: "Hello! This is Priya. How can I help you today?" },
    { who: "caller", text: "I'm looking for the iPhone 16 Pro Max. Is EMI available?" },
    { who: "agent", text: "Yes, EMI is available. Which bank's card do you use?" },
  ],
  hindiTurns: [
    { who: "agent", text: "Namaste! Main Priya bol rahi hoon. Aapko kis cheez mein madad chahiye?" },
    { who: "caller", text: "Mujhe iPhone 16 Pro Max chahiye. EMI mein mil jayega?" },
    { who: "agent", text: "Ji, EMI ka option hai. Aap kis bank ka card use karte hain?" },
  ],
  topics: [
    "Product availability",
    "Offers and payments",
    "Exchange",
    "Store hours and location",
    "Callback request",
  ],
  activeTopic: 1,
  captured: [
    { label: "Interested in", value: "iPhone 16 Pro Max" },
    { label: "Payment", value: "EMI" },
    { label: "Name", value: "Not given yet" },
  ],
  outcome: "In progress",
};

export const CLINIC: Scenario = {
  businessLabel: "Example clinic",
  agentName: "Aarav",
  agentRole: "Appointment desk",
  direction: "Inbound",
  languages: "English + Hindi",
  timer: "01:08",
  turns: [
    { who: "caller", text: "Can I get a doctor's appointment tomorrow evening?" },
    { who: "agent", text: "Yes, let me check tomorrow's evening slots. Would 5 pm or 6 pm suit you better?" },
    { who: "caller", text: "6 pm works." },
  ],
  topics: ["Book an appointment", "Clinic timings", "Reschedule", "Talk to reception"],
  activeTopic: 0,
  captured: [
    { label: "Preferred day", value: "Tomorrow" },
    { label: "Preferred time", value: "6 pm" },
    { label: "Patient name", value: "Pending" },
  ],
  outcome: "Slot being confirmed",
};

export const REAL_ESTATE: Scenario = {
  businessLabel: "Example real-estate broker",
  agentName: "Kabir",
  agentRole: "Enquiry qualifier",
  direction: "Outbound",
  languages: "English + Hindi",
  timer: "00:57",
  turns: [
    { who: "agent", text: "Hello, you enquired about a 2 BHK flat. Is this a good time to talk?" },
    { who: "caller", text: "Yes, I can talk. My budget is a bit tight." },
    { who: "agent", text: "No problem. Roughly what budget are you thinking of?" },
  ],
  topics: ["Qualify the enquiry", "Site-visit request", "Callback request"],
  activeTopic: 0,
  captured: [
    { label: "Looking for", value: "2 BHK" },
    { label: "Budget", value: "Asking now" },
    { label: "Next step", value: "Site visit (to confirm)" },
  ],
  outcome: "Qualifying",
};
