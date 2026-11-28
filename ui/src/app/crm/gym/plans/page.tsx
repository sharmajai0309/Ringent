"use client";

import { Plus, Tag } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { createPlanApiV1CrmGymPlansPost, listPlansApiV1CrmGymPlansGet, updatePlanApiV1CrmGymPlansPlanIdPatch } from "@/client/sdk.gen";
import type { PlanOut } from "@/client/types.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { DataTable, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, useCrmMeta } from "@/lib/crm";

const TYPES = { monthly: 30, quarterly: 90, half_yearly: 180, annual: 365 } as const;
const LABEL: Record<string, string> = { monthly: "Monthly", quarterly: "Quarterly", half_yearly: "Half-yearly", annual: "Annual", custom: "Custom length" };
const EMPTY = { id: 0, name: "", plan_type: "monthly", duration_days: "30", price: "", description: "", facilities: "", session_allowance: "", freeze_days_allowed: "" };

export default function PlansPage() {
    const { can } = usePermissions();
    const { meta } = useCrmMeta();
    const [form, setForm] = useState<typeof EMPTY | null>(null);
    const [problem, setProblem] = useState<string | null>(null);
    const { data, error, loading, reload } = useLoad<PlanOut[]>(async () => unwrap(await listPlansApiV1CrmGymPlansGet(), "Could not load plans"), []);
    const canEdit = can("crm.settings.manage");
    const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));

    const choose = (type: string) => setForm((f) => (f ? { ...f, plan_type: type, duration_days: type in TYPES ? String(TYPES[type as keyof typeof TYPES]) : f.duration_days } : f));

    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!form) return;
        const body = {
            name: form.name.trim(),
            plan_type: form.plan_type as never,
            duration_days: Number(form.duration_days),
            price: form.price || null,
            description: form.description || null,
            facilities: form.facilities.split(",").map((s) => s.trim()).filter(Boolean),
            session_allowance: form.session_allowance === "" ? null : Number(form.session_allowance),
            freeze_days_allowed: form.freeze_days_allowed === "" ? null : Number(form.freeze_days_allowed),
        };
        const response = form.id
            ? await updatePlanApiV1CrmGymPlansPlanIdPatch({ path: { plan_id: form.id }, body })
            : await createPlanApiV1CrmGymPlansPost({ body });
        if (response.error) return setProblem(detailFromError(response.error, "Could not save the plan"));
        toast.success("Plan saved");
        setForm(null);
        setProblem(null);
        await reload();
    };
    const toggle = async (p: PlanOut) => {
        const r = await updatePlanApiV1CrmGymPlansPlanIdPatch({ path: { plan_id: p.id }, body: { active: !p.active } });
        if (r.error) toast.error(detailFromError(r.error, "Could not update"));
        await reload();
    };
    const edit = (p: PlanOut) => setForm({ id: p.id, name: p.name, plan_type: p.plan_type ?? "custom", duration_days: String(p.duration_days), price: p.price ?? "", description: p.description ?? "", facilities: (p.facilities ?? []).join(", "), session_allowance: p.session_allowance == null ? "" : String(p.session_allowance), freeze_days_allowed: p.freeze_days_allowed == null ? "" : String(p.freeze_days_allowed) });

    return (
        <div className="space-y-4">
            <PageHeader title="Membership plans" description="What you sell. Prices here are what members pay you, not your Ringent bill." actions={canEdit ? <Button size="sm" onClick={() => setForm({ ...EMPTY })}><Plus className="h-4 w-4" /> New plan</Button> : undefined} />
            <DataTable<PlanOut>
                caption="Plans"
                columns={[
                    { key: "n", header: "Plan", cell: (p) => <div><span className="font-medium">{p.name}</span>{p.facilities?.length ? <span className="block text-xs text-muted-foreground">{p.facilities.join(" · ")}</span> : null}</div> },
                    { key: "t", header: "Type", cell: (p) => LABEL[p.plan_type ?? "custom"] ?? p.plan_type, hideBelow: "md" },
                    { key: "d", header: "Length", cell: (p) => `${p.duration_days} days` },
                    ...(meta?.can_view_payments ? [{ key: "p", header: "Price", cell: (p: PlanOut) => formatMoney(p.price, p.currency) }] : []),
                    { key: "f", header: "Freeze days", cell: (p) => (p.freeze_days_allowed == null ? "Gym default" : p.freeze_days_allowed), hideBelow: "lg" },
                    { key: "s", header: "Sessions", cell: (p) => (p.session_allowance == null ? "Not limited" : p.session_allowance), hideBelow: "lg" },
                    { key: "a", header: "Status", cell: (p) => <State value={p.active ? "available" : "withdrawn"} /> },
                    ...(canEdit ? [{ key: "x", header: <span className="sr-only">Actions</span>, cell: (p: PlanOut) => <div className="flex justify-end gap-1"><Button size="sm" variant="ghost" onClick={() => edit(p)}>Edit</Button><Button size="sm" variant="ghost" onClick={() => void toggle(p)}>{p.active ? "Retire" : "Bring back"}</Button></div> }] : []),
                ]}
                rows={data}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(p) => p.id}
                empty={{ icon: Tag, title: "No plans yet", description: "Create monthly, quarterly, half-yearly, annual or custom plans.", action: canEdit ? <Button onClick={() => setForm({ ...EMPTY })}>New plan</Button> : undefined }}
            />
            <Dialog open={form !== null} onOpenChange={(v) => { if (!v) { setForm(null); setProblem(null); } }}>
                <DialogContent className="max-w-xl">
                    <DialogHeader><DialogTitle>{form?.id ? "Edit plan" : "New plan"}</DialogTitle><DialogDescription>Changing a plan does not change memberships already sold.</DialogDescription></DialogHeader>
                    {form && (
                        <form onSubmit={save} className="grid gap-3 sm:grid-cols-2">
                            <Field label="Plan name" htmlFor="pl-name"><Input id="pl-name" value={form.name} onChange={set("name")} required maxLength={120} /></Field>
                            <Field label="Type" htmlFor="pl-type"><NativeSelect id="pl-type" value={form.plan_type} onChange={(e) => choose(e.target.value)}>{Object.entries(LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</NativeSelect></Field>
                            <Field label="Length (days)" htmlFor="pl-days"><Input id="pl-days" type="number" min={1} max={3660} value={form.duration_days} onChange={set("duration_days")} required /></Field>
                            <Field label="Price (₹)" htmlFor="pl-price"><Input id="pl-price" type="number" min={0} step="0.01" value={form.price} onChange={set("price")} /></Field>
                            <Field label="Facilities included" htmlFor="pl-fac" hint="Comma separated" className="sm:col-span-2"><Input id="pl-fac" value={form.facilities} onChange={set("facilities")} placeholder="Cardio, Weights, Steam room" /></Field>
                            <Field label="Sessions included" htmlFor="pl-ses" hint="Empty = not limited"><Input id="pl-ses" type="number" min={0} value={form.session_allowance} onChange={set("session_allowance")} /></Field>
                            <Field label="Freeze days allowed" htmlFor="pl-frz" hint="Empty = use the gym's policy"><Input id="pl-frz" type="number" min={0} max={365} value={form.freeze_days_allowed} onChange={set("freeze_days_allowed")} /></Field>
                            <Field label="Description" htmlFor="pl-desc" className="sm:col-span-2"><Input id="pl-desc" value={form.description} onChange={set("description")} maxLength={2000} /></Field>
                            {problem && <p role="alert" className="text-sm text-destructive sm:col-span-2">{problem}</p>}
                            <DialogFooter className="sm:col-span-2"><Button type="button" variant="outline" onClick={() => setForm(null)}>Cancel</Button><Button type="submit">Save plan</Button></DialogFooter>
                        </form>
                    )}
                </DialogContent>
            </Dialog>
        </div>
    );
}
