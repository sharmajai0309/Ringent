"use client";

import { Building2, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { overviewApiV1CrmEstateOverviewGet } from "@/client/sdk.gen";
import { Field, StatTile } from "@/components/crm/fields";
import { BarList, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { formatMoney, hasModule, humanize, useCrmMeta } from "@/lib/crm";
import type { EstateOverview } from "@/lib/estate";

export default function EstateDashboardPage() {
    const { meta, loading: metaLoading } = useCrmMeta();
    const [from, setFrom] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1).toLocaleDateString("en-CA"));
    const [to, setTo] = useState(() => new Date().toLocaleDateString("en-CA"));
    const { data, error, loading, reload } = useLoad<EstateOverview>(async () => unwrap(await overviewApiV1CrmEstateOverviewGet({ query: { from, to } }), "Could not load the dashboard") as EstateOverview, [from, to]);

    if (!metaLoading && !hasModule(meta, "estate_properties")) {
        return <EmptyState icon={Building2} title="The Real Estate template isn't installed in this business" description="Install it to manage properties, buyers, sellers, enquiries, site visits and offers." action={<Link className="underline" href="/crm/settings">Open setup</Link>} />;
    }
    const byStatus = Object.entries(data?.properties_by_status ?? {}).map(([k, v]) => ({ label: humanize(k), value: v }));
    const funnel = Object.entries(data?.enquiries_in_period ?? {}).map(([k, v]) => ({ label: humanize(k), value: v }));
    return (
        <div className="space-y-6">
            <PageHeader title="Real estate dashboard" description="Counted from your own records." actions={<Button asChild size="sm"><Link href="/crm/estate/properties?add=1"><Plus className="h-4 w-4" /> Add property</Link></Button>} />
            <div className="flex flex-wrap items-end gap-3">
                <Field label="From" htmlFor="e-from"><Input id="e-from" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></Field>
                <Field label="To" htmlFor="e-to"><Input id="e-to" type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></Field>
            </div>
            {error ? (
                <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm">{error} <Button size="sm" variant="outline" className="ml-2" onClick={reload}>Try again</Button></div>
            ) : loading && !data ? (
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4" aria-busy>{Array.from({ length: 8 }, (_, i) => <div key={i} className="h-24 animate-pulse rounded-xl bg-muted" />)}</div>
            ) : data ? (
                <>
                    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                        <StatTile label="Properties" value={data.properties_total} />
                        <StatTile label="Open enquiries" value={data.open_enquiries} />
                        <StatTile label="Upcoming site visits" value={data.upcoming_site_visits} />
                        <StatTile label="Visits done (period)" value={data.site_visits_completed_in_period} />
                        <StatTile label="Offers waiting" value={data.open_offers} hint={formatMoney(data.open_offers_value)} />
                        <StatTile label="Buyers" value={data.buyers} />
                        <StatTile label="Sellers" value={data.sellers} />
                    </div>
                    <div className="grid gap-4 md:grid-cols-2">
                        <BarList title="Properties by status" rows={byStatus} empty="No properties yet." />
                        <BarList title="New enquiries in the period, by status" rows={funnel} empty="No enquiries in this period." />
                    </div>
                </>
            ) : null}
        </div>
    );
}
