import { client } from "@/client/client.gen";

/** Thin typed access to the platform endpoints (plans, usage, support, platform admin).
 *  Errors carry the server's message so a limit or a refusal reads as what it is. */
export async function api<T>(
    method: "GET" | "POST" | "PUT" | "PATCH",
    url: string,
    options: { query?: Record<string, string | number | undefined>; body?: unknown } = {},
): Promise<T> {
    const query = Object.fromEntries(Object.entries(options.query ?? {}).filter(([, v]) => v !== undefined && v !== ""));
    const call = { url: `/api/v1${url}`, query, body: options.body, headers: options.body !== undefined ? { "Content-Type": "application/json" } : undefined };
    const response = await (method === "GET" ? client.get(call) : method === "POST" ? client.post(call) : method === "PUT" ? client.put(call) : client.patch(call));
    if (response.error !== undefined || !response.response?.ok) {
        throw new Error(messageFromError(response.error) ?? `Request failed (${response.response?.status ?? "no answer"})`);
    }
    return response.data as T;
}

export function messageFromError(error: unknown): string | null {
    const detail = (error as { detail?: unknown } | undefined)?.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
    return null;
}

/** Paise to a rupee amount. An amount with no known rate is "—", never ₹0. */
export function rupees(minor: number | null | undefined, currency = "INR"): string {
    if (minor === null || minor === undefined) return "—";
    return new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: 2 }).format(minor / 100);
}

export function minutes(seconds: number): string {
    return `${Math.round((seconds / 60) * 10) / 10} min`;
}

export interface Snapshot {
    plan: { code: string; name: string; price_minor: number | null; currency: string; interval: string } | null;
    status: string;
    in_force: boolean;
    trial_ends_at?: string | null;
    current_period_end?: string | null;
    cancel_at_period_end?: boolean;
    provider?: string;
    limits: Partial<Record<"agents" | "team_members" | "call_minutes" | "included_minutes" | "storage_mb", number>> & { integrations?: string[] };
    used: Record<"agents" | "team_members" | "call_minutes" | "included_minutes" | "storage_mb", number>;
}

export const METERS: { key: keyof Snapshot["used"]; label: string; unit: string }[] = [
    { key: "agents", label: "Agents", unit: "" },
    { key: "team_members", label: "Team members", unit: "" },
    { key: "included_minutes", label: "Included minutes this period", unit: " min" },
    { key: "call_minutes", label: "Call minutes this period", unit: " min" },
    { key: "storage_mb", label: "Document storage", unit: " MB" },
];

/** 0 to 100, or null when the plan sets no limit. */
export function meterPercent(used: number, limit: number | undefined): number | null {
    if (limit === undefined || limit === null) return null;
    if (limit <= 0) return 100;
    return Math.min(100, Math.round((used / limit) * 100));
}
