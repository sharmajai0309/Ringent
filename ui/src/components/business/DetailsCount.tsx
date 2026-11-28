/** Matches MAX_DETAILS on the server (api/routes/onboarding.py). */
export const MAX_DETAILS = 12000;

/**
 * Length under the "what the agent may tell callers" box. The box itself has no
 * maxLength on purpose: a browser cuts a long paste silently, and the agent then
 * misses half the business's rules without anyone noticing.
 */
export function DetailsCount({ length }: { length: number }) {
    const over = length - MAX_DETAILS;
    return (
        <p aria-live="polite" className={`text-xs ${over > 0 ? "font-medium text-destructive" : "text-muted-foreground"}`}>
            {over > 0
                ? `${over.toLocaleString("en-IN")} characters too long. Shorten it to ${MAX_DETAILS.toLocaleString("en-IN")} to continue.`
                : `${length.toLocaleString("en-IN")} / ${MAX_DETAILS.toLocaleString("en-IN")} characters`}
        </p>
    );
}
