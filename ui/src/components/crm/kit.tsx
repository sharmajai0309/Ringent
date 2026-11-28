"use client";

// Small building blocks every business page shares, so a table, a filter row, a status badge
// or a chart looks and behaves the same in the gym and the real-estate screens.

import { AlertCircle, type LucideIcon } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { StatusChip, type StatusTone } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";

/** Loads something on mount and when `deps` change; `reload` runs it again. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
    const [data, setData] = useState<T | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [loading, setLoading] = useState(true);
    const latest = useRef(0);
    const loader = useRef(load);
    loader.current = load;

    const run = useCallback(async () => {
        const mine = ++latest.current;
        setLoading(true);
        try {
            const value = await loader.current();
            if (mine === latest.current) {
                setData(value);
                setError(null);
            }
        } catch (e) {
            if (mine === latest.current) setError(e instanceof Error ? e.message : "Could not load this");
        } finally {
            if (mine === latest.current) setLoading(false);
        }
    }, []);

    useEffect(() => {
        void run();
        // Runs again whenever the caller's inputs change; `run` always reads the latest loader.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, deps);

    return { data, error, loading, reload: run };
}

/** Throws the API's message so `useLoad` can show it. */
export function unwrap<T>(response: { data?: T; error?: unknown }, fallback: string): T {
    if (response.error || response.data === undefined) {
        const detail = (response.error as { detail?: unknown } | undefined)?.detail;
        throw new Error(typeof detail === "string" ? detail : fallback);
    }
    return response.data;
}

export function useDebounced<T>(value: T, ms = 300): T {
    const [debounced, setDebounced] = useState(value);
    useEffect(() => {
        const timer = setTimeout(() => setDebounced(value), ms);
        return () => clearTimeout(timer);
    }, [value, ms]);
    return debounced;
}

export type Column<T> = {
    key: string;
    header: ReactNode;
    cell: (row: T) => ReactNode;
    className?: string;
    /** Hidden on small screens to keep the table readable. */
    hideBelow?: "md" | "lg";
};

/** A table with loading rows, a clear error with Retry, and an empty state. Row actions go in a cell. */
export function DataTable<T>({
    columns,
    rows,
    loading,
    error,
    onRetry,
    rowKey,
    empty,
    caption,
}: {
    columns: Column<T>[];
    rows: T[] | undefined | null;
    loading?: boolean;
    error?: string | null;
    onRetry?: () => void;
    rowKey: (row: T) => string | number;
    empty: { icon: LucideIcon; title: string; description?: string; action?: ReactNode };
    caption?: string;
}) {
    if (error) {
        return (
            <div role="alert" className="flex flex-col items-center gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-8 text-center">
                <AlertCircle className="h-6 w-6 text-destructive" aria-hidden />
                <p className="text-sm">{error}</p>
                {onRetry && (
                    <Button size="sm" variant="outline" onClick={onRetry}>
                        Try again
                    </Button>
                )}
            </div>
        );
    }
    if (!loading && rows && rows.length === 0) return <EmptyState {...empty} />;
    const hide = (c: Column<T>) => (c.hideBelow === "md" ? "hidden md:table-cell" : c.hideBelow === "lg" ? "hidden lg:table-cell" : "");
    return (
        <div className="overflow-x-auto" aria-busy={loading || undefined}>
            <Table>
                {caption ? <caption className="sr-only">{caption}</caption> : null}
                <TableHeader>
                    <TableRow>
                        {columns.map((c) => (
                            <TableHead key={c.key} className={cn(hide(c), c.className)}>
                                {c.header}
                            </TableHead>
                        ))}
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {loading && !rows
                        ? [0, 1, 2, 3].map((i) => (
                              <TableRow key={i}>
                                  {columns.map((c) => (
                                      <TableCell key={c.key} className={hide(c)}>
                                          <div className="h-4 w-full max-w-[10rem] animate-pulse rounded bg-muted" />
                                      </TableCell>
                                  ))}
                              </TableRow>
                          ))
                        : (rows ?? []).map((row) => (
                              <TableRow key={rowKey(row)}>
                                  {columns.map((c) => (
                                      <TableCell key={c.key} className={cn(hide(c), c.className)}>
                                          {c.cell(row)}
                                      </TableCell>
                                  ))}
                              </TableRow>
                          ))}
                </TableBody>
            </Table>
        </div>
    );
}

/** The row of search and filters above a table. */
export function FilterBar({ children, onClear, active }: { children: ReactNode; onClear?: () => void; active?: boolean }) {
    return (
        <div className="flex flex-wrap items-end gap-3 rounded-lg border bg-card p-3" role="search">
            {children}
            {onClear && active ? (
                <Button size="sm" variant="ghost" onClick={onClear}>
                    Clear filters
                </Button>
            ) : null}
        </div>
    );
}

