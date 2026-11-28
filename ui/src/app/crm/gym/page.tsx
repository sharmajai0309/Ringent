"use client";

import { CalendarCheck, Dumbbell, UserPlus } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { overviewApiV1CrmGymOverviewGet } from "@/client/sdk.gen";
import { Field, StatTile } from "@/components/crm/fields";
import { BarList, SectionCard, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { formatMoney, hasModule,useCrmMeta } from "@/lib/crm";
import type { GymOverview } from "@/lib/gym";

function monthStart(): string {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1).toLocaleDateString("en-CA");
}

export default function GymDashboardPage() {
    const { meta, loading: metaLoading } = useCrmMeta();
    const [from, setFrom] = useState(monthStart);
    const [to, setTo] = useState(() => new Date().toLocaleDateString("en-CA"));
    const { data, error, loading, reload } = useLoad<GymOverview>(
        async () => unwrap(await overviewApiV1CrmGymOverviewGet({ query: { from, to } }), "Could not load the dashboard") as GymOverview,
        [from, to],
    );
    const money = data?.outstanding_amount !== undefined;
    const attendance = useMemo(() => (data?.attendance_by_day ?? []).map((d) => ({ label: d.day.slice(5), value: d.members })), [data]);
    const joined = useMemo(() => (data?.joined_by_month ?? []).map((d) => ({ label: d.month, value: d.members })), [data]);
    const collected = useMemo(() => (data?.collected_by_month ?? []).map((d) => ({ label: d.month, value: Number(d.amount) })), [data]);

    if (!metaLoading && !hasModule(meta, "gym_memberships")) {
        return (
            <EmptyState
                icon={Dumbbell}
                title="The Gym template isn't installed in this business"
                description="Install it to get members, plans, memberships, attendance, trainers and sessions."
                action={<Link className="underline" href="/crm/settings">Open setup</Link>}
            />
        );
    }
    return (
        <div className="space-y-6">
            <PageHeader
                title="Gym dashboard"
                description="Everything below is counted from your own records."
                actions={
                    <>
                        <Button asChild size="sm"><Link href="/crm/gym/members?add=1"><UserPlus className="h-4 w-4" /> Add member</Link></Button>
                        <Button asChild size="sm" variant="outline"><Link href="/crm/gym/attendance"><CalendarCheck className="h-4 w-4" /> Mark attendance</Link></Button>
                    </>
                }
            />
            <div className="flex flex-wrap items-end gap-3">
                <Field label="From" htmlFor="d-from"><Input id="d-from" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></Field>
                <Field label="To" htmlFor="d-to"><Input id="d-to" type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></Field>
                <p className="pb-2 text-xs text-muted-foreground">Dates change “new members”, attendance and collections. The rest is as of today.</p>
            </div>
            {error ? (
                <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm">
                    {error} <Button size="sm" variant="outline" className="ml-2" onClick={reload}>Try again</Button>
                </div>
            ) : loading && !data ? (
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4" aria-busy>
                    {Array.from({ length: 8 }, (_, i) => <div key={i} className="h-24 animate-pulse rounded-xl bg-muted" />)}
                </div>
            ) : data ? (
                <>
                    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                        <StatTile label="Active members" value={data.active_members} />
                        <StatTile label="New members" value={data.new_members} hint="in the period above" />
                        <StatTile label="Expiring in 7 days" value={data.expiring_soon} />
                        <StatTile label="Expired" value={data.expired} />
                        <StatTile label="On hold" value={data.on_hold} />
                        <StatTile label="Trial enquiries" value={data.trial_enquiries} hint="trials booked ahead" />
                        <StatTile label="Today's appointments" value={data.appointments_today} />
                        <StatTile label="Today's attendance" value={data.attendance_today} />
                        {money && <StatTile label="Pending payments" value={data.pending_payments ?? 0} />}
                        {money && <StatTile label="Outstanding balance" value={formatMoney(data.outstanding_amount)} />}
                        <StatTile label="Trainers available today" value={data.trainers_available_today} />
                        <StatTile label="Follow-ups" value={data.follow_ups_open} hint={`${data.follow_ups_overdue} overdue`} />
                    </div>
                    <div className="grid gap-4 lg:grid-cols-3">
                        <BarList title="Members attending, by day" rows={attendance} empty="No check-ins in this period." />
                        <BarList title="New members, by month" rows={joined} />
                        {money && <BarList title="Collected, by month" rows={collected} format={(n) => formatMoney(n)} empty="No payments in this period." />}
                    </div>
                    <SectionCard title="Recent activity">
                        {data.recent_activity.length === 0 ? (
                            <p className="text-sm text-muted-foreground">Nothing yet.</p>
                        ) : (
                            <ul className="divide-y text-sm">
                                {data.recent_activity.map((a, i) => (
                                    <li key={i} className="flex justify-between gap-3 py-2">
                                        <span>{a.contact_id ? <Link className="hover:underline" href={`/crm/gym/members/${a.contact_id}`}>{a.summary}</Link> : a.summary}</span>
                                        <span className="shrink-0 text-muted-foreground">{new Date(a.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</span>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </SectionCard>
                </>
            ) : null}
        </div>
    );
}
