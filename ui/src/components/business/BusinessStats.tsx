"use client";

import { BarChart3 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { getBusinessSummaryReportApiV1OrganizationsReportsBusinessSummaryGet } from "@/client/sdk.gen";
import type { BusinessSummaryResponse } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusChip } from "@/components/ui/status-chip";
import { useAuth } from "@/lib/auth";
import { formatCalendarDate, formatDateTime, getLocalTimezone } from "@/lib/dateTime";

const RANGES = [7, 30] as const;

function Tile({ label, value }: { label: string; value: number }) {
    return (
        <Card>
            <CardHeader className="pb-2">
                <CardDescription>{label}</CardDescription>
                <CardTitle className="text-3xl tabular-nums">{value.toLocaleString("en-IN")}</CardTitle>
            </CardHeader>
        </Card>
    );
}

/** What the owner cares about: calls answered, bookings made, minutes used, and the latest calls. */
export function BusinessStats() {
    const { user, loading: authLoading } = useAuth();
    const [days, setDays] = useState<(typeof RANGES)[number]>(7);
    const [summary, setSummary] = useState<BusinessSummaryResponse | null>(null);
    const [failed, setFailed] = useState(false);

    useEffect(() => {
        if (authLoading || !user) return;
        let current = true;
        void (async () => {
            const res = await getBusinessSummaryReportApiV1OrganizationsReportsBusinessSummaryGet({
                query: { days, timezone: getLocalTimezone() },
            });
            if (!current) return;
            setFailed(!!res.error || !res.data);
            setSummary(res.data ?? null);
        })();
        return () => {
            current = false;
        };
    }, [authLoading, user, days]);

    const busiest = Math.max(1, ...(summary?.daily.map((d) => d.calls) ?? []));
    const peak = summary?.daily.reduce<(typeof summary.daily)[number] | null>(
        (best, d) => (d.calls > 0 && (!best || d.calls > best.calls) ? d : best),
        null,
    );

    return (
        <Card>
            <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
                <div className="space-y-1">
                    <CardTitle className="flex items-center gap-2">
                        <BarChart3 className="size-5" aria-hidden /> Your calls
                    </CardTitle>
                    <CardDescription>Calls answered and bookings made by your phone agent.</CardDescription>
                </div>
                <div className="flex gap-1" role="group" aria-label="Time range">
                    {RANGES.map((range) => (
                        <Button
                            key={range}
                            size="sm"
                            variant={range === days ? "default" : "outline"}
                            aria-pressed={range === days}
                            onClick={() => setDays(range)}
                        >
                            {range} days
                        </Button>
                    ))}
                </div>
            </CardHeader>
            <CardContent className="space-y-5">
                {failed ? (
                    <p className="text-sm text-muted-foreground">Couldn&apos;t load your calls. Please refresh.</p>
                ) : !summary ? (
                    <Skeleton className="h-24 w-full" />
                ) : summary.calls === 0 ? (
                    <p className="text-sm text-muted-foreground">
                        No calls in the last {days} days. Call your number once to hear how your agent sounds.
                    </p>
                ) : (
                    <>
                        <div className="grid gap-4 md:grid-cols-2 md:[&>*:last-child:nth-child(odd)]:col-span-2">
                            <Tile label="Calls answered" value={summary.calls} />
                            <Tile label="Bookings" value={summary.bookings} />
                            <Tile label="Minutes used" value={summary.minutes} />
                        </div>
                        <div className="flex h-20 items-end gap-1" role="img" aria-label={`Calls per day, last ${days} days`}>
                            {summary.daily.map((d) => (
                                <div
                                    key={d.date}
                                    title={`${formatCalendarDate(d.date)}: ${d.calls} calls, ${d.bookings} bookings`}
                                    className="flex-1 rounded-sm bg-cta/80"
                                    style={{ height: `${d.calls ? Math.max(6, (d.calls / busiest) * 100) : 2}%` }}
                                />
                            ))}
                        </div>
                        {peak && (
                            <p className="text-xs text-muted-foreground">
                                Busiest day: {formatCalendarDate(peak.date)} with {peak.calls} {peak.calls === 1 ? "call" : "calls"}.
                            </p>
                        )}
                        {(summary.flagged_count ?? 0) > 0 && (
                            <div>
                                <p className="mb-2 text-xs font-medium uppercase tracking-wide text-amber-700 dark:text-amber-400">
                                    Calls to look at ({summary.flagged_count})
                                </p>
                                <ul className="divide-y divide-border/60">
                                    {(summary.flagged ?? []).map((call) => (
                                        <li key={call.run_id} className="py-2 text-sm">
                                            <Link
                                                href={`/workflow/${call.workflow_id}/run/${call.run_id}`}
                                                className="underline-offset-4 hover:underline"
                                            >
                                                {call.caller || "Unknown caller"}
                                            </Link>
                                            <span className="block text-xs text-muted-foreground">
                                                {formatDateTime(call.created_at)}
                                                {call.note ? `: ${call.note}` : ""}
                                            </span>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}
                        <div>
                            <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Latest calls</p>
                            <ul className="divide-y divide-border/60">
                                {summary.recent.map((call) => (
                                    <li key={call.run_id} className="flex items-center justify-between gap-3 py-2 text-sm">
                                        <span>
                                            {call.caller || "Unknown caller"}
                                            <span className="block text-xs text-muted-foreground">{formatDateTime(call.created_at)}</span>
                                        </span>
                                        <StatusChip tone={call.booked ? "success" : "neutral"}>
                                            {call.booked ? "Booked" : "No booking"}
                                        </StatusChip>
                                    </li>
                                ))}
                            </ul>
                            <Link href="/usage" className="mt-2 inline-flex min-h-11 items-center text-sm text-cta underline-offset-4 hover:underline">
                                See all calls
                            </Link>
                        </div>
                    </>
                )}
            </CardContent>
        </Card>
    );
}
