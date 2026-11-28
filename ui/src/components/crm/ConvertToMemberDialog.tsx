"use client";

import { useState } from "react";
import { toast } from "sonner";

import { convertLeadToMemberApiV1CrmGymMembersContactIdConvertPost, listPlansApiV1CrmGymPlansGet } from "@/client/sdk.gen";
import type { PlanOut } from "@/client/types.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { detailFromError } from "@/lib/apiError";
import { useCrmMeta } from "@/lib/crm";

/** Turns an existing lead into a member by starting their first membership. The same contact is kept, with its
 *  history. No payment is recorded here: the membership starts unpaid until a payment is added. */
export function ConvertToMemberDialog({ contactId, open, onOpenChange, onDone }: { contactId: number; open: boolean; onOpenChange: (open: boolean) => void; onDone: () => void }) {
    const { meta } = useCrmMeta();
    const { data: plans } = useLoad<PlanOut[]>(async () => (await listPlansApiV1CrmGymPlansGet()).data ?? [], []);
    const [planId, setPlanId] = useState("");
    const [startsOn, setStartsOn] = useState("");
    const [trainerId, setTrainerId] = useState("");
    const [saving, setSaving] = useState(false);
    const [problem, setProblem] = useState<string | null>(null);

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        setProblem(null);
        const res = await convertLeadToMemberApiV1CrmGymMembersContactIdConvertPost({
            path: { contact_id: contactId },
            body: { plan_id: Number(planId), starts_on: startsOn || null, assigned_trainer_id: trainerId ? Number(trainerId) : null },
        });
        setSaving(false);
        if (res.error || !res.data) return setProblem(detailFromError(res.error, "Couldn't register the membership"));
        toast.success((res.data as { already_member?: boolean }).already_member ? "Already a member" : "Registered as a member");
        onOpenChange(false);
        onDone();
    };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent>
                <DialogHeader>
                    <DialogTitle>Register as a member</DialogTitle>
                    <DialogDescription>Starts the first membership on this same contact. Notes and call history stay. Add the payment afterwards from the member page.</DialogDescription>
                </DialogHeader>
                <form onSubmit={submit} className="grid gap-4">
                    <Field label="Membership plan" htmlFor="c-plan">
                        <NativeSelect id="c-plan" value={planId} onChange={(e) => setPlanId(e.target.value)} required>
                            <option value="">Choose a plan</option>
                            {(plans ?? []).filter((p) => p.active).map((p) => <option key={p.id} value={p.id}>{p.name} · {p.duration_days} days</option>)}
                        </NativeSelect>
                    </Field>
                    <Field label="Starts on (optional)" htmlFor="c-start" hint="Today if left empty"><Input id="c-start" type="date" value={startsOn} onChange={(e) => setStartsOn(e.target.value)} /></Field>
                    <Field label="Trainer (optional)" htmlFor="c-trainer">
                        <NativeSelect id="c-trainer" value={trainerId} onChange={(e) => setTrainerId(e.target.value)}>
                            <option value="">No trainer</option>
                            {meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                        </NativeSelect>
                    </Field>
                    {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>Cancel</Button>
                        <Button type="submit" disabled={saving || !planId}>{saving ? "Saving..." : "Register member"}</Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}
