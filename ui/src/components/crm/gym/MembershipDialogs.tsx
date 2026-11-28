"use client";

import { useState } from "react";
import { toast } from "sonner";

import {
    addPaymentApiV1CrmGymPaymentsPost,
    cancelMembershipApiV1CrmGymMembershipsMembershipIdCancelPost,
    extendMembershipApiV1CrmGymMembershipsMembershipIdExtendPost,
    listPlansApiV1CrmGymPlansGet,
    renewMembershipApiV1CrmGymMembershipsMembershipIdRenewPost,
    requestFreezeApiV1CrmGymMembershipsMembershipIdFreezesPost,
} from "@/client/sdk.gen";
import type { PlanOut } from "@/client/types.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { detailFromError } from "@/lib/apiError";

export type DialogKind = "renew" | "extend" | "cancel" | "freeze" | "payment" | null;

type Props = { kind: DialogKind; membershipId: number; contactId: number; allowance?: { remaining_days: number } | null; canApproveNow: boolean; onClose: () => void; onDone: () => void };

/** One dialog for each thing a front desk does to a membership. Each calls the real endpoint and
 * shows the server's refusal (overlap, no days left, too much refunded) right in the form. */
export function MembershipDialogs({ kind, membershipId, contactId, allowance, canApproveNow, onClose, onDone }: Props) {
    const [busy, setBusy] = useState(false);
    const [problem, setProblem] = useState<string | null>(null);
    const [f, setF] = useState<Record<string, string>>({});
    const set = (k: string) => (e: { target: { value: string } }) => setF((s) => ({ ...s, [k]: e.target.value }));
    const { data: plans } = useLoad<PlanOut[]>(async () => (kind === "renew" ? ((await listPlansApiV1CrmGymPlansGet()).data ?? []) : []), [kind]);

    const run = async (call: () => Promise<{ error?: unknown }>, done: string) => {
        setBusy(true);
        setProblem(null);
        const response = await call();
        setBusy(false);
        if (response.error) return setProblem(detailFromError(response.error, "That did not work"));
        toast.success(done);
        setF({});
        onDone();
        onClose();
    };
    const submit = (e: React.FormEvent) => {
        e.preventDefault();
        if (kind === "renew") {
            return run(() => renewMembershipApiV1CrmGymMembershipsMembershipIdRenewPost({ path: { membership_id: membershipId }, body: { plan_id: f.plan_id ? Number(f.plan_id) : null, starts_on: f.starts_on || null, discount: f.discount || "0" } as never }), "Membership renewed");
        }
        if (kind === "extend") {
            return run(() => extendMembershipApiV1CrmGymMembershipsMembershipIdExtendPost({ path: { membership_id: membershipId }, body: { days: Number(f.days), reason: f.reason || null } }), "Membership extended");
        }
        if (kind === "cancel") {
            return run(() => cancelMembershipApiV1CrmGymMembershipsMembershipIdCancelPost({ path: { membership_id: membershipId }, body: { reason: f.reason || null } }), "Membership cancelled");
        }
        if (kind === "freeze") {
            return run(() => requestFreezeApiV1CrmGymMembershipsMembershipIdFreezesPost({ path: { membership_id: membershipId }, body: { starts_on: f.starts_on, ends_on: f.ends_on, reason: f.reason || null, approve_now: f.approve === "yes" } }), "Freeze saved");
        }
        return run(() => addPaymentApiV1CrmGymPaymentsPost({ body: { contact_id: contactId, membership_id: membershipId, kind: (f.kind || "payment") as never, amount: f.amount, method: (f.method || "cash") as never, reference: f.reference || null, notes: null } }), "Recorded");
    };

    const titles: Record<string, [string, string]> = {
        renew: ["Renew membership", "The new term starts the day after this one ends (or today if it already ended)."],
        extend: ["Extend membership", "Adds days to the end date and keeps a record of why."],
        cancel: ["Cancel membership", "This cannot be undone. Any pending freeze is cancelled too."],
        freeze: ["Freeze or hold", allowance ? `${allowance.remaining_days} freeze day(s) are left on this membership.` : "Pause the membership for a period."],
        payment: ["Record a payment", "What the member paid the gym. This is separate from your Ringent bill."],
    };
    const [title, text] = kind ? titles[kind] : ["", ""];

    return (
        <Dialog open={kind !== null} onOpenChange={(v) => !v && onClose()}>
            <DialogContent>
                <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{text}</DialogDescription></DialogHeader>
                <form onSubmit={submit} className="grid gap-3">
                    {kind === "renew" && (<>
                        <Field label="Plan" htmlFor="r-plan"><NativeSelect id="r-plan" value={f.plan_id ?? ""} onChange={set("plan_id")}><option value="">Same plan as before</option>{(plans ?? []).filter((p) => p.active).map((p) => <option key={p.id} value={p.id}>{p.name} · {p.duration_days} days</option>)}</NativeSelect></Field>
                        <Field label="Starts on (optional)" htmlFor="r-start"><Input id="r-start" type="date" value={f.starts_on ?? ""} onChange={set("starts_on")} /></Field>
                        <Field label="Discount (₹)" htmlFor="r-disc"><Input id="r-disc" type="number" min={0} step="0.01" value={f.discount ?? ""} onChange={set("discount")} /></Field>
                    </>)}
                    {kind === "extend" && (<>
                        <Field label="Days to add" htmlFor="e-days"><Input id="e-days" type="number" min={1} max={366} required value={f.days ?? ""} onChange={set("days")} /></Field>
                        <Field label="Reason" htmlFor="e-reason"><Input id="e-reason" value={f.reason ?? ""} onChange={set("reason")} maxLength={300} /></Field>
                    </>)}
                    {kind === "cancel" && <Field label="Reason (optional)" htmlFor="c-reason"><Input id="c-reason" value={f.reason ?? ""} onChange={set("reason")} maxLength={300} /></Field>}
                    {kind === "freeze" && (<>
                        <div className="grid grid-cols-2 gap-3">
                            <Field label="From" htmlFor="z-from"><Input id="z-from" type="date" required value={f.starts_on ?? ""} onChange={set("starts_on")} /></Field>
                            <Field label="To (last day)" htmlFor="z-to"><Input id="z-to" type="date" required value={f.ends_on ?? ""} onChange={set("ends_on")} /></Field>
                        </div>
                        <Field label="Reason" htmlFor="z-reason"><Input id="z-reason" value={f.reason ?? ""} onChange={set("reason")} maxLength={300} /></Field>
                        {canApproveNow && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.approve === "yes"} onChange={(e) => setF((s) => ({ ...s, approve: e.target.checked ? "yes" : "no" }))} /> Approve now</label>}
                    </>)}
                    {kind === "payment" && (<>
                        <div className="grid grid-cols-2 gap-3">
                            <Field label="Type" htmlFor="p-kind"><NativeSelect id="p-kind" value={f.kind ?? "payment"} onChange={set("kind")}><option value="payment">Payment received</option><option value="refund">Refund given</option></NativeSelect></Field>
                            <Field label="Amount (₹)" htmlFor="p-amt"><Input id="p-amt" type="number" min={0.01} step="0.01" required value={f.amount ?? ""} onChange={set("amount")} /></Field>
                            <Field label="Method" htmlFor="p-method"><NativeSelect id="p-method" value={f.method ?? "cash"} onChange={set("method")}><option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option><option value="bank">Bank transfer</option><option value="other">Other</option></NativeSelect></Field>
                            <Field label="Reference" htmlFor="p-ref"><Input id="p-ref" value={f.reference ?? ""} onChange={set("reference")} maxLength={80} /></Field>
                        </div>
                    </>)}
                    {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={onClose} disabled={busy}>Close</Button>
                        <Button type="submit" variant={kind === "cancel" ? "destructive" : "default"} disabled={busy}>{busy ? "Saving..." : kind === "cancel" ? "Cancel membership" : "Save"}</Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}
