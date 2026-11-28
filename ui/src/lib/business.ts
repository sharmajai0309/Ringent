// The business (a gym, a real-estate office...) the signed-in user is working in. One account can
// hold several. The id lives here, outside React, so the API client can attach it to every
// request; BusinessContext keeps the list and tells the pages when it changes.

const STORAGE_KEY = "ringent.business";

let active: number | null = null;

export function getActiveBusinessId(): number | null {
    return active;
}

export function setActiveBusinessId(id: number | null): void {
    active = id;
    try {
        if (id === null) window.localStorage.removeItem(STORAGE_KEY);
        else window.localStorage.setItem(STORAGE_KEY, String(id));
    } catch {
        // Private windows and blocked storage: the choice just won't be remembered.
    }
}

export function storedBusinessId(): number | null {
    try {
        const raw = window.localStorage.getItem(STORAGE_KEY);
        const id = raw ? Number(raw) : NaN;
        return Number.isInteger(id) && id > 0 ? id : null;
    } catch {
        return null;
    }
}

export const TEMPLATE_NAMES: Record<string, string> = {
    gym: "Gym",
    real_estate: "Real estate",
};

export function templateName(key: string | null | undefined): string {
    return key ? (TEMPLATE_NAMES[key] ?? key) : "General";
}

/** Where a business opens: its own dashboard when it has a template, the shared CRM otherwise. */
export function businessHome(templateKey: string | null | undefined): string {
    if (templateKey === "gym") return "/crm/gym";
    if (templateKey === "real_estate") return "/crm/estate";
    return "/crm";
}

export type Business = {
    id: number;
    name: string;
    slug: string;
    template_key: string | null;
    status: string;
    created_at: string;
};
