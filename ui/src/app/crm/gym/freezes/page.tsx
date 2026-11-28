"use client";

import { PauseCircle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { approveFreezeApiV1CrmGymFreezesFreezeIdApprovePost, endFreezeApiV1CrmGymFreezesFreezeIdEndPost, getFreezePolicyApiV1CrmGymFreezePolicyGet, listFreezesApiV1CrmGymFreezesGet, rejectFreezeApiV1CrmGymFreezesFreezeIdRejectPost, setFreezePolicyApiV1CrmGymFreezePolicyPut } from "@/client/sdk.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { DataTable, day, SectionCard, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import type { Freeze, FreezePolicy } from "@/lib/gym";

function Policy() {
    const { can } = usePermissions();
    const { data, reload } = useLoad<FreezePolicy>(async () => unwrap(await getFreezePolicyApiV1CrmGymFreezePolicyGet(), "Could not load the policy") as FreezePolicy, []);
    const [edit, setEdit] = useState<Record<string, string> | null>(null);
    if (!data) return <div className="h-24 animate-pulse rounded-xl bg-muted" />;
    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!edit) return;
        const r = await setFreezePolicyApiV1CrmGymFreezePolicyPut({ body: { allowance_days: Number(edit.allowance), min_days: Number(edit.min), max_days_per_freeze: edit.max ? Number(edit.max) : null, requires_approval: edit.approval === "yes", extend_expiry: edit.extend === "yes" } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not save the policy"));
        toast.success("Policy saved");
        setEdit(null);
        await reload();
    };
    return (
        <SectionCard title="Your freeze policy" description="Applies to every plan that has no freeze allowance of its own." actions={can("crm.settings.manage") && !edit ? <Button size="sm" variant="outline" onClick={() => setEdit({ allowance: String(data.allowance_days), min: String(data.min_days), max: data.max_days_per_freeze ? String(data.max_days_per_freeze) : "", approval: data.requires_approval ? "yes" : "no", extend: data.extend_expiry ? "yes" : "no" })}>Change</Button> : undefined}>
            {edit ? (
                <form onSubmit={save} className="grid gap-3 sm:grid-cols-5 sm:items-end">
                    <Field label="Days allowed" htmlFor="po-a"><Input id="po-a" type="number" min={0} max={365} value={edit.allowance} onChange={(e) => setEdit({ ...edit, allowance: e.target.value })} /></Field>
                    <Field label="Shortest freeze" htmlFor="po-min"><Input id="po-min" type="number" min={1} value={edit.min} onChange={(e) => setEdit({ ...edit, min: e.target.value })} /></Field>
                    <Field label="Longest freeze" htmlFor="po-max"><Input id="po-max" type="number" min={1} value={edit.max} placeholder="No limit" onChange={(e) => setEdit({ ...edit, max: e.target.value })} /></Field>
                    <Field label="Needs approval" htmlFor="po-ap"><NativeSelect id="po-ap" value={edit.approval} onChange={(e) => setEdit({ ...edit, approval: e.target.value })}><option value="yes">Yes</option><option value="no">No, approve automatically</option></NativeSelect></Field>
                    <Field label="Moves the end date" htmlFor="po-ex"><NativeSelect id="po-ex" value={edit.extend} onChange={(e) => setEdit({ ...edit, extend: e.target.value })}><option value="yes">Yes, by the days frozen</option><option value="no">No</option></NativeSelect></Field>
                    <div className="flex gap-2 sm:col-span-5"><Button type="submit">Save policy</Button><Button type="button" variant="outline" onClick={() => setEdit(null)}>Cancel</Button></div>
                </form>
            ) : (
                <dl className="grid grid-cols-2 gap-3 text-sm md:grid-cols-5">
                    <div><dt className="text-muted-foreground">Days allowed</dt><dd className="font-medium">{data.allowance_days}</dd></div>
                    <div><dt className="text-muted-foreground">Shortest freeze</dt><dd className="font-medium">{data.min_days} day(s)</dd></div>
                    <div><dt className="text-muted-foreground">Longest freeze</dt><dd className="font-medium">{data.max_days_per_freeze ?? "No limit"}</dd></div>
                    <div><dt className="text-muted-foreground">Needs approval</dt><dd className="font-medium">{data.requires_approval ? "Yes" : "No"}</dd></div>
                    <div><dt className="text-muted-foreground">Moves the end date</dt><dd className="font-medium">{data.extend_expiry ? "Yes" : "No"}</dd></div>
                </dl>
            )}
        </SectionCard>
    );
}

export default function FreezesPage() {
    const { can } = usePermissions();
    const [status, setStatus] = useState("");
    const { data, error, loading, reload } = useLoad<Freeze[]>(async () => unwrap(await listFreezesApiV1CrmGymFreezesGet({ query: { status: (status || undefined) as never } }), "Could not load freezes") as Freeze[], [status]);
    const act = async (call: () => Promise<{ error?: unknown }>, done: string) => {
        const r = await call();
        if (r.error) return toast.error(detailFromError(r.error, "That did not work"));
        toast.success(done);
        await reload();
    };
    return (
        <div className="space-y-4">
            <PageHeader title="Freeze and hold" description="A freeze pauses a membership. It is different from missing a session, which never changes the end date." />
            <Policy />
            <SectionCard title="Requests and freezes" actions={<NativeSelect aria-label="Filter by status" className="w-48" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option><option value="requested">Waiting for approval</option><option value="approved">Approved</option><option value="ended">Ended</option><option value="rejected">Rejected</option><option value="cancelled">Cancelled</option></NativeSelect>}>
                <DataTable<Freeze>
                    caption="Freezes"
                    columns={[
                        { key: "m", header: "Member", cell: (f) => <Link className="font-medium hover:underline" href={`/crm/gym/members/${f.contact_id}`}>{f.member_name}</Link> },
                        { key: "p", header: "Period", cell: (f) => `${day(f.starts_on)} to ${day(f.ends_on)}` },
                        { key: "d", header: "Days", cell: (f) => f.days },
                        { key: "r", header: "Reason", cell: (f) => f.reason ?? "—", hideBelow: "md" },
                        { key: "s", header: "Status", cell: (f) => <State value={f.status} /> },
                        ...(can("crm.settings.manage") ? [{ key: "a", header: <span className="sr-only">Actions</span>, cell: (f: Freeze) => <div className="flex justify-end gap-1">
                            {f.status === "requested" && <><Button size="sm" onClick={() => void act(() => approveFreezeApiV1CrmGymFreezesFreezeIdApprovePost({ path: { freeze_id: f.id } }), "Freeze approved")}>Approve</Button><Button size="sm" variant="outline" onClick={() => void act(() => rejectFreezeApiV1CrmGymFreezesFreezeIdRejectPost({ path: { freeze_id: f.id } }), "Freeze rejected")}>Reject</Button></>}
                            {f.status === "approved" && <Button size="sm" variant="outline" onClick={() => void act(() => endFreezeApiV1CrmGymFreezesFreezeIdEndPost({ path: { freeze_id: f.id } }), "Freeze ended")}>Member is back</Button>}
                        </div> }] : []),
                    ]}
                    rows={data}
                    loading={loading}
                    error={error}
                    onRetry={reload}
                    rowKey={(f) => f.id}
                    empty={{ icon: PauseCircle, title: "No freezes", description: "Freeze requests from the front desk appear here for approval." }}
                />
            </SectionCard>
        </div>
    );
}
