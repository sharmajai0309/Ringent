// GENERATED — do not edit by hand.
//
// Re-exports every typed node interface + factory. Also exports the
// `TypedNode` discriminated-union that `Workflow.addTyped` accepts.

export { type AgentNode, agentNode } from "./agent-node.js";
export { type Crm_sync, crm_sync } from "./crm_sync.js";
export { type Email_followup, email_followup } from "./email_followup.js";
export { type EndCall, endCall } from "./end-call.js";
export { type GlobalNode, globalNode } from "./global-node.js";
export { type Noveum, noveum } from "./noveum.js";
export { type Paygent, paygent } from "./paygent.js";
export { type Qa, qa } from "./qa.js";
export { type StartCall, startCall } from "./start-call.js";
export { type Trigger, trigger } from "./trigger.js";
export { type Tuner, tuner } from "./tuner.js";
export { type Webhook, webhook } from "./webhook.js";
export { type Whatsapp_followup, whatsapp_followup } from "./whatsapp_followup.js";

import type {
    AgentNode,
    Crm_sync,
    Email_followup,
    EndCall,
    GlobalNode,
    Noveum,
    Paygent,
    Qa,
    StartCall,
    Trigger,
    Tuner,
    Webhook,
    Whatsapp_followup,
} from "./index.js";

/** Discriminated union of every generated typed node. */
export type TypedNode = AgentNode | Crm_sync | Email_followup | EndCall | GlobalNode | Noveum | Paygent | Qa | StartCall | Trigger | Tuner | Webhook | Whatsapp_followup;
