"use client";

import { useEffect, useState } from "react";

import { NativeSelect } from "@/components/crm/fields";
import { UsageMeters } from "@/components/platform/UsageMeter";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api, minutes, type Snapshot } from "@/lib/platform";

interface Dashboard {
    calls: { total: number; answered: number; missed: number; seconds: number; average_seconds: number; agents: { workflow_id: number; name: string; calls: number; seconds: number }[] };
    crm: { leads: number; leads_by_agent: number; follow_ups: number; open_tasks: number; activities: number; appointments: { kind: string; status: string; count: number }[] };
    template: { installed: string[]; tiles: { key: string; label: string; value: number; hint?: string }[] };
    knowledge: { documents: number; bytes: number };
    plan: Snapshot;
}

function Tile({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
    return (
        <div className="rounded-lg border p-3">
            <p className="text-xs text-muted-foreground">{label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
            {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
        </div>
    );
}

/** Numbers for a date range, read from the organization's own calls and CRM. */
export function BusinessMetrics() {
    const [days, setDays] = useState("30");
    const [data, setData] = useState<Dashboard | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let cancelled = false;
        const end = new Date();
        const start = new Date(end.getTime() - Number(days) * 86400000);
        setData(null);
        api<Dashboard>("GET", "/organizations/dashboard", { query: { start: start.toISOString(), end: end.toISOString() } })
            .then((d) => { if (!cancelled) { setData(d); setError(null); } })
            .catch((e: Error) => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [days]);

    const booked = data?.crm.appointments.filter((a) => a.status === "booked" || a.status === "completed").reduce((n, a) => n + a.count, 0) ?? 0;
    return (
        <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-3">
                <div>
                    <CardTitle>How your agent is doing</CardTitle>
                    <CardDescription>From your own calls and CRM. Answered means the agent and the caller were connected; text chats are not counted.</CardDescription>
                </div>
                <NativeSelect aria-label="Period" className="w-36" value={days} onChange={(e) => setDays(e.target.value)}>
                    <option value="7">Last 7 days</option>
                    <option value="30">Last 30 days</option>
                    <option value="90">Last 90 days</option>
                </NativeSelect>
            </CardHeader>
            <CardContent className="space-y-5">
                {error && <p role="alert" className="text-sm text-red-700 dark:text-red-400">{error}</p>}
                {!data && !error && <div className="grid grid-cols-2 gap-3 md:grid-cols-4" aria-busy>{[0, 1, 2, 3].map((i) => <div key={i} className="h-20 animate-pulse rounded-lg bg-muted" />)}</div>}
                {data && (
                    <>
                        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                            <Tile label="Calls" value={data.calls.total} />
                            <Tile label="Answered" value={data.calls.answered} hint={data.calls.total ? `${Math.round((100 * data.calls.answered) / data.calls.total)}% of calls` : undefined} />
                            <Tile label="Missed" value={data.calls.missed} />
                            <Tile label="Talk time" value={minutes(data.calls.seconds)} hint={data.calls.answered ? `${Math.round(data.calls.average_seconds)} s on average` : undefined} />
                            <Tile label="Enquiries saved" value={data.crm.leads} hint={`${data.crm.leads_by_agent} by your agent`} />
                            <Tile label="Appointments" value={booked} />
                            <Tile label="Follow-ups" value={data.crm.follow_ups} hint={`${data.crm.open_tasks} open now`} />
                            <Tile label="CRM activity" value={data.crm.activities} />
                        </div>
                        {data.template.tiles.length > 0 && (
                            <section aria-label={`${data.template.installed.join(", ")} numbers`}>
                                <h3 className="mb-2 text-sm font-medium capitalize">{data.template.installed.join(" · ").replace("_", " ")}</h3>
                                <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
                                    {data.template.tiles.map((t) => <Tile key={t.key} label={t.label} value={t.value} hint={t.hint} />)}
                                </div>
                            </section>
                        )}
                        {data.calls.agents.length > 0 && (
                            <section aria-label="Agent activity">
                                <h3 className="mb-2 text-sm font-medium">Agent activity</h3>
                                <ul className="divide-y text-sm">
                                    {data.calls.agents.map((a) => (
                                        <li key={a.workflow_id} className="flex justify-between py-1.5"><span className="truncate">{a.name}</span><span className="text-muted-foreground tabular-nums">{a.calls} calls · {minutes(a.seconds)}</span></li>
                                    ))}
                                </ul>
                            </section>
                        )}
                        <p className="text-sm text-muted-foreground">Knowledge base: {data.knowledge.documents} document{data.knowledge.documents === 1 ? "" : "s"}.</p>
                        {data.plan.plan && (
                            <section aria-label="Plan limits">
                                <h3 className="mb-2 text-sm font-medium">Your plan: {data.plan.plan.name}</h3>
                                <UsageMeters snapshot={data.plan} />
                            </section>
                        )}
                    </>
                )}
            </CardContent>
        </Card>
    );
}
