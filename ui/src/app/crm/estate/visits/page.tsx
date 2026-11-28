"use client";

import { MapPin } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { listVisitsApiV1CrmEstateSiteVisitsGet, updateVisitApiV1CrmEstateSiteVisitsVisitIdPatch } from "@/client/sdk.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { DataTable, FilterBar, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { humanize } from "@/lib/crm";
import type { Visit } from "@/lib/estate";

const when = (v: string) => new Date(v).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

export default function VisitsPage() {
    const { can } = usePermissions();
    const [status, setStatus] = useState("");
    const [done, setDone] = useState<Visit | null>(null);
    const [outcome, setOutcome] = useState("interested");
    const [feedback, setFeedback] = useState("");
    const canManage = can("crm.appointments.manage");
    const { data, error, loading, reload } = useLoad<Visit[]>(async () => unwrap(await listVisitsApiV1CrmEstateSiteVisitsGet({ query: { status: (status || undefined) as never } }), "Could not load site visits") as Visit[], [status]);

    const patch = async (id: number, body: Record<string, unknown>, ok: string) => {
        const r = await updateVisitApiV1CrmEstateSiteVisitsVisitIdPatch({ path: { visit_id: id }, body: body as never });
        if (r.error) return toast.error(detailFromError(r.error, "Could not update the visit"));
        toast.success(ok);
        setDone(null);
        await reload();
    };

    return (
        <div className="space-y-4">
            <PageHeader title="Site visits" description="A broker can't be booked twice or outside their shift. Book a visit from the property's page." />
            <FilterBar active={Boolean(status)} onClear={() => setStatus("")}>
                <Field label="Status" htmlFor="v-s"><NativeSelect id="v-s" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option><option value="booked">Booked</option><option value="completed">Completed</option><option value="cancelled">Cancelled</option><option value="no_show">No show</option></NativeSelect></Field>
            </FilterBar>
            <DataTable<Visit>
                caption="Site visits"
                columns={[
                    { key: "t", header: "When", cell: (v) => when(v.starts_at) },
                    { key: "p", header: "Property", cell: (v) => <Link className="font-medium hover:underline" href={`/crm/estate/properties/${v.property_id}`}>{v.property}</Link> },
                    { key: "b", header: "Buyer", cell: (v) => <div><Link className="hover:underline" href={`/crm/contacts/${v.contact_id}`}>{v.name}</Link><span className="block text-xs text-muted-foreground">{v.phone}</span></div>, hideBelow: "md" },
                    { key: "br", header: "Broker", cell: (v) => v.broker ?? "—", hideBelow: "lg" },
                    { key: "o", header: "Outcome", cell: (v) => (v.outcome ? humanize(v.outcome) : "—"), hideBelow: "lg" },
                    { key: "s", header: "Status", cell: (v) => <State value={v.status} /> },
                    ...(canManage ? [{ key: "x", header: <span className="sr-only">Actions</span>, cell: (v: Visit) => (v.status !== "booked" ? null : <div className="flex justify-end gap-1"><Button size="sm" onClick={() => { setDone(v); setFeedback(""); setOutcome("interested"); }}>Done</Button><Button size="sm" variant="outline" onClick={() => void patch(v.id, { status: "no_show" }, "Marked as no show")}>No show</Button><Button size="sm" variant="ghost" onClick={() => void patch(v.id, { status: "cancelled" }, "Visit cancelled")}>Cancel</Button></div>) }] : []),
                ]}
                rows={data}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(v) => v.id}
                empty={{ icon: MapPin, title: "No site visits", description: "Visits booked for buyers appear here." }}
            />
            <Dialog open={done !== null} onOpenChange={(v) => !v && setDone(null)}>
                <DialogContent>
                    <DialogHeader><DialogTitle>Visit finished</DialogTitle><DialogDescription>{done?.property} · {done?.name}</DialogDescription></DialogHeader>
                    <Field label="How did it go?" htmlFor="vo"><NativeSelect id="vo" value={outcome} onChange={(e) => setOutcome(e.target.value)}><option value="interested">Interested</option><option value="thinking">Still thinking</option><option value="offer_made">Made an offer</option><option value="not_interested">Not interested</option></NativeSelect></Field>
                    <Field label="Feedback" htmlFor="vf"><Input id="vf" value={feedback} onChange={(e) => setFeedback(e.target.value)} maxLength={4000} /></Field>
                    <DialogFooter><Button variant="outline" onClick={() => setDone(null)}>Cancel</Button><Button onClick={() => done && void patch(done.id, { status: "completed", outcome, feedback: feedback || null }, "Visit recorded")}>Save</Button></DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}
