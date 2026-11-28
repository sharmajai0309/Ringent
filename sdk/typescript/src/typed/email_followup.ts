// GENERATED — do not edit by hand.
//
// Regenerate with `npm run codegen` against the target Ringent backend.
// Source of truth: the backend's model-backed node-spec catalog served
// from `/api/v1/node-types`.


/**
 * After the call, email the call details (for example a new booking) to you or your team
 *
 * LLM hint: Email Follow-up is a post-call action. It emails the call's details (who called, the values gathered during the call, the outcome) to a fixed address, typically the business owner. It does not participate in the conversation graph and should not be connected to other nodes.
 */
export interface Email_followup {
    type: "email_followup";
    /**
     * Short identifier for this email.
     */
    name?: string;
    /**
     * When false, no email is sent.
     */
    email_enabled?: boolean;
    /**
     * The email address that receives the call details.
     */
    email_recipient?: string;
    /**
     * Email subject. Call values such as {{customer_name}}, {{disposition}} or {{gathered_context.<variable>}} are filled in.
     */
    email_subject?: string;
    /**
     * Skip calls that were not answered (busy, no answer, failed).
     */
    email_only_connected?: boolean;
    /**
     * Comma-separated dispositions that trigger the email, e.g. qualified. Leave empty to send after every call.
     */
    email_dispositions?: string;
}

/** Factory — sets `type` for you so you don't repeat the discriminator. */
export function email_followup(input: Omit<Email_followup, "type">): Email_followup {
    return { type: "email_followup", ...input };
}
