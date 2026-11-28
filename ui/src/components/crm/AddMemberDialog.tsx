"use client";

import { useState } from "react";
import { toast } from "sonner";

import { createMemberApiV1CrmGymMembersPost, listPlansApiV1CrmGymPlansGet } from "@/client/sdk.gen";
import type { PlanOut } from "@/client/types.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { detailFromError } from "@/lib/apiError";
import { useCrmMeta } from "@/lib/crm";

const EMPTY = { name: "", phone: "", email: "", address: "", emergency_contact_name: "", emergency_contact_phone: "", assigned_trainer_id: "", plan_id: "", starts_on: "" };

/** The front-desk form for a new member: a name and a phone number are enough; the rest is optional. */
export function AddMemberDialog({ open, onOpenChange, onAdded }: { open: boolean; onOpenChange: (open: boolean) => void; onAdded: (contactId: number) => void }) {
    const { meta } = useCrmMeta();
    const [form, setForm] = useState(EMPTY);
    const [saving, setSaving] = useState(false);
    const [problem, setProblem] = useState<string | null>(null);
    const { data: plans } = useLoad<PlanOut[]>(async () => (await listPlansApiV1CrmGymPlansGet()).data ?? [], []);
    const set = (key: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        setProblem(null);
        const body: Record<string, unknown> = { name: form.name.trim(), phone: form.phone.trim() };
        for (const key of ["email", "address", "emergency_contact_name", "emergency_contact_phone"] as const) if (form[key].trim()) body[key] = form[key].trim();
        if (form.assigned_trainer_id) body.assigned_trainer_id = Number(form.assigned_trainer_id);
        if (form.plan_id) {
            body.plan_id = Number(form.plan_id);
            if (form.starts_on) body.starts_on = form.starts_on;
        }
        const response = await createMemberApiV1CrmGymMembersPost({ body: body as never });
        setSaving(false);
        if (response.error) {
            setProblem(detailFromError(response.error, "Could not add the member"));
            return;
        }
        const made = unwrap(response, "") as { contact_id: number; member_code: string };
        toast.success(`Member ${made.member_code} added`);
        setForm(EMPTY);
        onOpenChange(false);
        onAdded(made.contact_id);
    };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-w-xl">
                <DialogHeader>
                    <DialogTitle>Add a member</DialogTitle>
                    <DialogDescription>Name and phone number are required. Pick a plan to start their first membership now.</DialogDescription>
                </DialogHeader>
                <form onSubmit={submit} className="grid gap-4">
                    <div className="grid gap-3 sm:grid-cols-2">
                        <Field label="Name" htmlFor="m-name"><Input id="m-name" value={form.name} onChange={set("name")} required maxLength={200} autoFocus /></Field>
                        <Field label="Phone" htmlFor="m-phone" hint="10-digit Indian mobile; +91 is added for you"><Input id="m-phone" value={form.phone} onChange={set("phone")} required inputMode="tel" maxLength={40} /></Field>
                        <Field label="Email (optional)" htmlFor="m-email"><Input id="m-email" type="email" value={form.email} onChange={set("email")} /></Field>
                        <Field label="Trainer (optional)" htmlFor="m-trainer">
                            <NativeSelect id="m-trainer" value={form.assigned_trainer_id} onChange={set("assigned_trainer_id")}>
                                <option value="">No trainer</option>
                                {meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                            </NativeSelect>
                        </Field>
                        <Field label="Address (optional)" htmlFor="m-address" className="sm:col-span-2"><Input id="m-address" value={form.address} onChange={set("address")} maxLength={400} /></Field>
                        <Field label="Emergency contact (optional)" htmlFor="m-ename"><Input id="m-ename" value={form.emergency_contact_name} onChange={set("emergency_contact_name")} maxLength={120} /></Field>
                        <Field label="Emergency phone" htmlFor="m-ephone"><Input id="m-ephone" value={form.emergency_contact_phone} onChange={set("emergency_contact_phone")} inputMode="tel" /></Field>
                        <Field label="Membership plan (optional)" htmlFor="m-plan">
                            <NativeSelect id="m-plan" value={form.plan_id} onChange={set("plan_id")}>
                                <option value="">No plan yet</option>
                                {(plans ?? []).filter((p) => p.active).map((p) => <option key={p.id} value={p.id}>{p.name} · {p.duration_days} days</option>)}
                            </NativeSelect>
                        </Field>
                        <Field label="Starts on" htmlFor="m-start" hint="Today if left empty"><Input id="m-start" type="date" value={form.starts_on} onChange={set("starts_on")} disabled={!form.plan_id} /></Field>
                    </div>
                    {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>Cancel</Button>
                        <Button type="submit" disabled={saving || !form.name.trim() || !form.phone.trim()}>{saving ? "Saving..." : "Add member"}</Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}
