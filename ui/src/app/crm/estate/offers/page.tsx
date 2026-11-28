"use client";

import { HandCoins } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { listOffersApiV1CrmEstateOffersGet, updateOfferApiV1CrmEstateOffersOfferIdPatch } from "@/client/sdk.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { DataTable, FilterBar, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, humanize } from "@/lib/crm";
import type { Offer } from "@/lib/estate";

const FINAL = ["accepted", "rejected", "withdrawn"];

export default function OffersPage() {
    const { can } = usePermissions();
    const [status, setStatus] = useState("");
    const [counter, setCounter] = useState<Offer | null>(null);
    const [amount, setAmount] = useState("");
    const canManage = can("crm.leads.manage", "crm.contacts.manage");
    const { data, error, loading, reload } = useLoad<Offer[]>(async () => unwrap(await listOffersApiV1CrmEstateOffersGet({ query: { status: (status || undefined) as never } }), "Could not load offers") as Offer[], [status]);

    const change = async (id: number, body: { status?: "accepted" | "rejected" | "withdrawn" | "countered"; amount?: string }, done: string) => {
        const r = await updateOfferApiV1CrmEstateOffersOfferIdPatch({ path: { offer_id: id }, body });
        if (r.error) return toast.error(detailFromError(r.error, "Could not update the offer"));
        toast.success(done);
        setCounter(null);
        await reload();
    };

    return (
        <div className="space-y-4">
            <PageHeader title="Offers" description="Accepting an offer puts the property under offer. Add offers from the property's page." />
            <FilterBar active={Boolean(status)} onClear={() => setStatus("")}>
                <Field label="Status" htmlFor="of-s"><NativeSelect id="of-s" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option>{["submitted", "countered", "accepted", "rejected", "withdrawn"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</NativeSelect></Field>
            </FilterBar>
            <DataTable<Offer>
                caption="Offers"
                columns={[
                    { key: "p", header: "Property", cell: (o) => <Link className="font-medium hover:underline" href={`/crm/estate/properties/${o.property_id}`}>Property #{o.property_id}</Link> },
                    { key: "b", header: "Buyer", cell: (o) => <Link className="hover:underline" href={`/crm/contacts/${o.contact_id}`}>Open buyer</Link>, hideBelow: "md" },
                    { key: "a", header: "Offer", cell: (o) => <span className="font-semibold tabular-nums">{formatMoney(o.amount)}</span> },
                    { key: "s", header: "Status", cell: (o) => <State value={o.status} /> },
                    ...(canManage ? [{ key: "x", header: <span className="sr-only">Actions</span>, cell: (o: Offer) => (FINAL.includes(o.status) ? null : <div className="flex justify-end gap-1"><Button size="sm" onClick={() => void change(o.id, { status: "accepted" }, "Offer accepted")}>Accept</Button><Button size="sm" variant="outline" onClick={() => { setCounter(o); setAmount(o.amount); }}>Counter</Button><Button size="sm" variant="ghost" onClick={() => void change(o.id, { status: "rejected" }, "Offer rejected")}>Reject</Button></div>) }] : []),
                ]}
                rows={data}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(o) => o.id}
                empty={{ icon: HandCoins, title: "No offers yet", description: "Offers made on your properties appear here." }}
            />
            <Dialog open={counter !== null} onOpenChange={(v) => !v && setCounter(null)}>
                <DialogContent>
                    <DialogHeader><DialogTitle>Counter the offer</DialogTitle><DialogDescription>The new amount replaces the current one and the offer is marked countered.</DialogDescription></DialogHeader>
                    <Field label="New amount (₹)" htmlFor="co-a"><Input id="co-a" type="number" min={1} value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
                    <DialogFooter><Button variant="outline" onClick={() => setCounter(null)}>Cancel</Button><Button disabled={!amount || Number(amount) <= 0} onClick={() => counter && void change(counter.id, { amount }, "Counter-offer saved")}>Save counter-offer</Button></DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}
