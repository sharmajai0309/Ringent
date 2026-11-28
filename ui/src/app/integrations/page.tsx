"use client";

import { Plug, RefreshCw } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
    authorizeZohoApiV1CrmConnectionsZohoAuthorizePost,
    disconnectApiV1CrmConnectionsConnectionIdDelete,
    getMappingsApiV1CrmConnectionsConnectionIdMappingsGet,
    listConnectionsApiV1CrmConnectionsGet,
    listSyncJobsApiV1CrmSyncJobsGet,
    queueAllContactsApiV1CrmConnectionsConnectionIdSyncContactsPost,
    retrySyncJobApiV1CrmSyncJobsJobIdRetryPost,
    setMappingsApiV1CrmConnectionsConnectionIdMappingsPut,
    testConnectionApiV1CrmConnectionsConnectionIdTestPost,
    updateConnectionApiV1CrmConnectionsConnectionIdPatch,
} from "@/client/sdk.gen";
import type { ConnectionOut, ConnectionsOut, MappingIn, MappingOut, SyncJobOut, SyncJobPage } from "@/client/types.gen";
import { Field, NativeSelect, Pager } from "@/components/crm/fields";
import {
    AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
    AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { humanize, syncTone } from "@/lib/crm";
import { formatDateTime } from "@/lib/dateTime";

const MODES = {
    hybrid: "Both: Ringent keeps records and sends them to Zoho",
    external_only: "Zoho is the main CRM; Ringent sends what calls collect",
} as const;
type Mode = keyof typeof MODES;

function Mapping({ connection, canManage }: { connection: ConnectionOut; canManage: boolean }) {
    const [data, setData] = useState<MappingOut | null>(null);
    const [rows, setRows] = useState<MappingIn[]>([]);
    const load = useCallback(async () => {
        const r = await getMappingsApiV1CrmConnectionsConnectionIdMappingsGet({ path: { connection_id: connection.id } });
        setData(r.data ?? null);
        setRows(r.data?.mappings ?? []);
    }, [connection.id]);
    useEffect(() => {
        void load();
    }, [load]);
    const save = async () => {
        const r = await setMappingsApiV1CrmConnectionsConnectionIdMappingsPut({ path: { connection_id: connection.id }, body: rows.filter((m) => m.external_field) });
        if (r.error) {
            toast.error(detailFromError(r.error, "Could not save the mapping"));
            return;
        }
        toast.success("Mapping saved");
        await load();
    };
    if (!data) return null;
    return (
        <div className="space-y-3">
            <p className="text-sm text-muted-foreground">
                {data.is_default ? "Using the default mapping. " : ""}Ringent field on the left, Zoho field API name on the right.
            </p>
            <div className="space-y-2">
                {rows.map((m, i) => (
                    <div key={i} className="flex flex-wrap items-center gap-2">
                        <NativeSelect aria-label="Ringent field" className="w-48" value={m.local_field} disabled={!canManage}
                            onChange={(e) => setRows((r) => r.map((x, j) => (j === i ? { ...x, local_field: e.target.value } : x)))}>
                            {data.local_fields.map((f) => <option key={f} value={f}>{f.replace("custom:", "Custom: ")}</option>)}
                        </NativeSelect>
                        <span aria-hidden>→</span>
                        <Input aria-label="Zoho field" className="w-48" value={m.external_field} disabled={!canManage}
                            onChange={(e) => setRows((r) => r.map((x, j) => (j === i ? { ...x, external_field: e.target.value } : x)))} />
                        {canManage && <Button size="sm" variant="ghost" onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>Remove</Button>}
                    </div>
                ))}
            </div>
            {canManage && (
                <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => setRows((r) => [...r, { local_field: data.local_fields[0], external_field: "" }])}>Add field</Button>
                    <Button size="sm" onClick={save}>Save mapping</Button>
                </div>
            )}
        </div>
    );
}

