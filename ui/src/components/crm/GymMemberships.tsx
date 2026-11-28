"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
    createMembershipApiV1CrmGymMembershipsPost,
    listMembershipsApiV1CrmGymMembershipsGet,
    listPlansApiV1CrmGymPlansGet,
    updateMembershipApiV1CrmGymMembershipsMembershipIdPatch,
} from "@/client/sdk.gen";
import type { ContactOut, MembershipOut, MembershipPage, PlanOut } from "@/client/types.gen";
import { Field, NativeSelect, Pager } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { StatusChip, type StatusTone } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, humanize, useCrmMeta } from "@/lib/crm";
import { formatCalendarDate } from "@/lib/dateTime";

export function membershipTone(m: MembershipOut): StatusTone {
    if (m.status === "cancelled") return "neutral";
    if (m.expired) return "danger";
    if (m.status === "frozen") return "warning";
    return (m.days_left ?? 0) <= 14 ? "warning" : "success";
}

export function membershipLabel(m: MembershipOut): string {
    if (m.status !== "active") return humanize(m.status);
    if (m.expired) return "Expired";
    return (m.days_left ?? 0) <= 14 ? `Ends in ${m.days_left} days` : "Active";
}

export function MembershipsTable({
    query,
    showContact = true,
    refreshKey = 0,
}: {
    query: { status?: "active" | "frozen" | "cancelled"; expiring_within_days?: number; expired?: boolean; contact_id?: number };
    showContact?: boolean;
    refreshKey?: number;
}) {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const [page, setPage] = useState(1);
    const [data, setData] = useState<MembershipPage | null>(null);
    const key = JSON.stringify(query);

    const load = useCallback(async () => {
        const response = await listMembershipsApiV1CrmGymMembershipsGet({ query: { ...JSON.parse(key), page, page_size: 25 } });
        setData(response.data ?? null);
    }, [key, page]);

    useEffect(() => {
        void load();
    }, [load, refreshKey]);

    const update = async (m: MembershipOut, body: Record<string, unknown>) => {
        const response = await updateMembershipApiV1CrmGymMembershipsMembershipIdPatch({ path: { membership_id: m.id }, body });
        if (response.error) toast.error(detailFromError(response.error, "Could not update"));
        await load();
    };

    if (!data) return <div className="h-24 animate-pulse rounded bg-muted" aria-busy />;
    if (data.items.length === 0) return <p className="text-sm text-muted-foreground">No memberships here.</p>;
    return (
        <div className="overflow-x-auto">
            <Table>
                <TableHeader>
                    <TableRow>
                        {showContact && <TableHead>Member</TableHead>}
                        <TableHead>From</TableHead>
                        <TableHead>Until</TableHead>
                        <TableHead>Status</TableHead>
                        {meta?.can_view_payments && <TableHead>Price</TableHead>}
                        {meta?.can_view_payments && <TableHead>Payment</TableHead>}
                        {can("crm.contacts.manage") && <TableHead className="text-right">Change</TableHead>}
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {data.items.map((m) => (
                        <TableRow key={m.id}>
                            {showContact && (
                                <TableCell className="font-medium">
                                    <Link className="hover:underline" href={`/crm/contacts/${m.contact_id}`}>{data.contact_names?.[m.contact_id] ?? `#${m.contact_id}`}</Link>
                                </TableCell>
                            )}
                            <TableCell>{formatCalendarDate(m.starts_on)}</TableCell>
                            <TableCell>{formatCalendarDate(m.ends_on)}</TableCell>
                            <TableCell><StatusChip tone={membershipTone(m)}>{membershipLabel(m)}</StatusChip></TableCell>
                            {meta?.can_view_payments && <TableCell className="tabular-nums">{formatMoney(m.price)}</TableCell>}
                            {meta?.can_view_payments && (
                                <TableCell>
                                    <NativeSelect aria-label="Payment" className="h-8 w-28" value={m.payment_status ?? "unpaid"}
                                        onChange={(e) => update(m, { payment_status: e.target.value })}>
                                        {["unpaid", "partial", "paid", "waived"].map((p) => <option key={p} value={p}>{humanize(p)}</option>)}
                                    </NativeSelect>
                                </TableCell>
                            )}
                            {can("crm.contacts.manage") && (
                                <TableCell className="text-right">
                                    <NativeSelect aria-label="Status" className="ml-auto h-8 w-32" value={m.status} onChange={(e) => update(m, { status: e.target.value })}>
                                        <option value="active">Active</option>
                                        <option value="frozen">Frozen</option>
                                        <option value="cancelled">Cancelled</option>
                                    </NativeSelect>
                                </TableCell>
                            )}
                        </TableRow>
                    ))}
                </TableBody>
            </Table>
            <Pager page={page} pageSize={25} total={data.total} onPage={setPage} />
        </div>
    );
}

