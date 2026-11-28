"use client";

import { MessageSquareText, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { createEnquiryApiV1CrmEstateEnquiriesPost, listEnquiriesApiV1CrmEstateEnquiriesGet, listPropertiesApiV1CrmEstatePropertiesGet, updateEnquiryApiV1CrmEstateEnquiriesEnquiryIdPatch } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { ContactPicker } from "@/components/crm/ContactPicker";
import { Field, NativeSelect, Pager } from "@/components/crm/fields";
import { DataTable, day, FilterBar, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, humanize, useCrmMeta } from "@/lib/crm";
import type { Enquiry, Property } from "@/lib/estate";

const STATUSES = ["new", "contacted", "visit_scheduled", "negotiating", "won", "lost"];

export default function EnquiriesPage() {
    const { can } = usePermissions();
    const { meta } = useCrmMeta();
    const [status, setStatus] = useState("");
    const [page, setPage] = useState(1);
    const [adding, setAdding] = useState(false);
    const [who, setWho] = useState<ContactOut | null>(null);
    const [f, setF] = useState({ property_id: "", assigned_broker_id: "", budget: "", notes: "" });
    const [problem, setProblem] = useState<string | null>(null);
    const canManage = can("crm.leads.manage", "crm.contacts.manage");
    const { data, error, loading, reload } = useLoad(async () => unwrap(await listEnquiriesApiV1CrmEstateEnquiriesGet({ query: { status: (status || undefined) as never, page, page_size: 25 } }), "Could not load enquiries") as { items: Enquiry[]; total: number }, [status, page]);
    const props = useLoad<Property[]>(async () => (adding ? ((unwrap(await listPropertiesApiV1CrmEstatePropertiesGet({ query: { page_size: 100 } }), "") as { items: Property[] }).items) : []), [adding]);

    const move = async (id: number, next: string) => {
        const r = await updateEnquiryApiV1CrmEstateEnquiriesEnquiryIdPatch({ path: { enquiry_id: id }, body: { status: next as never } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not update"));
        await reload();
    };
    const create = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!who) return;
        const body: Record<string, unknown> = { contact_id: who.id };
        if (f.property_id) body.property_id = Number(f.property_id);
        if (f.assigned_broker_id) body.assigned_broker_id = Number(f.assigned_broker_id);
        if (f.budget) body.budget = f.budget;
        if (f.notes) body.notes = f.notes;
        const r = await createEnquiryApiV1CrmEstateEnquiriesPost({ body: body as never });
        if (r.error) return setProblem(detailFromError(r.error, "Could not save the enquiry"));
        toast.success("Enquiry recorded");
        setAdding(false);
        setWho(null);
        setProblem(null);
        await reload();
    };

    return (
        <div className="space-y-4">
            <PageHeader title="Property enquiries" description="A buyer's interest, usually in one property." actions={canManage ? <Button size="sm" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> New enquiry</Button> : undefined} />
            <FilterBar active={Boolean(status)} onClear={() => { setStatus(""); setPage(1); }}>
                <Field label="Status" htmlFor="en-s"><NativeSelect id="en-s" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}><option value="">All</option>{STATUSES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</NativeSelect></Field>
            </FilterBar>
            <DataTable<Enquiry>
                caption="Enquiries"
                columns={[
                    { key: "n", header: "Buyer", cell: (e) => <div><Link className="font-medium hover:underline" href={`/crm/contacts/${e.contact_id}`}>{e.name}</Link><span className="block text-xs text-muted-foreground">{e.phone}</span></div> },
                    { key: "p", header: "Property", cell: (e) => (e.property_id ? <Link className="hover:underline" href={`/crm/estate/properties/${e.property_id}`}>{e.property}</Link> : "Any property") },
                    { key: "b", header: "Budget", cell: (e) => formatMoney(e.budget), hideBelow: "md" },
                    { key: "br", header: "Broker", cell: (e) => e.broker ?? "—", hideBelow: "lg" },
                    { key: "d", header: "Received", cell: (e) => day(e.created_at.slice(0, 10)), hideBelow: "lg" },
                    { key: "s", header: "Status", cell: (e) => canManage ? (<NativeSelect aria-label={`Status of ${e.name}`} className="h-8 w-40" value={e.status} onChange={(ev) => void move(e.id, ev.target.value)}>{STATUSES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</NativeSelect>) : <State value={e.status} /> },
                ]}
                rows={data?.items}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(e) => e.id}
                empty={{ icon: MessageSquareText, title: status ? "No enquiry with this status" : "No enquiries yet", description: "Enquiries from calls and from your team appear here." }}
            />
            <Pager page={page} pageSize={25} total={data?.total ?? 0} onPage={setPage} />
            <Dialog open={adding} onOpenChange={(v) => { setAdding(v); if (!v) setProblem(null); }}>
                <DialogContent>
                    <DialogHeader><DialogTitle>New enquiry</DialogTitle><DialogDescription>Pick the buyer first. Add them under Buyers if they are new.</DialogDescription></DialogHeader>
                    <form onSubmit={create} className="grid gap-3">
                        <Field label="Buyer" htmlFor="ne-b"><ContactPicker id="ne-b" value={who} onChange={setWho} /></Field>
                        <Field label="Property (optional)" htmlFor="ne-p"><NativeSelect id="ne-p" value={f.property_id} onChange={(e) => setF({ ...f, property_id: e.target.value })}><option value="">Any property</option>{(props.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}</NativeSelect></Field>
                        <Field label="Broker" htmlFor="ne-br"><NativeSelect id="ne-br" value={f.assigned_broker_id} onChange={(e) => setF({ ...f, assigned_broker_id: e.target.value })}><option value="">Not assigned</option>{meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</NativeSelect></Field>
                        <Field label="Budget (₹)" htmlFor="ne-bu"><Input id="ne-bu" type="number" min={0} value={f.budget} onChange={(e) => setF({ ...f, budget: e.target.value })} /></Field>
                        <Field label="Notes" htmlFor="ne-n"><Input id="ne-n" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} maxLength={2000} /></Field>
                        {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
                        <DialogFooter><Button type="button" variant="outline" onClick={() => setAdding(false)}>Cancel</Button><Button type="submit" disabled={!who}>Save enquiry</Button></DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
        </div>
    );
}
