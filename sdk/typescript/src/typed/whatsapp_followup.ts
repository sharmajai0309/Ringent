// GENERATED — do not edit by hand.
//
// Regenerate with `npm run codegen` against the target Ringent backend.
// Source of truth: the backend's model-backed node-spec catalog served
// from `/api/v1/node-types`.


/**
 * After the call, send the customer an approved WhatsApp template message
 *
 * LLM hint: WhatsApp Follow-up is a post-call action. It sends an approved WhatsApp Business template to the customer's phone number through the WhatsApp Cloud API, filling the template's body variables from the call. It does not participate in the conversation graph and should not be connected to other nodes.
 */
export interface Whatsapp_followup {
    type: "whatsapp_followup";
    /**
     * Short identifier for this follow-up message.
     */
    name?: string;
    /**
     * When false, no message is sent.
     */
    whatsapp_enabled?: boolean;
    /**
     * The WhatsApp Business phone number ID from Meta's WhatsApp Manager.
     */
    whatsapp_phone_number_id?: string;
    /**
     * A permanent system-user access token with whatsapp_business_messaging.
     */
    whatsapp_access_token?: string;
    /**
     * Name of an approved message template.
     */
    whatsapp_template_name?: string;
    /**
     * Language code the template was approved in, e.g. en, en_US, hi.
     */
    whatsapp_language?: string;
    /**
     * One line per template variable, in order ({{1}}, {{2}}, ...). Use call values such as {{customer_name}}, {{disposition}}, {{summary}}, {{recording_url}} or {{gathered_context.<variable>}}.
     */
    whatsapp_body_parameters?: string;
    /**
     * Skip calls that were not answered (busy, no answer, failed).
     */
    whatsapp_only_connected?: boolean;
    /**
     * Comma-separated dispositions that trigger the message, e.g. appointment_booked,interested. Leave empty to send after every call.
     */
    whatsapp_dispositions?: string;
}

/** Factory — sets `type` for you so you don't repeat the discriminator. */
export function whatsapp_followup(input: Omit<Whatsapp_followup, "type">): Whatsapp_followup {
    return { type: "whatsapp_followup", ...input };
}
