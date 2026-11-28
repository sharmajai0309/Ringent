import type { SignupRequest } from "@/client/types.gen";

/** Who the customer is (api/services/account_type.py). It picks the landing screen and menu, never access. */
export type AccountType = NonNullable<SignupRequest["account_type"]>;

export const ACCOUNT_TYPES: { value: AccountType; label: string; description: string }[] = [
    {
        value: "business",
        label: "I run a business",
        description: "Give us your phone number. We set up the agent, voice and calls, and bill you for usage.",
    },
    {
        value: "developer",
        label: "I build voice apps",
        description: "Use the workflow builder, API keys and your own providers.",
    },
    {
        value: "enterprise",
        label: "Enterprise team",
        description: "Teams, roles, audit log and security controls for a larger organization.",
    },
];

/** What the sidebar calls this account, so the owner can see which kind it is. */
export const ACCOUNT_TYPE_NAMES: Record<AccountType, string> = {
    business: "Business account",
    developer: "Developer account",
    enterprise: "Enterprise account",
};

export function parseAccountType(value: string | null | undefined): AccountType | null {
    return ACCOUNT_TYPES.find((type) => type.value === value)?.value ?? null;
}

/** Add `?type=` to a sign-up link so the form starts on the right card. Other links pass through. */
export function signupHref(href: string, type: AccountType): string {
    return href === "/auth/signup" ? `/auth/signup?type=${type}` : href;
}

/** Where a signed-in user with no agents yet should start. */
export function firstStepPath(type: AccountType | null | undefined): string {
    return type === "business" ? "/setup" : "/workflow/create";
}

/** Menu entries a business account does not need day to day. They stay reachable by URL. */
const HIDDEN_FOR_BUSINESS = new Set(["/campaigns", "/model-configurations", "/tools", "/api-keys"]);

export function isNavItemVisible(type: AccountType | null | undefined, url: string): boolean {
    return !(type === "business" && HIDDEN_FOR_BUSINESS.has(url));
}