export function NewMembershipForm({ contact, onCreated }: { contact: ContactOut; onCreated: () => void }) {
    const { meta } = useCrmMeta();
    const [plans, setPlans] = useState<PlanOut[]>([]);
    const [planId, setPlanId] = useState("");
    const [starts, setStarts] = useState(new Date().toISOString().slice(0, 10));
    const [paid, setPaid] = useState("unpaid");
    const [saving, setSaving] = useState(false);

    useEffect(() => {
        void listPlansApiV1CrmGymPlansGet().then((r) => setPlans((r.data ?? []).filter((p) => p.active)));
    }, []);

    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        const response = await createMembershipApiV1CrmGymMembershipsPost({
            body: {
                contact_id: contact.id, plan_id: Number(planId), starts_on: starts,
                payment_status: meta?.can_view_payments ? (paid as "unpaid" | "partial" | "paid" | "waived") : "unpaid",
            },
        });
        setSaving(false);
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not add the membership"));
            return;
        }
        toast.success("Membership added");
        onCreated();
    };

    if (plans.length === 0) {
        return <p className="text-sm text-muted-foreground">Add a plan first in <Link className="underline" href="/crm/gym?tab=plans">Gym → Plans</Link>.</p>;
    }
    return (
        <form onSubmit={save} className="grid gap-3 rounded-lg border p-3 sm:grid-cols-4 sm:items-end">
            <Field label="Plan" htmlFor="m-plan">
                <NativeSelect id="m-plan" value={planId} onChange={(e) => setPlanId(e.target.value)} required>
                    <option value="">Choose</option>
                    {plans.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.duration_days} days{p.price ? ` · ${formatMoney(p.price, p.currency)}` : ""}</option>)}
                </NativeSelect>
            </Field>
            <Field label="Starts" htmlFor="m-start"><Input id="m-start" type="date" value={starts} onChange={(e) => setStarts(e.target.value)} required /></Field>
            {meta?.can_view_payments && (
                <Field label="Payment" htmlFor="m-paid">
                    <NativeSelect id="m-paid" value={paid} onChange={(e) => setPaid(e.target.value)}>
                        {["unpaid", "partial", "paid", "waived"].map((p) => <option key={p} value={p}>{humanize(p)}</option>)}
                    </NativeSelect>
                </Field>
            )}
            <Button type="submit" disabled={saving || !planId}>{saving ? "Adding…" : "Add membership"}</Button>
        </form>
    );
}

export function MembershipsForContact({ contact, onChanged }: { contact: ContactOut; onChanged: () => void }) {
    const { can } = usePermissions();
    const [refresh, setRefresh] = useState(0);
    return (
        <div className="space-y-4">
            <MembershipsTable query={{ contact_id: contact.id }} showContact={false} refreshKey={refresh} />
            {can("crm.contacts.manage") && (
                <NewMembershipForm contact={contact} onCreated={() => { setRefresh((r) => r + 1); onChanged(); }} />
            )}
        </div>
    );
}
