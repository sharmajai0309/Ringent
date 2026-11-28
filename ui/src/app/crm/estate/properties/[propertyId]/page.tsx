"use client";

import { ArrowLeft, FilePlus2, HandCoins, MapPin, Megaphone } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { addDocumentApiV1CrmEstatePropertiesPropertyIdDocumentsPost, bookVisitApiV1CrmEstateSiteVisitsPost, createListingApiV1CrmEstatePropertiesPropertyIdListingsPost, createOfferApiV1CrmEstateOffersPost, propertyDetailApiV1CrmEstatePropertiesPropertyIdGet, removeDocumentApiV1CrmEstatePropertiesPropertyIdDocumentsDocumentIdDelete, updateListingApiV1CrmEstateListingsListingIdPatch, updatePropertyApiV1CrmEstatePropertiesPropertyIdPatch } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { ContactPicker } from "@/components/crm/ContactPicker";
import { Field, NativeSelect } from "@/components/crm/fields";
import { DataTable, SectionCard, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, humanize, useCrmMeta } from "@/lib/crm";
import type { PropertyDetail } from "@/lib/estate";

const NEXT: Record<string, string[]> = { draft: ["available", "withdrawn"], available: ["under_offer", "sold", "rented", "withdrawn", "draft"], under_offer: ["available", "sold", "rented", "withdrawn"], sold: [], rented: ["available"], withdrawn: ["available", "draft"] };
type Kind = "visit" | "offer" | "document" | "listing" | null;

