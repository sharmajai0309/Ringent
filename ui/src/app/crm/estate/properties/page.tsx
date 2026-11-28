"use client";

import { Building2, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";

import { createPropertyApiV1CrmEstatePropertiesPost, listPropertiesApiV1CrmEstatePropertiesGet } from "@/client/sdk.gen";
import { Field, NativeSelect, Pager } from "@/components/crm/fields";
import { DataTable, FilterBar, State, unwrap, useDebounced, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, humanize, useCrmMeta } from "@/lib/crm";
import { type Property,PROPERTY_TYPES } from "@/lib/estate";

const STATUSES = ["draft", "available", "under_offer", "sold", "rented", "withdrawn"];
const PAGE_SIZE = 25;
const EMPTY = { title: "", property_type: "apartment", purpose: "sale", locality: "", city: "", price: "", area_sqft: "", bedrooms: "", assigned_broker_id: "", status: "draft" };

function Properties() {
    const router = useRouter();
    const params = useSearchParams();
    const { can } = usePermissions();
    const { meta } = useCrmMeta();
    const [q, setQ] = useState("");
    const [status, setStatus] = useState("");
    const [type, setType] = useState("");
    const [purpose, setPurpose] = useState("");
    const [city, setCity] = useState("");
    const [maxPrice, setMaxPrice] = useState("");
    const [sort, setSort] = useState("newest");
    const [page, setPage] = useState(1);
    const [adding, setAdding] = useState(params.get("add") === "1");
    const [f, setF] = useState(EMPTY);
    const [problem, setProblem] = useState<string | null>(null);
    const search = useDebounced(q), cityQ = useDebounced(city);
    const canManage = can("crm.contacts.manage");

    const { data, error, loading, reload } = useLoad(
        async () => unwrap(await listPropertiesApiV1CrmEstatePropertiesGet({ query: { q: search || undefined, status: (status || undefined) as never, property_type: (type || undefined) as never, purpose: (purpose || undefined) as never, city: cityQ || undefined, max_price: maxPrice || undefined, sort: sort as never, page, page_size: PAGE_SIZE } }), "Could not load properties") as { items: Property[]; total: number },
        [search, status, type, purpose, cityQ, maxPrice, sort, page],
    );
    const filtersOn = Boolean(q || status || type || purpose || city || maxPrice);
    const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF((s) => ({ ...s, [k]: e.target.value }));

    const create = async (e: React.FormEvent) => {
        e.preventDefault();
        const body: Record<string, unknown> = { title: f.title.trim(), property_type: f.property_type, purpose: f.purpose, status: f.status };
        for (const k of ["locality", "city", "price", "area_sqft"] as const) if (f[k]) body[k] = f[k];
        if (f.bedrooms) body.bedrooms = Number(f.bedrooms);
        if (f.assigned_broker_id) body.assigned_broker_id = Number(f.assigned_broker_id);
        const r = await createPropertyApiV1CrmEstatePropertiesPost({ body: body as never });
        if (r.error) return setProblem(detailFromError(r.error, "Could not add the property"));
        toast.success("Property added");
        setAdding(false);
        setF(EMPTY);
        setProblem(null);
        router.push(`/crm/estate/properties/${(r.data as { id: number }).id}`);
    };

    return (
        <div className="space-y-4">
            <PageHeader title="Properties" description="Everything you list, rent or sell." actions={canManage ? <Button size="sm" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add property</Button> : undefined} />
            <FilterBar active={filtersOn} onClear={() => { setQ(""); setStatus(""); setType(""); setPurpose(""); setCity(""); setMaxPrice(""); setPage(1); }}>
                <Field label="Search" htmlFor="pf-q"><Input id="pf-q" className="w-52" placeholder="Title, area or address" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} /></Field>
                <Field label="Status" htmlFor="pf-s"><NativeSelect id="pf-s" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}><option value="">All</option>{STATUSES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</NativeSelect></Field>
                <Field label="Type" htmlFor="pf-t"><NativeSelect id="pf-t" value={type} onChange={(e) => { setType(e.target.value); setPage(1); }}><option value="">All</option>{PROPERTY_TYPES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</NativeSelect></Field>
                <Field label="For" htmlFor="pf-p"><NativeSelect id="pf-p" value={purpose} onChange={(e) => { setPurpose(e.target.value); setPage(1); }}><option value="">Sale and rent</option><option value="sale">Sale</option><option value="rent">Rent</option></NativeSelect></Field>
                <Field label="City" htmlFor="pf-c"><Input id="pf-c" className="w-36" value={city} onChange={(e) => { setCity(e.target.value); setPage(1); }} /></Field>
                <Field label="Max price (₹)" htmlFor="pf-m"><Input id="pf-m" className="w-36" type="number" min={0} value={maxPrice} onChange={(e) => { setMaxPrice(e.target.value); setPage(1); }} /></Field>
                <Field label="Sort" htmlFor="pf-o"><NativeSelect id="pf-o" value={sort} onChange={(e) => setSort(e.target.value)}><option value="newest">Newest</option><option value="price_asc">Price: low to high</option><option value="price_desc">Price: high to low</option><option value="title">Title</option></NativeSelect></Field>
            </FilterBar>
            <DataTable<Property>
                caption="Properties"
                columns={[
                    { key: "t", header: "Property", cell: (p) => <div><Link className="font-medium hover:underline" href={`/crm/estate/properties/${p.id}`}>{p.title}</Link><span className="block text-xs text-muted-foreground">{[p.locality, p.city].filter(Boolean).join(", ") || "No location"}</span></div> },
                    { key: "ty", header: "Type", cell: (p) => <span>{humanize(p.property_type)} · for {p.purpose}</span>, hideBelow: "md" },
                    { key: "pr", header: "Price", cell: (p) => formatMoney(p.price) },
                    { key: "sz", header: "Size", cell: (p) => [p.bedrooms !== null ? `${p.bedrooms} bed` : null, p.area_sqft ? `${Math.round(Number(p.area_sqft))} sq ft` : null].filter(Boolean).join(" · ") || "—", hideBelow: "lg" },
                    { key: "st", header: "Status", cell: (p) => <State value={p.status} /> },
                    { key: "br", header: "Broker", cell: (p) => p.broker ?? "—", hideBelow: "lg" },
                ]}
                rows={data?.items}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(p) => p.id}
                empty={{ icon: Building2, title: filtersOn ? "No property matches these filters" : "No properties yet", description: filtersOn ? "Try different filters." : "Add your first property.", action: canManage && !filtersOn ? <Button onClick={() => setAdding(true)}>Add property</Button> : undefined }}
            />
            <Pager page={page} pageSize={PAGE_SIZE} total={data?.total ?? 0} onPage={setPage} />
            <Dialog open={adding} onOpenChange={(v) => { setAdding(v); if (!v) setProblem(null); }}>
                <DialogContent className="max-w-xl">
                    <DialogHeader><DialogTitle>Add a property</DialogTitle><DialogDescription>You can add the seller, documents and more details on the next page.</DialogDescription></DialogHeader>
                    <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
                        <Field label="Title" htmlFor="np-t" className="sm:col-span-2"><Input id="np-t" required minLength={2} value={f.title} onChange={set("title")} placeholder="3 BHK in Koramangala" autoFocus /></Field>
                        <Field label="Type" htmlFor="np-ty"><NativeSelect id="np-ty" value={f.property_type} onChange={set("property_type")}>{PROPERTY_TYPES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</NativeSelect></Field>
                        <Field label="For" htmlFor="np-pu"><NativeSelect id="np-pu" value={f.purpose} onChange={set("purpose")}><option value="sale">Sale</option><option value="rent">Rent</option></NativeSelect></Field>
                        <Field label="Area / locality" htmlFor="np-l"><Input id="np-l" value={f.locality} onChange={set("locality")} /></Field>
                        <Field label="City" htmlFor="np-c"><Input id="np-c" value={f.city} onChange={set("city")} /></Field>
                        <Field label="Price (₹)" htmlFor="np-p" hint="Needed before it can be listed as available"><Input id="np-p" type="number" min={0} value={f.price} onChange={set("price")} /></Field>
                        <Field label="Size (sq ft)" htmlFor="np-a"><Input id="np-a" type="number" min={1} value={f.area_sqft} onChange={set("area_sqft")} /></Field>
                        <Field label="Bedrooms" htmlFor="np-b"><Input id="np-b" type="number" min={0} max={50} value={f.bedrooms} onChange={set("bedrooms")} /></Field>
                        <Field label="Broker" htmlFor="np-br"><NativeSelect id="np-br" value={f.assigned_broker_id} onChange={set("assigned_broker_id")}><option value="">Not assigned</option>{meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</NativeSelect></Field>
                        <Field label="Status" htmlFor="np-st"><NativeSelect id="np-st" value={f.status} onChange={set("status")}><option value="draft">Draft</option><option value="available">Available</option></NativeSelect></Field>
                        {problem && <p role="alert" className="text-sm text-destructive sm:col-span-2">{problem}</p>}
                        <DialogFooter className="sm:col-span-2"><Button type="button" variant="outline" onClick={() => setAdding(false)}>Cancel</Button><Button type="submit" disabled={f.title.trim().length < 2}>Add property</Button></DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
        </div>
    );
}

export default function PropertiesPage() {
    return <Suspense><Properties /></Suspense>;
}
