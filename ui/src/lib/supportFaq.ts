/** Help-centre answers shown on /support before someone raises a request. No prices are written here:
 *  they change, so the answers point to the Billing and Subscription pages for the current figures. */
export interface Faq {
    topic: "billing" | "calls" | "business" | "knowledge";
    question: string;
    answer: string;
    /** Category pre-selected in the "New request" form when the answer is not enough. */
    category: string;
}

export const FAQ_TOPICS: Record<Faq["topic"], string> = {
    billing: "Billing and plans",
    calls: "Calls and agents",
    business: "Businesses and CRM",
    knowledge: "Knowledge base",
};

export const SUPPORT_FAQ: Faq[] = [
    {
        topic: "billing",
        question: "How are calls charged?",
        answer: "Calls are charged per second from your wallet. Minutes included in your plan are used first; only the minutes beyond them are taken from the wallet. The per-minute price is shown on the Billing page.",
        category: "billing",
    },
    {
        topic: "billing",
        question: "What is the bonus on a top-up?",
        answer: "Bigger top-up packs add bonus credit on top of what you pay. The Billing page lists each pack and the bonus it earns before you pay.",
        category: "billing",
    },
    {
        topic: "billing",
        question: "My payment went through but the wallet did not change.",
        answer: "The wallet is credited when the payment gateway confirms the payment, usually within a minute. Refresh the Billing page. If it still shows the old balance after 10 minutes, raise a billing request with the payment time and amount.",
        category: "billing",
    },
    {
        topic: "billing",
        question: "Wallet or plan: which do I need?",
        answer: "The wallet pays for calls. A plan adds limits (agents, team members, storage), integrations and included minutes for a fixed monthly amount. You can use the wallet alone.",
        category: "billing",
    },
    {
        topic: "calls",
        question: "My agent does not answer calls.",
        answer: "Check three things: the phone number is assigned to the agent (Businesses → your business → Connections), the wallet has a balance, and the plan is active on the Subscription page. If all three are fine, raise a request with a call number from Agent Runs.",
        category: "call_quality",
    },
    {
        topic: "calls",
        question: "How do I report a bad call?",
        answer: "Press New request, choose Call quality, and add the call number shown on Agent Runs. We attach what happened in that call.",
        category: "call_quality",
    },
    {
        topic: "business",
        question: "What is a business workspace?",
        answer: "Each business (a gym, an agency, a clinic) has its own customers, agents, phone numbers and documents inside your one account. Switch between them from the sidebar. Data of one business never shows in another.",
        category: "general",
    },
    {
        topic: "business",
        question: "How do I connect an agent or number to a business?",
        answer: "Open Businesses, choose the business, and use the Connections view to assign agents, phone numbers and documents. Anything not assigned stays unassigned and is not used by any business.",
        category: "agent",
    },
    {
        topic: "knowledge",
        question: "Why does my agent not use my document?",
        answer: "The document must finish processing and be attached to the agent's step. Short documents are read whole; long ones are searched in pieces, so ask in the words the document uses. Check the document status on the Files page.",
        category: "agent",
    },
];
