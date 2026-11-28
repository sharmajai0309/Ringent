"use client";

import { Download, Plus, Users } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";

import { bulkMembersApiV1CrmGymMembersBulkPost, exportMembersApiV1CrmGymMembersExportGet, listMembersApiV1CrmGymMembersGet } from "@/client/sdk.gen";
import { AddMemberDialog } from "@/components/crm/AddMemberDialog";
import { Field, NativeSelect, Pager } from "@/components/crm/fields";
import { type Column, DataTable, day, FilterBar, State, unwrap, useDebounced, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { useCrmMeta } from "@/lib/crm";

type Row = {
    contact_id: number; name: string | null; phone: string | null; member_code: string | null; trainer_name: string | null;
    plan_name: string | null; state: string; ends_on: string | null; days_left: number | null; payment_status?: string | null;
};
const STATES = ["active", "expiring_soon", "expired", "on_hold", "upcoming", "cancelled", "no_membership"] as const;
const STATE_WORDS: Record<string, string> = { active: "Active", expiring_soon: "Expiring soon", expired: "Expired", on_hold: "On hold", upcoming: "Starts soon", cancelled: "Cancelled", no_membership: "No membership" };
const PAGE_SIZE = 25;

function Members() {
    const router = useRouter();
    const params = useSearchParams();
    const { can } = usePermissions();
    const { meta } = useCrmMeta();
    const [q, setQ] = useState("");
    const [state, setState] = useState("");
    const [trainer, setTrainer] = useState("");
    const [sort, setSort] = useState("name");
    const [descending, setDescending] = useState(false);
    const [page, setPage] = useState(1);
    const [adding, setAdding] = useState(params.get("add") === "1");
    const [picked, setPicked] = useState<Set<number>>(new Set());
    const [bulkTrainer, setBulkTrainer] = useState<string | null>(null);
    const search = useDebounced(q);
    const canManage = can("crm.contacts.manage");

    const { data, error, loading, reload } = useLoad(
        async () =>
            unwrap(
                await listMembersApiV1CrmGymMembersGet({
                    query: { q: search || undefined, state: (state || undefined) as never, trainer_id: trainer ? Number(trainer) : undefined, sort: sort as never, descending, page, page_size: PAGE_SIZE },
                }),
                "Could not load members",
            ),
        [search, state, trainer, sort, descending, page],
    );

    const filtersOn = Boolean(q || state || trainer);
    const rows = (data?.items ?? []) as Row[];
    const toggle = (id: number) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

    const columns: Column<Row>[] = [
        ...(canManage ? [{ key: "pick", header: <span className="sr-only">Select</span>, cell: (r: Row) => <input type="checkbox" aria-label={`Select ${r.name ?? r.phone}`} checked={picked.has(r.contact_id)} onChange={() => toggle(r.contact_id)} />, className: "w-8" }] : []),
        { key: "member", header: "Member", cell: (r) => (<div><Link className="font-medium hover:underline" href={`/crm/gym/members/${r.contact_id}`}>{r.name ?? r.phone}</Link><div className="text-xs text-muted-foreground">{r.member_code ?? "—"} · {r.phone}</div></div>) },
        { key: "plan", header: "Plan", cell: (r) => r.plan_name ?? "—", hideBelow: "md" },
        { key: "state", header: "Status", cell: (r) => <State value={r.state} /> },
        { key: "ends", header: "Expires", cell: (r) => (r.ends_on ? <span>{day(r.ends_on)}{r.days_left !== null && r.state !== "expired" ? <span className="block text-xs text-muted-foreground">{r.days_left} days left</span> : null}</span> : "—"), hideBelow: "md" },
        { key: "trainer", header: "Trainer", cell: (r) => r.trainer_name ?? "—", hideBelow: "lg" },
        ...(meta?.can_view_payments ? [{ key: "pay", header: "Payment", cell: (r: Row) => <State value={r.payment_status} />, hideBelow: "lg" as const }] : []),
    ];

    const exportCsv = async () => {
        const response = await exportMembersApiV1CrmGymMembersExportGet({ parseAs: "text" as never });
        if (response.error) return toast.error(detailFromError(response.error, "Could not export"));
        const blob = new Blob([String(response.data)], { type: "text/csv" });
        const url = URL.createObjectURL(blob);
        const a = Object.assign(document.createElement("a"), { href: url, download: "members.csv" });
        a.click();
        URL.revokeObjectURL(url);
    };

    const applyBulk = async () => {
        const response = await bulkMembersApiV1CrmGymMembersBulkPost({ body: { contact_ids: [...picked], action: "assign_trainer", trainer_id: bulkTrainer ? Number(bulkTrainer) : null, confirm: true } });
        if (response.error) return toast.error(detailFromError(response.error, "Could not assign"));
        toast.success(`Trainer updated for ${(response.data as { changed: number }).changed} member(s)`);
        setBulkTrainer(null);
        setPicked(new Set());
        await reload();
    };

    return (
        <div className="space-y-4">
            <PageHeader
                title="Members"
                description="Everyone who has joined your gym."
                actions={
                    <>
                        {canManage && <Button variant="outline" size="sm" onClick={() => void exportCsv()}><Download className="h-4 w-4" /> Export</Button>}
                        {canManage && <Button size="sm" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add member</Button>}
                    </>
                }
            />
            <FilterBar active={filtersOn} onClear={() => { setQ(""); setState(""); setTrainer(""); setPage(1); }}>
                <Field label="Search" htmlFor="f-q"><Input id="f-q" className="w-56" placeholder="Name, phone or member ID" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></Field>
                <Field label="Status" htmlFor="f-state">
                    <NativeSelect id="f-state" value={state} onChange={(e) => { setState(e.target.value); setPage(1); }}>
                        <option value="">All</option>
                        {STATES.map((s) => <option key={s} value={s}>{STATE_WORDS[s]}</option>)}
                    </NativeSelect>
                </Field>
                <Field label="Trainer" htmlFor="f-trainer">
                    <NativeSelect id="f-trainer" value={trainer} onChange={(e) => { setTrainer(e.target.value); setPage(1); }}>
                        <option value="">Anyone</option>
                        {meta?.staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                    </NativeSelect>
                </Field>
                <Field label="Sort by" htmlFor="f-sort">
                    <NativeSelect id="f-sort" value={`${sort}:${descending ? "desc" : "asc"}`} onChange={(e) => { const [s, d] = e.target.value.split(":"); setSort(s); setDescending(d === "desc"); }}>
                        <option value="name:asc">Name (A–Z)</option><option value="name:desc">Name (Z–A)</option>
                        <option value="expiry:asc">Expiry (soonest)</option><option value="expiry:desc">Expiry (latest)</option>
                        <option value="joined:desc">Newest members</option><option value="joined:asc">Oldest members</option>
                    </NativeSelect>
                </Field>
            </FilterBar>
            {picked.size > 0 && (
                <div className="flex items-center gap-3 rounded-lg border bg-muted/40 p-3 text-sm" role="status">
                    <span>{picked.size} selected</span>
                    <Button size="sm" variant="outline" onClick={() => setBulkTrainer("")}>Assign trainer</Button>
                    <Button size="sm" variant="ghost" onClick={() => setPicked(new Set())}>Clear</Button>
                </div>
            )}
            <DataTable
                caption="Members"
                columns={columns}
                rows={rows}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(r) => r.contact_id}
                empty={{ icon: Users, title: filtersOn ? "No member matches these filters" : "No members yet", description: filtersOn ? "Try a different search or clear the filters." : "Add your first member to get started.", action: canManage && !filtersOn ? <Button onClick={() => setAdding(true)}>Add member</Button> : undefined }}
            />
            <Pager page={page} pageSize={PAGE_SIZE} total={data?.total ?? 0} onPage={setPage} />
            <AddMemberDialog open={adding} onOpenChange={setAdding} onAdded={(id) => router.push(`/crm/gym/members/${id}`)} />
            <Dialog open={bulkTrainer !== null} onOpenChange={(v) => !v && setBulkTrainer(null)}>
                <DialogContent>
                    <DialogHeader>
                        <DialogTitle>Assign a trainer</DialogTitle>
                        <DialogDescription>This changes the trainer of {picked.size} member(s). Members without a profile are skipped.</DialogDescription>
                    </DialogHeader>
                    <NativeSelect aria-label="Trainer" value={bulkTrainer ?? ""} onChange={(e) => setBulkTrainer(e.target.value)}>
                        <option value="">No trainer (remove)</option>
                        {meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                    </NativeSelect>
                    <DialogFooter>
                        <Button variant="outline" onClick={() => setBulkTrainer(null)}>Cancel</Button>
                        <Button onClick={() => void applyBulk()}>Confirm and assign</Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}

export default function MembersPage() {
    return <Suspense><Members /></Suspense>;
}