function History({ refreshKey, canManage }: { refreshKey: number; canManage: boolean }) {
    const timezone = useOrganizationTimezone();
    const [status, setStatus] = useState("");
    const [page, setPage] = useState(1);
    const [data, setData] = useState<SyncJobPage | null>(null);
    const load = useCallback(async () => {
        const r = await listSyncJobsApiV1CrmSyncJobsGet({ query: { status: (status || undefined) as "pending" | "running" | "succeeded" | "failed" | "conflict" | "cancelled" | undefined, page, page_size: 25 } });
        setData(r.data ?? null);
    }, [status, page]);
    useEffect(() => {
        void load();
    }, [load, refreshKey]);
    const retry = async (job: SyncJobOut, resolution: "retry" | "keep_ringent" | "keep_external") => {
        const r = await retrySyncJobApiV1CrmSyncJobsJobIdRetryPost({ path: { job_id: job.id }, body: { resolution } });
        if (r.error) toast.error(detailFromError(r.error, "Could not retry"));
        else toast.success(resolution === "keep_external" ? "Kept Zoho's version" : "Queued again");
        await load();
    };
    return (
        <div className="space-y-3">
            <div className="flex items-center gap-2">
                <label htmlFor="h-status" className="text-sm text-muted-foreground">Show</label>
                <NativeSelect id="h-status" className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
                    <option value="">Everything</option>
                    {["pending", "succeeded", "failed", "conflict", "cancelled"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
                </NativeSelect>
                <Button size="icon" variant="ghost" aria-label="Refresh" onClick={() => load()}><RefreshCw className="h-4 w-4" /></Button>
            </div>
            {!data || data.items.length === 0 ? <p className="text-sm text-muted-foreground">Nothing sent yet.</p> : (
                <div className="overflow-x-auto">
                    <Table>
                        <TableHeader><TableRow><TableHead>When</TableHead><TableHead>What</TableHead><TableHead>Status</TableHead><TableHead>Details</TableHead><TableHead /></TableRow></TableHeader>
                        <TableBody>
                            {data.items.map((j) => (
                                <TableRow key={j.id}>
                                    <TableCell className="whitespace-nowrap">{formatDateTime(j.created_at, timezone)}</TableCell>
                                    <TableCell>{j.operation === "upsert_contact" ? `Contact #${j.local_id}` : `Note #${j.local_id}`}</TableCell>
                                    <TableCell><StatusChip tone={syncTone(j.status)}>{humanize(j.status)}</StatusChip>{j.attempts > 1 && <span className="ml-1 text-xs text-muted-foreground">{j.attempts} tries</span>}</TableCell>
                                    <TableCell className="max-w-sm text-sm text-muted-foreground">{j.last_error ?? (j.external_id ? `Zoho id ${j.external_id}` : "")}</TableCell>
                                    <TableCell className="text-right">
                                        {canManage && j.status === "failed" && <Button size="sm" variant="outline" onClick={() => retry(j, "retry")}>Retry</Button>}
                                        {canManage && j.status === "conflict" && (
                                            <div className="flex justify-end gap-1">
                                                <Button size="sm" variant="outline" onClick={() => retry(j, "keep_ringent")}>Send Ringent&apos;s</Button>
                                                <Button size="sm" variant="ghost" onClick={() => retry(j, "keep_external")}>Keep Zoho&apos;s</Button>
                                            </div>
                                        )}
                                    </TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            )}
            {data && <Pager page={page} pageSize={25} total={data.total} onPage={setPage} />}
        </div>
    );
}

function Integrations() {
    const { can } = usePermissions();
    const canManage = can("integrations.manage");
    const timezone = useOrganizationTimezone();
    const params = useSearchParams();
    const router = useRouter();
    const [data, setData] = useState<ConnectionsOut | null>(null);
    const [mode, setMode] = useState<Mode>("hybrid");
    const [confirm, setConfirm] = useState<ConnectionOut | null>(null);
    const [refresh, setRefresh] = useState(0);

    const load = useCallback(async () => {
        const r = await listConnectionsApiV1CrmConnectionsGet();
        if (r.error) toast.error(detailFromError(r.error, "Could not load connections"));
        setData(r.data ?? null);
    }, []);
    useEffect(() => {
        void load();
    }, [load]);
    useEffect(() => {
        const error = params.get("crm_error");
        if (params.get("crm_connected")) toast.success("Zoho connected");
        if (error) toast.error(error);
        if (error || params.get("crm_connected")) router.replace("/integrations");
    }, [params, router]);

    const live = data?.connections.find((c) => !c.disconnected_at) ?? null;
    const past = data?.connections.filter((c) => c.disconnected_at) ?? [];

    const connect = async () => {
        const r = await authorizeZohoApiV1CrmConnectionsZohoAuthorizePost({ body: { mode } });
        if (r.error || !r.data) {
            toast.error(detailFromError(r.error, "Could not start the connection"));
            return;
        }
        window.location.href = r.data.url;
    };
    const test = async (c: ConnectionOut) => {
        const r = await testConnectionApiV1CrmConnectionsConnectionIdTestPost({ path: { connection_id: c.id } });
        if (r.data?.ok) toast.success(r.data.message);
        else toast.error(r.data?.message ?? detailFromError(r.error, "Test failed"));
        await load();
    };
    const change = async (c: ConnectionOut, body: { mode?: Mode; contact_authority?: "ringent" | "zoho" }) => {
        const r = await updateConnectionApiV1CrmConnectionsConnectionIdPatch({ path: { connection_id: c.id }, body });
        if (r.error) toast.error(detailFromError(r.error, "Could not save"));
        await load();
    };
    const syncAll = async (c: ConnectionOut) => {
        const r = await queueAllContactsApiV1CrmConnectionsConnectionIdSyncContactsPost({ path: { connection_id: c.id } });
        if (r.error) toast.error(detailFromError(r.error, "Could not queue"));
        else toast.success(`${(r.data as { queued?: number })?.queued ?? 0} contacts queued`);
        setRefresh((x) => x + 1);
    };
    const disconnect = async () => {
        if (!confirm) return;
        const r = await disconnectApiV1CrmConnectionsConnectionIdDelete({ path: { connection_id: confirm.id } });
        setConfirm(null);
        if (r.error) toast.error(detailFromError(r.error, "Could not disconnect"));
        else toast.success("Disconnected. Your Ringent records are untouched.");
        await load();
    };

    return (
        <div className="container mx-auto space-y-6 p-4 md:p-6">
            <PageHeader title="Integrations" description="Connect the CRM you already use. Ringent keeps working if it is down; changes wait and retry." />
            <Card>
                <CardHeader>
                    <CardTitle>Zoho CRM</CardTitle>
                    <CardDescription>Contacts and notes go from Ringent to Zoho in the background, never during a call.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-6">
                    {!data ? <div className="h-20 animate-pulse rounded bg-muted" /> : !live ? (
                        <div className="space-y-4">
                            <EmptyState icon={Plug} title="Not connected" className="py-6"
                                description={data.zoho_configured ? "Sign in to Zoho and approve access. Your login stays with Zoho." : "Zoho isn't set up on this Ringent server yet. The server admin must add the Zoho app credentials."} />
                            {canManage && data.zoho_configured && (
                                <div className="mx-auto flex max-w-xl flex-col gap-3 sm:flex-row sm:items-end">
                                    <Field label="How Ringent and Zoho work together" htmlFor="z-mode" className="flex-1">
                                        <NativeSelect id="z-mode" value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
                                            {Object.entries(MODES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                                        </NativeSelect>
                                    </Field>
                                    <Button onClick={connect}>Connect Zoho</Button>
                                </div>
                            )}
                        </div>
                    ) : (
                        <>
                            <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                                <div className="space-y-1 text-sm">
                                    <p className="flex items-center gap-2 font-medium">
                                        <StatusChip tone={live.status === "connected" ? "success" : "danger"}>{humanize(live.status)}</StatusChip>
                                        {live.api_domain}
                                    </p>
                                    <p className="text-muted-foreground">Connected {formatDateTime(live.created_at, timezone)}{live.last_synced_at && ` · last sync ${formatDateTime(live.last_synced_at, timezone)}`}</p>
                                    {live.last_error && <p role="alert" className="text-red-700 dark:text-red-400">{live.last_error}</p>}
                                    <p className="text-muted-foreground">
                                        Queue: {Object.entries(data.counts).map(([k, v]) => `${v} ${k}`).join(", ") || "empty"}
                                    </p>
                                </div>
                                {canManage && (
                                    <div className="flex flex-wrap gap-2">
                                        <Button variant="outline" onClick={() => test(live)}>Test</Button>
                                        <Button variant="outline" onClick={() => syncAll(live)}>Send all contacts</Button>
                                        <Button variant="ghost" onClick={() => setConfirm(live)}>Disconnect</Button>
                                    </div>
                                )}
                            </div>
                            <div className="grid gap-4 md:grid-cols-2">
                                <Field label="Mode" htmlFor="z-live-mode">
                                    <NativeSelect id="z-live-mode" value={live.mode} disabled={!canManage} onChange={(e) => change(live, { mode: e.target.value as Mode })}>
                                        {Object.entries(MODES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                                    </NativeSelect>
                                </Field>
                                <Field label="When both changed a contact" htmlFor="z-auth" hint="The other side's change is never overwritten silently: it shows as a conflict below.">
                                    <NativeSelect id="z-auth" value={live.authority.contact ?? "ringent"} disabled={!canManage}
                                        onChange={(e) => change(live, { contact_authority: e.target.value as "ringent" | "zoho" })}>
                                        <option value="ringent">Ringent&apos;s version wins</option>
                                        <option value="zoho">Zoho&apos;s version wins</option>
                                    </NativeSelect>
                                </Field>
                            </div>
                            <div>
                                <h3 className="mb-2 text-sm font-semibold">Field mapping</h3>
                                <Mapping connection={live} canManage={canManage} />
                            </div>
                        </>
                    )}
                </CardContent>
            </Card>
            <Card>
                <CardHeader><CardTitle>Sync history</CardTitle><CardDescription>What was sent, what failed and why. Rate limits retry by themselves.</CardDescription></CardHeader>
                <CardContent><History refreshKey={refresh} canManage={canManage} /></CardContent>
            </Card>
            {past.length > 0 && (
                <p className="text-xs text-muted-foreground">{past.length} earlier connection{past.length === 1 ? "" : "s"} closed; their history stays above.</p>
            )}
            <AlertDialog open={confirm !== null} onOpenChange={(o) => !o && setConfirm(null)}>
                <AlertDialogContent>
                    <AlertDialogHeader>
                        <AlertDialogTitle>Disconnect Zoho?</AlertDialogTitle>
                        <AlertDialogDescription>Ringent deletes its Zoho access and stops sending. Nothing is deleted in Zoho or in Ringent; queued changes are cancelled.</AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                        <AlertDialogCancel>Keep connected</AlertDialogCancel>
                        <AlertDialogAction onClick={disconnect}>Disconnect</AlertDialogAction>
                    </AlertDialogFooter>
                </AlertDialogContent>
            </AlertDialog>
        </div>
    );
}

export default function IntegrationsPage() {
    return (
        <Suspense>
            <Integrations />
        </Suspense>
    );
}
