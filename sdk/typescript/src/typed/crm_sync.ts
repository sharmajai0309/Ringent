// GENERATED — do not edit by hand.
//
// Regenerate with `npm run codegen` against the target Ringent backend.
// Source of truth: the backend's model-backed node-spec catalog served
// from `/api/v1/node-types`.


/**
 * After each call, create or update the customer in your CRM and log the call on it
 *
 * LLM hint: CRM Sync is a post-call export. It finds the customer by phone number in HubSpot, LeadSquared or Zoho CRM (creating them if missing) and adds a note with the outcome, summary, extracted variables and recording link. It does not participate in the conversation graph and should not be connected to other nodes.
 */
export interface Crm_sync {
    type: "crm_sync";
    /**
     * Short identifier for this CRM export.
     */
    name?: string;
    /**
     * When false, calls are not sent to the CRM.
     */
    crm_enabled?: boolean;
    /**
     * Which CRM to update.
     */
    crm_provider?: "hubspot" | "leadsquared" | "zoho";
    /**
     * HubSpot: private app access token (scopes crm.objects.contacts.read/write). LeadSquared: access key. Zoho: refresh token from a Self Client (scope ZohoCRM.modules.ALL).
     */
    crm_api_key?: string;
    /**
     * LeadSquared: secret key. Zoho: client secret.
     */
    crm_api_secret?: string;
    /**
     * Zoho: client ID of the Self Client.
     */
    crm_client_id?: string;
    /**
     * LeadSquared: your API host, e.g. api-in21.leadsquared.com. Zoho: data center domain, e.g. in, com, eu (default in).
     */
    crm_region?: string;
    /**
     * Skip calls that were not answered (busy, no answer, failed).
     */
    crm_only_connected?: boolean;
    /**
     * Comma-separated dispositions to sync, e.g. interested,callback_requested. Leave empty to sync every call.
     */
    crm_dispositions?: string;
}

/** Factory — sets `type` for you so you don't repeat the discriminator. */
export function crm_sync(input: Omit<Crm_sync, "type">): Crm_sync {
    return { type: "crm_sync", ...input };
}
