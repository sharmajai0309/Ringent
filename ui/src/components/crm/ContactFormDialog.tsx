"use client";

import { useState } from "react";
import { toast } from "sonner";

import { createContactApiV1CrmContactsPost } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { crmLabel, memberLabel, useCrmMeta } from "@/lib/crm";

type Lifecycle = "lead" | "customer" | "inactive";

export function ContactFormDialog({
    open,
    onOpenChange,
    defaultLifecycle = "lead",
    onCreated,
}: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    defaultLifecycle?: Lifecycle;
    onCreated: (contact: ContactOut) => void;
}) {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const [form, setForm] = useState({
        name: "", phone: "", email: "", interest: "", lifecycle: defaultLifecycle as Lifecycle,
        stage_id: "", source_id: "", assigned_user_id: "",
    });
    const [custom, setCustom] = useState<Record<string, unknown>>({});
    const [saving, setSaving] = useState(false);
    const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
        setForm((f) => ({ ...f, [key]: e.target.value }));

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        setSaving(true);
        const response = await createContactApiV1CrmContactsPost({
            body: {
                name: form.name || null,
                phone: form.phone || null,
                email: form.email || null,
                interest: form.interest || null,
                lifecycle: form.lifecycle,
                stage_id: form.stage_id ? Number(form.stage_id) : null,
                source_id: form.source_id ? Number(form.source_id) : null,
                assigned_user_id: form.assigned_user_id ? Number(form.assigned_user_id) : null,
                custom_fields: Object.keys(custom).length ? custom : null,
            },
        });
        setSaving(false);
        if (response.error || !response.data) {
            toast.error(detailFromError(response.error, "Could not save"));
            return;
        }
        toast.success(`${crmLabel(meta, form.lifecycle === "lead" ? "lead" : "contact")} saved`);
        onCreated(response.data);
        onOpenChange(false);
        setForm({ name: "", phone: "", email: "", interest: "", lifecycle: defaultLifecycle, stage_id: "", source_id: "", assigned_user_id: "" });
        setCustom({});
    };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
                <form onSubmit={submit} className="space-y-4">
                    <DialogHeader>
                        <DialogTitle>New {crmLabel(meta, form.lifecycle === "lead" ? "lead" : "contact").toLowerCase()}</DialogTitle>
                        <DialogDescription>Phone numbers are checked for duplicates in any format.</DialogDescription>
                    </DialogHeader>
                    <div className="grid gap-3 sm:grid-cols-2">
                        <Field label="Name" htmlFor="c-name"><Input id="c-name" value={form.name} onChange={set("name")} maxLength={200} autoFocus /></Field>
                        <Field label="Phone" htmlFor="c-phone"><Input id="c-phone" type="tel" inputMode="tel" value={form.phone} onChange={set("phone")} maxLength={40} /></Field>
                        <Field label="Email" htmlFor="c-email"><Input id="c-email" type="email" value={form.email} onChange={set("email")} /></Field>
                        <Field label="Type" htmlFor="c-life">
                            <NativeSelect id="c-life" value={form.lifecycle} onChange={set("lifecycle")}>
                                {can("crm.leads.manage") && <option value="lead">{crmLabel(meta, "lead")}</option>}
                                {can("crm.contacts.manage") && <option value="customer">{crmLabel(meta, "contact")}</option>}
                            </NativeSelect>
                        </Field>
                        <Field label="Stage" htmlFor="c-stage">
                            <NativeSelect id="c-stage" value={form.stage_id} onChange={set("stage_id")}>
                                <option value="">No stage</option>
                                {meta?.stages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                            </NativeSelect>
                        </Field>
                        <Field label="Source" htmlFor="c-source">
                            <NativeSelect id="c-source" value={form.source_id} onChange={set("source_id")}>
                                <option value="">Not known</option>
                                {meta?.sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                            </NativeSelect>
                        </Field>
                        <Field label="Interested in" htmlFor="c-int" className="sm:col-span-2"><Input id="c-int" value={form.interest} onChange={set("interest")} maxLength={300} /></Field>
                        {can("crm.assignments.manage") && (
                            <Field label="Assigned to" htmlFor="c-assign" className="sm:col-span-2">
                                <NativeSelect id="c-assign" value={form.assigned_user_id} onChange={set("assigned_user_id")}>
                                    <option value="">Nobody yet</option>
                                    {meta?.members.map((m) => <option key={m.id} value={m.id}>{memberLabel(meta, m.id)}</option>)}
                                </NativeSelect>
                            </Field>
                        )}
                        {meta?.custom_fields.map((f) => (
                            <Field key={f.id} label={`${f.label}${f.required ? " *" : ""}`} htmlFor={`cf-${f.key}`}>
                                {f.field_type === "select" ? (
                                    <NativeSelect id={`cf-${f.key}`} value={String(custom[f.key] ?? "")}
                                        onChange={(e) => setCustom((c) => ({ ...c, [f.key]: e.target.value || undefined }))}>
                                        <option value="">—</option>
                                        {(f.options ?? []).map((o) => <option key={o} value={o}>{o}</option>)}
                                    </NativeSelect>
                                ) : f.field_type === "boolean" ? (
                                    <NativeSelect id={`cf-${f.key}`} value={custom[f.key] === undefined ? "" : String(custom[f.key])}
                                        onChange={(e) => setCustom((c) => ({ ...c, [f.key]: e.target.value === "" ? undefined : e.target.value === "true" }))}>
                                        <option value="">—</option><option value="true">Yes</option><option value="false">No</option>
                                    </NativeSelect>
                                ) : (
                                    <Input id={`cf-${f.key}`} type={f.field_type === "number" ? "number" : f.field_type === "date" ? "date" : "text"}
                                        value={String(custom[f.key] ?? "")}
                                        onChange={(e) => setCustom((c) => ({ ...c, [f.key]: e.target.value || undefined }))} />
                                )}
                            </Field>
                        ))}
                    </div>
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
                        <Button type="submit" disabled={saving || !(form.name || form.phone || form.email)}>{saving ? "Saving…" : "Save"}</Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}
