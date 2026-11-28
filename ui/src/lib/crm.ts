import { useCallback, useEffect, useState } from "react";

import { getMetaApiV1CrmMetaGet } from "@/client/sdk.gen";
import type { MetaOut } from "@/client/types.gen";
import type { StatusTone } from "@/components/ui/status-chip";

/** CRM setup (stages, staff, members, installed templates, labels), fetched once per page load
 * and shared by every CRM screen. `reload` after a change to any of them. */
let cached: MetaOut | null = null;
let inflight: Promise<MetaOut | null> | null = null;
const listeners = new Set<(meta: MetaOut | null) => void>();

async function fetchMeta(): Promise<MetaOut | null> {
    const response = await getMetaApiV1CrmMetaGet();
    cached = response.data ?? null;
    listeners.forEach((listener) => listener(cached));
    return cached;
}

export function useCrmMeta() {
    const [meta, setMeta] = useState<MetaOut | null>(cached);
    const [loading, setLoading] = useState(cached === null);

    useEffect(() => {
        listeners.add(setMeta);
        if (cached === null) {
            inflight ??= fetchMeta().finally(() => {
                inflight = null;
            });
            void inflight.then(() => setLoading(false));
        }
        return () => {
            listeners.delete(setMeta);
        };
    }, []);

    const reload = useCallback(async () => {
        await fetchMeta();
    }, []);

    return { meta, loading, reload };
}

/** Test hook: forget the shared copy. */
export function resetCrmMetaCache() {
    cached = null;
    inflight = null;
}

const DEFAULT_LABELS: Record<string, string> = {
    contact: "Contact",
    contacts: "Contacts",
    lead: "Lead",
    leads: "Leads",
    staff: "Staff member",
    staff_plural: "Staff",
};

/** A business's own word for a thing ("Members" in a gym), or the plain default. */
export function crmLabel(meta: MetaOut | null, key: keyof typeof DEFAULT_LABELS | string): string {
    return meta?.labels?.[key] ?? DEFAULT_LABELS[key] ?? key;
}

export function hasModule(meta: MetaOut | null, module: string): boolean {
    return Boolean(meta?.modules?.includes(module));
}

export function humanize(value: string | null | undefined): string {
    if (!value) return "";
    const text = value.replace(/_/g, " ");
    return text.charAt(0).toUpperCase() + text.slice(1);
}

export function lifecycleTone(lifecycle: string): StatusTone {
    return lifecycle === "customer" ? "success" : lifecycle === "lead" ? "info" : "neutral";
}

export function appointmentTone(status: string): StatusTone {
    switch (status) {
        case "booked":
            return "info";
        case "completed":
            return "success";
        case "no_show":
            return "warning";
        default:
            return "neutral";
    }
}

export function syncTone(status: string): StatusTone {
    switch (status) {
        case "succeeded":
            return "success";
        case "pending":
        case "running":
            return "info";
        case "conflict":
            return "warning";
        case "failed":
            return "danger";
        default:
            return "neutral";
    }
}

export function memberLabel(meta: MetaOut | null, userId: number | null | undefined): string {
    if (userId == null) return "Unassigned";
    return meta?.members.find((m) => m.id === userId)?.email ?? `Member ${userId}`;
}

export function staffName(meta: MetaOut | null, staffId: number | null | undefined): string {
    if (staffId == null) return "Anyone";
    return meta?.staff.find((s) => s.id === staffId)?.name ?? `Staff ${staffId}`;
}

export function stageName(meta: MetaOut | null, stageId: number | null | undefined): string {
    if (stageId == null) return "No stage";
    return meta?.stages.find((s) => s.id === stageId)?.name ?? "No stage";
}

/** "YYYY-MM-DD" of a date in a timezone, for date inputs and API day parameters. */
export function isoDay(date: Date, timezone: string): string {
    return new Intl.DateTimeFormat("en-CA", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
}

export function formatTime(value: string, timezone: string): string {
    return new Date(value).toLocaleTimeString("en-US", { timeZone: timezone, hour: "numeric", minute: "2-digit" });
}

export function formatMoney(value: string | number | null | undefined, currency = "INR"): string {
    if (value === null || value === undefined || value === "") return "—";
    return new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: 0 }).format(Number(value));
}