export default function PropertyPage() {
    const { propertyId } = useParams<{ propertyId: string }>();
    const id = Number(propertyId);
    const { can } = usePermissions();
    const { meta } = useCrmMeta();
    const [kind, setKind] = useState<Kind>(null);
    const [who, setWho] = useState<ContactOut | null>(null);
    const [f, setF] = useState<Record<string, string>>({});
    const [problem, setProblem] = useState<string | null>(null);
    const { data, error, loading, reload } = useLoad<PropertyDetail>(async () => unwrap(await propertyDetailApiV1CrmEstatePropertiesPropertyIdGet({ path: { property_id: id } }), "Could not load this property") as PropertyDetail, [id]);
    const set = (k: string) => (e: { target: { value: string } }) => setF((s) => ({ ...s, [k]: e.target.value }));
    const close = () => { setKind(null); setWho(null); setF({}); setProblem(null); };
    const canManage = can("crm.contacts.manage"), canBook = can("crm.appointments.manage"), canOffer = can("crm.leads.manage", "crm.contacts.manage");

    const run = async (call: () => Promise<{ error?: unknown }>, ok: string) => {
        const r = await call();
        if (r.error) return setProblem(detailFromError(r.error, "That did not work"));
        toast.success(ok);
        close();
        await reload();
    };
    const submit = (e: React.FormEvent) => {
        e.preventDefault();
        if (kind === "visit" && who) return run(() => bookVisitApiV1CrmEstateSiteVisitsPost({ body: { property_id: id, contact_id: who.id, broker_id: f.broker ? Number(f.broker) : null, starts_at: new Date(f.start).toISOString(), ends_at: new Date(f.end).toISOString() } }), "Site visit booked");
        if (kind === "offer" && who) return run(() => createOfferApiV1CrmEstateOffersPost({ body: { property_id: id, contact_id: who.id, amount: f.amount, notes: f.notes || null } }), "Offer recorded");
        if (kind === "document") return run(() => addDocumentApiV1CrmEstatePropertiesPropertyIdDocumentsPost({ path: { property_id: id }, body: { name: f.name, kind: (f.dkind || "other") as never, reference: f.reference || null } }), "Document recorded");
        if (kind === "listing") return run(() => createListingApiV1CrmEstatePropertiesPropertyIdListingsPost({ path: { property_id: id }, body: { channel: (f.channel || "own") as never, reference: f.reference || null, price: f.price || null } }), "Listing added");
    };
    const status = async (next: string) => {
        const r = await updatePropertyApiV1CrmEstatePropertiesPropertyIdPatch({ path: { property_id: id }, body: { status: next as never } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not change the status"));
        toast.success(`Now ${humanize(next).toLowerCase()}`);
        await reload();
    };

    if (error) return <div role="alert" className="rounded-lg border border-destructive/30 p-6 text-sm">{error} <Link className="underline" href="/crm/estate/properties">Back to properties</Link></div>;
    if (loading && !data) return <div className="space-y-3" aria-busy><div className="h-10 w-64 animate-pulse rounded bg-muted" /><div className="h-48 animate-pulse rounded-xl bg-muted" /></div>;
    if (!data) return null;

    return (
        <div className="space-y-6">
            <Link href="/crm/estate/properties" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-4 w-4" /> Properties</Link>
            <PageHeader
                title={data.title}
                description={<span>{[data.locality, data.city].filter(Boolean).join(", ") || "No location"} · {humanize(data.property_type)} for {data.purpose} · {formatMoney(data.price)}</span>}
                actions={<>
                    <State value={data.status} />
                    {canManage && NEXT[data.status]?.length > 0 && (
                        <NativeSelect aria-label="Change status" className="h-9 w-44" value="" onChange={(e) => e.target.value && void status(e.target.value)}>
                            <option value="">Change status…</option>
                            {NEXT[data.status].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
                        </NativeSelect>
                    )}
                </>}
            />
            <Tabs defaultValue="details">
                <TabsList className="flex-wrap">
                    <TabsTrigger value="details">Details</TabsTrigger>
                    <TabsTrigger value="enquiries">Enquiries ({data.enquiries.length})</TabsTrigger>
                    <TabsTrigger value="visits">Site visits ({data.site_visits.length})</TabsTrigger>
                    <TabsTrigger value="offers">Offers ({data.offers.length})</TabsTrigger>
                    <TabsTrigger value="listings">Listings ({data.listings.length})</TabsTrigger>
                    <TabsTrigger value="documents">Documents ({data.documents.length})</TabsTrigger>
                </TabsList>
                <TabsContent value="details" className="mt-4">
                    <SectionCard title="About this property">
                        <dl className="grid grid-cols-[9rem_1fr] gap-y-2 text-sm">
                            <dt className="text-muted-foreground">Address</dt><dd>{data.address ?? "—"}</dd>
                            <dt className="text-muted-foreground">Size</dt><dd>{[data.bedrooms !== null ? `${data.bedrooms} bedrooms` : null, data.bathrooms !== null ? `${data.bathrooms} bathrooms` : null, data.area_sqft ? `${Math.round(Number(data.area_sqft))} sq ft` : null].filter(Boolean).join(" · ") || "—"}</dd>
                            <dt className="text-muted-foreground">Seller</dt><dd>{data.seller_contact_id ? <Link className="hover:underline" href={`/crm/contacts/${data.seller_contact_id}`}>{data.seller}</Link> : "Not set"}</dd>
                            <dt className="text-muted-foreground">Broker</dt><dd>{data.broker ?? "Not assigned"}</dd>
                            {Object.entries(data.attributes ?? {}).map(([k, v]) => <><dt key={`k${k}`} className="text-muted-foreground">{humanize(k)}</dt><dd key={`v${k}`}>{String(v)}</dd></>)}
                            <dt className="text-muted-foreground">Description</dt><dd>{data.description ?? "—"}</dd>
                        </dl>
                    </SectionCard>
                </TabsContent>
                <TabsContent value="enquiries" className="mt-4">
                    <SectionCard title="Enquiries">
                        <DataTable<PropertyDetail["enquiries"][number]> caption="Enquiries" columns={[{ key: "n", header: "Buyer", cell: (e) => <Link className="font-medium hover:underline" href={`/crm/contacts/${e.contact_id}`}>{e.name}</Link> }, { key: "s", header: "Status", cell: (e) => <State value={e.status} /> }]} rows={data.enquiries} rowKey={(e) => e.id} empty={{ icon: Megaphone, title: "No enquiries for this property yet" }} />
                    </SectionCard>
                </TabsContent>
                <TabsContent value="visits" className="mt-4">
                    <SectionCard title="Site visits" actions={canBook && ["available", "under_offer"].includes(data.status) ? <Button size="sm" onClick={() => setKind("visit")}><MapPin className="h-4 w-4" /> Book a visit</Button> : undefined}>
                        <DataTable<PropertyDetail["site_visits"][number]> caption="Site visits" columns={[{ key: "t", header: "When", cell: (v) => new Date(v.starts_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) }, { key: "n", header: "Buyer", cell: (v) => v.name }, { key: "o", header: "Outcome", cell: (v) => (v.outcome ? humanize(v.outcome) : "—"), hideBelow: "md" }, { key: "s", header: "Status", cell: (v) => <State value={v.status} /> }]} rows={data.site_visits} rowKey={(v) => v.id} empty={{ icon: MapPin, title: "No visits yet" }} />
                    </SectionCard>
                </TabsContent>
                <TabsContent value="offers" className="mt-4">
                    <SectionCard title="Offers" actions={canOffer && ["available", "under_offer"].includes(data.status) ? <Button size="sm" onClick={() => setKind("offer")}><HandCoins className="h-4 w-4" /> Add offer</Button> : undefined}>
                        <DataTable<PropertyDetail["offers"][number]> caption="Offers" columns={[{ key: "n", header: "Buyer", cell: (o) => <Link className="hover:underline" href={`/crm/contacts/${o.contact_id}`}>{o.name}</Link> }, { key: "a", header: "Offer", cell: (o) => <span className="font-semibold">{formatMoney(o.amount)}</span> }, { key: "s", header: "Status", cell: (o) => <State value={o.status} /> }]} rows={data.offers} rowKey={(o) => o.id} empty={{ icon: HandCoins, title: "No offers yet" }} />
                        <p className="mt-3 text-xs text-muted-foreground">Accept, counter or reject offers from the Offers page.</p>
                    </SectionCard>
                </TabsContent>
                <TabsContent value="listings" className="mt-4">
                    <SectionCard title="Listings" description="Where this property is advertised." actions={canManage && ["available", "under_offer"].includes(data.status) ? <Button size="sm" onClick={() => setKind("listing")}><Megaphone className="h-4 w-4" /> Add listing</Button> : undefined}>
                        <DataTable<PropertyDetail["listings"][number]> caption="Listings" columns={[{ key: "c", header: "Channel", cell: (l) => humanize(l.channel) }, { key: "r", header: "Reference", cell: (l) => l.reference ?? "—" }, { key: "p", header: "Price", cell: (l) => formatMoney(l.price) }, { key: "s", header: "Status", cell: (l) => <State value={l.status} /> }, ...(canManage ? [{ key: "x", header: <span className="sr-only">Actions</span>, cell: (l: PropertyDetail["listings"][number]) => <Button size="sm" variant="ghost" onClick={() => void run(() => updateListingApiV1CrmEstateListingsListingIdPatch({ path: { listing_id: l.id }, body: { status: l.status === "active" ? "paused" : "active" } }), "Listing updated")}>{l.status === "active" ? "Pause" : "Activate"}</Button> }] : [])]} rows={data.listings} rowKey={(l) => l.id} empty={{ icon: Megaphone, title: "Not listed anywhere yet" }} />
                    </SectionCard>
                </TabsContent>
                <TabsContent value="documents" className="mt-4">
                    <SectionCard title="Document records" description="A list of the documents and where they are kept. Files are not uploaded here." actions={canManage ? <Button size="sm" onClick={() => setKind("document")}><FilePlus2 className="h-4 w-4" /> Add record</Button> : undefined}>
                        <DataTable<PropertyDetail["documents"][number]> caption="Documents" columns={[{ key: "n", header: "Document", cell: (d) => <span className="font-medium">{d.name}</span> }, { key: "k", header: "Kind", cell: (d) => humanize(d.kind) }, { key: "r", header: "Kept at", cell: (d) => d.reference ?? "—", hideBelow: "md" }, ...(canManage ? [{ key: "x", header: <span className="sr-only">Actions</span>, cell: (d: PropertyDetail["documents"][number]) => <Button size="sm" variant="ghost" onClick={() => void run(() => removeDocumentApiV1CrmEstatePropertiesPropertyIdDocumentsDocumentIdDelete({ path: { property_id: id, document_id: d.id } }), "Record removed")}>Remove</Button> }] : [])]} rows={data.documents} rowKey={(d) => d.id} empty={{ icon: FilePlus2, title: "No document records yet" }} />
                    </SectionCard>
                </TabsContent>
            </Tabs>
            <Dialog open={kind !== null} onOpenChange={(v) => !v && close()}>
                <DialogContent>
                    <DialogHeader><DialogTitle>{kind === "visit" ? "Book a site visit" : kind === "offer" ? "Add an offer" : kind === "document" ? "Add a document record" : "Add a listing"}</DialogTitle></DialogHeader>
                    <form onSubmit={submit} className="grid gap-3">
                        {(kind === "visit" || kind === "offer") && <Field label="Buyer" htmlFor="pd-b"><ContactPicker id="pd-b" value={who} onChange={setWho} /></Field>}
                        {kind === "visit" && (<>
                            <Field label="Broker" htmlFor="pd-br"><NativeSelect id="pd-br" value={f.broker ?? ""} onChange={set("broker")}><option value="">{data.broker ? `${data.broker} (this property's broker)` : "Not assigned"}</option>{meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</NativeSelect></Field>
                            <div className="grid grid-cols-2 gap-3"><Field label="Starts" htmlFor="pd-s"><Input id="pd-s" type="datetime-local" required value={f.start ?? ""} onChange={set("start")} /></Field><Field label="Ends" htmlFor="pd-e"><Input id="pd-e" type="datetime-local" required min={f.start} value={f.end ?? ""} onChange={set("end")} /></Field></div>
                        </>)}
                        {kind === "offer" && (<><Field label="Offer amount (₹)" htmlFor="pd-a"><Input id="pd-a" type="number" min={1} required value={f.amount ?? ""} onChange={set("amount")} /></Field><Field label="Notes" htmlFor="pd-n"><Input id="pd-n" value={f.notes ?? ""} onChange={set("notes")} /></Field></>)}
                        {kind === "document" && (<>
                            <Field label="Name" htmlFor="pd-dn"><Input id="pd-dn" required value={f.name ?? ""} onChange={set("name")} maxLength={160} /></Field>
                            <Field label="Kind" htmlFor="pd-dk"><NativeSelect id="pd-dk" value={f.dkind ?? "other"} onChange={set("dkind")}>{["title_deed", "sale_agreement", "tax_receipt", "approval", "floor_plan", "photo", "other"].map((k) => <option key={k} value={k}>{humanize(k)}</option>)}</NativeSelect></Field>
                            <Field label="Where it is kept" htmlFor="pd-dr"><Input id="pd-dr" value={f.reference ?? ""} onChange={set("reference")} maxLength={300} /></Field>
                        </>)}
                        {kind === "listing" && (<>
                            <Field label="Channel" htmlFor="pd-lc"><NativeSelect id="pd-lc" value={f.channel ?? "own"} onChange={set("channel")}><option value="own">Own website or word of mouth</option><option value="99acres">99acres</option><option value="magicbricks">MagicBricks</option><option value="housing">Housing.com</option><option value="other">Other</option></NativeSelect></Field>
                            <Field label="Portal reference" htmlFor="pd-lr"><Input id="pd-lr" value={f.reference ?? ""} onChange={set("reference")} /></Field>
                            <Field label="Listed price (₹)" htmlFor="pd-lp"><Input id="pd-lp" type="number" min={0} value={f.price ?? ""} onChange={set("price")} /></Field>
                        </>)}
                        {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
                        <DialogFooter><Button type="button" variant="outline" onClick={close}>Cancel</Button><Button type="submit" disabled={(kind === "visit" || kind === "offer") && !who}>Save</Button></DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
        </div>
    );
}
