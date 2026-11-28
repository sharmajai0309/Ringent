"use client";

import { Download, Plus, Search, Users } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { exportContactsApiV1CrmContactsExportGet, listContactsApiV1CrmContactsGet } from "@/client/sdk.gen";
import type { ContactPage } from "@/client/types.gen";
import { ContactFormDialog } from "@/components/crm/ContactFormDialog";
import { NativeSelect, Pager } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { crmLabel, humanize, lifecycleTone, memberLabel, stageName, useCrmMeta } from "@/lib/crm";
import { formatDate } from "@/lib/dateTime";

type Lifecycle = "lead" | "customer" | "inactive";
type Sort = "-created_at" | "created_at" | "-updated_at" | "name" | "-name";
const PAGE_SIZE = 25;

function ContactsList() {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const timezone = useOrganizationTimezone();
    const router = useRouter();
    const params = useSearchParams();
    const [lifecycle, setLifecycle] = useState<string>(params.get("lifecycle") ?? "");
    const [stage, setStage] = useState(params.get("stage") ?? "");
    const [assigned, setAssigned] = useState("");
    const [sort, setSort] = useState<Sort>("-created_at");
    const [query, setQuery] = useState("");
    const [search, setSearch] = useState("");
    const [page, setPage] = useState(1);
    const [data, setData] = useState<ContactPage | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [creating, setCreating] = useState(false);

    useEffect(() => {
        const timer = setTimeout(() => { setSearch(query.trim()); setPage(1); }, 300);
        return () => clearTimeout(timer);
    }, [query]);

    const load = useCallback(async () => {
        const response = await listContactsApiV1CrmContactsGet({
            query: {
                lifecycle: (lifecycle || undefined) as Lifecycle | undefined,
                stage_id: stage ? Number(stage) : undefined,
                assigned_user_id: assigned ? Number(assigned) : undefined,
                q: search || undefined,
                sort,
                page,
                page_size: PAGE_SIZE,
            },
        });
        setError(response.error ? detailFromError(response.error, "Could not load") : null);
        setData(response.data ?? null);
    }, [lifecycle, stage, assigned, search, sort, page]);

    useEffect(() => {
        void load();
    }, [load]);

    const exportCsv = async () => {
        const response = await exportContactsApiV1CrmContactsExportGet({
            query: { lifecycle: (lifecycle || undefined) as Lifecycle | undefined },
            parseAs: "blob",
        });
        if (response.error || !response.data) {
            toast.error(detailFromError(response.error, "Could not export"));
            return;
        }
        const url = URL.createObjectURL(response.data as Blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "contacts.csv";
        link.click();
        URL.revokeObjectURL(url);
    };

    const canCreate = can("crm.contacts.manage", "crm.leads.manage");
    const filtered = Boolean(lifecycle || stage || assigned || search);

    return (
        <div className="space-y-6">
            <PageHeader
                title={crmLabel(meta, "contacts")}
                description={meta?.record_scope === "assigned" ? "Showing the records assigned to you." : "Everyone your business deals with: enquiries and customers."}
                actions={
                    <>
                        <Button variant="outline" onClick={exportCsv}><Download className="mr-1 h-4 w-4" />Export CSV</Button>
                        {canCreate && <Button onClick={() => setCreating(true)}><Plus className="mr-1 h-4 w-4" />Add</Button>}
                    </>
                }
            />
            <Card>
                <CardContent className="space-y-4 pt-6">
                    <div className="grid gap-2 md:grid-cols-[1fr_repeat(4,minmax(0,10rem))]">
                        <div className="relative">
                            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
                            <Input aria-label="Search" className="pl-9" placeholder="Name, phone or email" value={query} onChange={(e) => setQuery(e.target.value)} />
                        </div>
                        <NativeSelect aria-label="Type" value={lifecycle} onChange={(e) => { setLifecycle(e.target.value); setPage(1); }}>
                            <option value="">All types</option>
                            <option value="lead">{crmLabel(meta, "leads")}</option>
                            <option value="customer">{crmLabel(meta, "contacts")}</option>
                            <option value="inactive">Inactive</option>
                        </NativeSelect>
                        <NativeSelect aria-label="Stage" value={stage} onChange={(e) => { setStage(e.target.value); setPage(1); }}>
                            <option value="">Any stage</option>
                            {meta?.stages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                        </NativeSelect>
                        <NativeSelect aria-label="Assigned to" value={assigned} onChange={(e) => { setAssigned(e.target.value); setPage(1); }}>
                            <option value="">Anyone</option>
                            {meta?.members.map((m) => <option key={m.id} value={m.id}>{memberLabel(meta, m.id)}</option>)}
                        </NativeSelect>
                        <NativeSelect aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
                            <option value="-created_at">Newest</option>
                            <option value="created_at">Oldest</option>
                            <option value="-updated_at">Recently changed</option>
                            <option value="name">Name A–Z</option>
                        </NativeSelect>
                    </div>
                    {error ? (
                        <p role="alert" className="text-sm text-destructive">{error}</p>
                    ) : !data ? (
                        <div className="space-y-2" aria-busy>{[0, 1, 2, 3].map((i) => <div key={i} className="h-11 animate-pulse rounded bg-muted" />)}</div>
                    ) : data.items.length === 0 ? (
                        <EmptyState icon={Users} title={filtered ? "No matches" : `No ${crmLabel(meta, "contacts").toLowerCase()} yet`}
                            description={filtered ? "Try fewer filters." : "Add one here, or let your voice agent save callers as enquiries."} />
                    ) : (
                        <div className="overflow-x-auto">
                            <Table>
                                <TableHeader>
                                    <TableRow>
                                        <TableHead>Name</TableHead>
                                        <TableHead>Phone</TableHead>
                                        <TableHead>Type</TableHead>
                                        <TableHead>Stage</TableHead>
                                        <TableHead className="hidden md:table-cell">Assigned</TableHead>
                                        <TableHead className="hidden md:table-cell">Added</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {data.items.map((c) => (
                                        <TableRow key={c.id} className="cursor-pointer hover:bg-muted/50" onClick={() => router.push(`/crm/contacts/${c.id}`)}>
                                            <TableCell className="font-medium">
                                                <Link href={`/crm/contacts/${c.id}`} onClick={(e) => e.stopPropagation()} className="hover:underline">
                                                    {c.name || c.email || "Unnamed"}
                                                </Link>
                                                {c.created_via === "agent" && <span className="ml-2 text-xs text-muted-foreground">by agent</span>}
                                            </TableCell>
                                            <TableCell className="tabular-nums">{c.phone ?? "—"}</TableCell>
                                            <TableCell><StatusChip tone={lifecycleTone(c.lifecycle)}>{c.lifecycle === "lead" ? crmLabel(meta, "lead") : humanize(c.lifecycle)}</StatusChip></TableCell>
                                            <TableCell>{stageName(meta, c.stage_id)}</TableCell>
                                            <TableCell className="hidden md:table-cell">{memberLabel(meta, c.assigned_user_id)}</TableCell>
                                            <TableCell className="hidden md:table-cell">{formatDate(c.created_at, timezone)}</TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                    )}
                    {data && <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}
                </CardContent>
            </Card>
            <ContactFormDialog open={creating} onOpenChange={setCreating}
                defaultLifecycle={can("crm.leads.manage") ? "lead" : "customer"}
                onCreated={(c) => router.push(`/crm/contacts/${c.id}`)} />
        </div>
    );
}

export default function ContactsPage() {
    return (
        <Suspense>
            <ContactsList />
        </Suspense>
    );
}