const STATE_TONES: Record<string, { tone: StatusTone; label: string }> = {
    active: { tone: "success", label: "Active" },
    expiring_soon: { tone: "warning", label: "Expiring soon" },
    expired: { tone: "danger", label: "Expired" },
    on_hold: { tone: "info", label: "On hold" },
    upcoming: { tone: "info", label: "Starts soon" },
    cancelled: { tone: "neutral", label: "Cancelled" },
    no_membership: { tone: "neutral", label: "No membership" },
    paid: { tone: "success", label: "Paid" },
    partial: { tone: "warning", label: "Part paid" },
    unpaid: { tone: "danger", label: "Unpaid" },
    waived: { tone: "neutral", label: "Waived" },
    requested: { tone: "warning", label: "Waiting for approval" },
    approved: { tone: "success", label: "Approved" },
    rejected: { tone: "danger", label: "Rejected" },
    ended: { tone: "neutral", label: "Ended" },
    scheduled: { tone: "info", label: "Scheduled" },
    completed: { tone: "success", label: "Completed" },
    booked: { tone: "info", label: "Booked" },
    attended: { tone: "success", label: "Attended" },
    absent: { tone: "warning", label: "Absent" },
    no_show: { tone: "warning", label: "No show" },
    available: { tone: "success", label: "Available" },
    draft: { tone: "neutral", label: "Draft" },
    under_offer: { tone: "warning", label: "Under offer" },
    sold: { tone: "neutral", label: "Sold" },
    rented: { tone: "neutral", label: "Rented" },
    withdrawn: { tone: "neutral", label: "Withdrawn" },
    new: { tone: "info", label: "New" },
    contacted: { tone: "info", label: "Contacted" },
    visit_scheduled: { tone: "info", label: "Visit booked" },
    negotiating: { tone: "warning", label: "Negotiating" },
    won: { tone: "success", label: "Won" },
    lost: { tone: "neutral", label: "Lost" },
    submitted: { tone: "info", label: "Submitted" },
    countered: { tone: "warning", label: "Countered" },
    paused: { tone: "warning", label: "Paused" },
    connected: { tone: "success", label: "Connected" },
    not_connected: { tone: "neutral", label: "Not connected" },
    pending: { tone: "info", label: "Pending" },
    disabled: { tone: "neutral", label: "Disabled" },
    configuration_required: { tone: "warning", label: "Configuration required" },
    error: { tone: "danger", label: "Error" },
    inbound: { tone: "info", label: "Inbound" },
    outbound: { tone: "info", label: "Outbound" },
    both: { tone: "info", label: "Inbound and outbound" },
    none: { tone: "neutral", label: "No calls set up" },
    closed: { tone: "neutral", label: "Closed" },
};

/** A status as a coloured chip with its words; one table of meanings for every screen. */
export function State({ value }: { value: string | null | undefined }) {
    if (!value) return <span className="text-muted-foreground">—</span>;
    const found = STATE_TONES[value] ?? { tone: "neutral" as StatusTone, label: value.replace(/_/g, " ") };
    return <StatusChip tone={found.tone}>{found.label}</StatusChip>;
}

/** Horizontal bars for a short series; plain HTML, readable by screen readers as a list. */
export function BarList({
    title,
    rows,
    format = (n) => String(n),
    empty = "Nothing to show for this period.",
}: {
    title: string;
    rows: { label: string; value: number }[];
    format?: (value: number) => string;
    empty?: string;
}) {
    const max = Math.max(1, ...rows.map((r) => r.value));
    return (
        <section aria-label={title} className="rounded-xl border bg-card p-4">
            <h3 className="mb-3 text-sm font-medium">{title}</h3>
            {rows.length === 0 ? (
                <p className="text-sm text-muted-foreground">{empty}</p>
            ) : (
                <ul className="space-y-2">
                    {rows.map((r) => (
                        <li key={r.label} className="grid grid-cols-[5.5rem_1fr_auto] items-center gap-2 text-xs">
                            <span className="truncate text-muted-foreground">{r.label}</span>
                            <span className="h-2.5 rounded-full bg-muted">
                                <span className="block h-2.5 rounded-full bg-cta" style={{ width: `${(r.value / max) * 100}%` }} />
                            </span>
                            <span className="tabular-nums">{format(r.value)}</span>
                        </li>
                    ))}
                </ul>
            )}
        </section>
    );
}

export function SectionCard({ title, description, actions, children }: { title: string; description?: string; actions?: ReactNode; children: ReactNode }) {
    return (
        <section className="rounded-xl border bg-card">
            <header className="flex flex-wrap items-start justify-between gap-2 border-b p-4">
                <div>
                    <h2 className="text-base font-semibold">{title}</h2>
                    {description ? <p className="text-sm text-muted-foreground">{description}</p> : null}
                </div>
                {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
            </header>
            <div className="p-4">{children}</div>
        </section>
    );
}

/** A human date from "YYYY-MM-DD" without shifting it by the browser's time zone. */
export function day(value: string | null | undefined): string {
    if (!value) return "—";
    const [y, m, d] = value.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}
