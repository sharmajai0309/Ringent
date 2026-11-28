"use client";

import { Plus, UsersRound } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { createPartyApiV1CrmEstatePartiesPost, listPartiesApiV1CrmEstatePartiesGet } from "@/client/sdk.gen";
import { Field, NativeSelect, Pager } from "@/components/crm/fields";
import { DataTable, FilterBar, unwrap, useDebounced, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, humanize } from "@/lib/crm";
import type { Party } from "@/lib/estate";
import { PROPERTY_TYPES } from "@/lib/estate";

const EMPTY = { name: "", phone: "", email: "", looking_to: "buy", budget_min: "", budget_max: "", preferred_locations: "", property_type: "" };

/** Buyers and sellers are the same people-list seen by role; one person can be both. */
export function PartiesPage({ role }: { role: "buyer" | "seller" }) {
    const { can } = usePermissions();
    const [q, setQ] = useState("");
    const [page, setPage] = useState(1);
    const [adding, setAdding] = useState(false);
    const [f, setF] = useState(EMPTY);
    const [problem, setProblem] = useState<string | null>(null);
    const search = useDebounced(q);
    const word = role === "buyer" ? "buyer" : "seller";
    const { data, error, loading, reload } = useLoad(async () => unwrap(await listPartiesApiV1CrmEstatePartiesGet({ query: { role, q: search || undefined, page, page_size: 25 } }), `Could not load ${word}s`) as { items: Party[]; total: number }, [role, search, page]);
    const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF((s) => ({ ...s, [k]: e.target.value }));

    const create = async (e: React.FormEvent) => {
        e.preventDefault();
        const body: Record<string, unknown> = { name: f.name.trim(), phone: f.phone.trim(), roles: [role] };
        if (f.email.trim()) body.email = f.email.trim();
        if (role === "buyer") {
            body.looking_to = f.looking_to;
            if (f.budget_min) body.budget_min = f.budget_min;
            if (f.budget_max) body.budget_max = f.budget_max;
            if (f.preferred_locations) body.preferred_locations = f.preferred_locations;
            if (f.property_type) body.property_types = [f.property_type];
        }
        const r = await createPartyApiV1CrmEstatePartiesPost({ body: body as never });
        if (r.error) return setProblem(detailFromError(r.error, `Could not add the ${word}`));
        toast.success(`${humanize(word)} added`);
        setAdding(false);
        setF(EMPTY);
        setProblem(null);
        await reload();
    };

    return (
        <div className="space-y-4">
            <PageHeader title={role === "buyer" ? "Buyers" : "Sellers"} description={role === "buyer" ? "People looking to buy or rent, with their budget and what they want." : "Owners who want to sell or rent out a property."} actions={can("crm.contacts.manage", "crm.leads.manage") ? <Button size="sm" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add {word}</Button> : undefined} />
            <FilterBar active={Boolean(q)} onClear={() => { setQ(""); setPage(1); }}>
                <Field label="Search" htmlFor="pa-q"><Input id="pa-q" className="w-64" placeholder="Name, phone or email" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></Field>
            </FilterBar>
            <DataTable<Party>
                caption={`${humanize(word)}s`}
                columns={[
                    { key: "n", header: "Name", cell: (p) => <div><Link className="font-medium hover:underline" href={`/crm/contacts/${p.contact_id}`}>{p.name}</Link><span className="block text-xs text-muted-foreground">{p.phone}{p.roles.length > 1 ? " · also " + (role === "buyer" ? "a seller" : "a buyer") : ""}</span></div> },
                    ...(role === "buyer" ? [
                        { key: "w", header: "Looking to", cell: (p: Party) => humanize(p.looking_to ?? "") || "—", hideBelow: "md" as const },
                        { key: "b", header: "Budget", cell: (p: Party) => (p.budget_min || p.budget_max ? `${formatMoney(p.budget_min)} – ${formatMoney(p.budget_max)}` : "—") },
                        { key: "l", header: "Wants", cell: (p: Party) => [p.preferred_locations, ...p.property_types.map(humanize)].filter(Boolean).join(" · ") || "—", hideBelow: "lg" as const },
                    ] : []),
                    { key: "e", header: "Email", cell: (p) => p.email ?? "—", hideBelow: "lg" },
                ]}
                rows={data?.items}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(p) => p.contact_id}
                empty={{ icon: UsersRound, title: q ? `No ${word} matches` : `No ${word}s yet`, description: q ? "Try a different search." : `Add your first ${word}.` }}
            />
            <Pager page={page} pageSize={25} total={data?.total ?? 0} onPage={setPage} />
            <Dialog open={adding} onOpenChange={(v) => { setAdding(v); if (!v) setProblem(null); }}>
                <DialogContent className="max-w-xl">
                    <DialogHeader><DialogTitle>Add a {word}</DialogTitle><DialogDescription>A person with this phone number is never added twice.</DialogDescription></DialogHeader>
                    <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
                        <Field label="Name" htmlFor="pn"><Input id="pn" required value={f.name} onChange={set("name")} autoFocus /></Field>
                        <Field label="Phone" htmlFor="pp"><Input id="pp" required inputMode="tel" value={f.phone} onChange={set("phone")} /></Field>
                        <Field label="Email (optional)" htmlFor="pe" className="sm:col-span-2"><Input id="pe" type="email" value={f.email} onChange={set("email")} /></Field>
                        {role === "buyer" && (<>
                            <Field label="Looking to" htmlFor="pl"><NativeSelect id="pl" value={f.looking_to} onChange={set("looking_to")}><option value="buy">Buy</option><option value="rent">Rent</option></NativeSelect></Field>
                            <Field label="Property type" htmlFor="pt"><NativeSelect id="pt" value={f.property_type} onChange={set("property_type")}><option value="">Any</option>{PROPERTY_TYPES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}</NativeSelect></Field>
                            <Field label="Budget from (₹)" htmlFor="pb1"><Input id="pb1" type="number" min={0} value={f.budget_min} onChange={set("budget_min")} /></Field>
                            <Field label="Budget up to (₹)" htmlFor="pb2"><Input id="pb2" type="number" min={0} value={f.budget_max} onChange={set("budget_max")} /></Field>
                            <Field label="Preferred areas" htmlFor="pla" className="sm:col-span-2"><Input id="pla" value={f.preferred_locations} onChange={set("preferred_locations")} /></Field>
                        </>)}
                        {problem && <p role="alert" className="text-sm text-destructive sm:col-span-2">{problem}</p>}
                        <DialogFooter className="sm:col-span-2"><Button type="button" variant="outline" onClick={() => setAdding(false)}>Cancel</Button><Button type="submit" disabled={!f.name.trim() || !f.phone.trim()}>Add {word}</Button></DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
        </div>
    );
}
