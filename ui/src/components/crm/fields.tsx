import type { ComponentProps, ReactNode } from "react";

import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/** A native select styled like the app's inputs: keyboard and screen-reader behaviour for free. */
export function NativeSelect({ className, ...props }: ComponentProps<"select">) {
    return (
        <select
            className={cn(
                "h-9 w-full rounded-md border border-input bg-background px-3 text-sm shadow-xs",
                "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                className,
            )}
            {...props}
        />
    );
}

/** Label above a control, with an optional hint under it. */
export function Field({
    label,
    htmlFor,
    hint,
    children,
    className,
}: {
    label: string;
    htmlFor?: string;
    hint?: ReactNode;
    children: ReactNode;
    className?: string;
}) {
    return (
        <div className={cn("grid gap-1.5", className)}>
            <Label htmlFor={htmlFor}>{label}</Label>
            {children}
            {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
        </div>
    );
}

export function Pager({
    page,
    pageSize,
    total,
    onPage,
}: {
    page: number;
    pageSize: number;
    total: number;
    onPage: (page: number) => void;
}) {
    const pages = Math.max(1, Math.ceil(total / pageSize));
    if (total <= pageSize) return null;
    return (
        <nav aria-label="Pages" className="flex items-center justify-between gap-2 pt-4 text-sm">
            <span className="text-muted-foreground">
                {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, total)} of {total}
            </span>
            <div className="flex gap-2">
                <button
                    type="button"
                    className="h-9 rounded-md border px-3 disabled:opacity-50 cursor-pointer disabled:cursor-not-allowed"
                    disabled={page <= 1}
                    onClick={() => onPage(page - 1)}
                >
                    Previous
                </button>
                <button
                    type="button"
                    className="h-9 rounded-md border px-3 disabled:opacity-50 cursor-pointer disabled:cursor-not-allowed"
                    disabled={page >= pages}
                    onClick={() => onPage(page + 1)}
                >
                    Next
                </button>
            </div>
        </nav>
    );
}

export function StatTile({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
    return (
        <div className="rounded-xl border bg-card p-4">
            <p className="text-sm text-muted-foreground">{label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
            {hint ? <p className="mt-1 text-xs text-muted-foreground">{hint}</p> : null}
        </div>
    );
}
