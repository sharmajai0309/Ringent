"use client";

import { Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import {
    createCustomFieldApiV1CrmCustomFieldsPost,
    createSourceApiV1CrmSourcesPost,
    createStageApiV1CrmStagesPost,
    deleteCustomFieldApiV1CrmCustomFieldsFieldIdDelete,
    deleteSourceApiV1CrmSourcesSourceIdDelete,
    deleteStageApiV1CrmStagesStageIdDelete,
    updateStageApiV1CrmStagesStageIdPatch,
} from "@/client/sdk.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { TemplatePicker } from "@/components/crm/TemplatePicker";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { humanize, useCrmMeta } from "@/lib/crm";

type Outcome = "open" | "won" | "lost";
type FieldType = "text" | "number" | "date" | "select" | "boolean";

export default function CrmSettingsPage() {
    const { meta, reload } = useCrmMeta();
    const { can } = usePermissions();
    const [stage, setStage] = useState({ name: "", outcome: "open" as Outcome });
    const [source, setSource] = useState("");
    const [field, setField] = useState({ label: "", key: "", field_type: "text" as FieldType, options: "", required: false });

    if (!can("crm.settings.manage")) return <p className="text-sm text-muted-foreground">Only owners, admins and managers change CRM setup.</p>;

    const run = async (call: Promise<{ error?: unknown }>, done: string) => {
        const response = await call;
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not save"));
            return false;
        }
        toast.success(done);
        await reload();
        return true;
    };
    const installed = meta?.templates.filter((t) => t.installed_version != null) ?? [];

    return (
        <div className="space-y-6">
            <PageHeader title="CRM setup" description="Business templates, pipeline stages, lead sources and your own fields." />

            <Card>
                <CardHeader>
                    <CardTitle>Business templates</CardTitle>
                    <CardDescription>Installing or upgrading only adds. Anything you renamed or added stays as it is.</CardDescription>
                </CardHeader>
                <CardContent><TemplatePicker /></CardContent>
            </Card>

            {installed.length > 0 && (
                <Card>
                    <CardHeader>
                        <CardTitle>What to put in your knowledge base</CardTitle>
                        <CardDescription>Your agent answers from these. Write your real details; nothing here is filled in for you.</CardDescription>
                    </CardHeader>
                    <CardContent className="space-y-4">
                        {installed.map((t) => (
                            <div key={t.key}>
                                <p className="mb-2 text-sm font-semibold">{t.name}</p>
                                <ul className="grid gap-2 md:grid-cols-2">
                                    {t.knowledge_guide.map((g) => (
                                        <li key={String(g.section)} className="rounded-lg border p-3 text-sm">
                                            <p className="font-medium">{String(g.section)}</p>
                                            <p className="text-muted-foreground">{String(g.write)}</p>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        ))}
                        <Link href="/files" className="text-sm underline">Open the knowledge base</Link>
                    </CardContent>
                </Card>
            )}

            <Card>
                <CardHeader><CardTitle>Pipeline stages</CardTitle><CardDescription>A “won” stage turns the enquiry into a customer.</CardDescription></CardHeader>
                <CardContent className="space-y-3">
                    <ul className="divide-y">
                        {meta?.stages.map((s) => (
                            <li key={s.id} className="flex flex-wrap items-center gap-2 py-2">
                                <Input aria-label="Stage name" className="max-w-xs" defaultValue={s.name}
                                    onBlur={(e) => e.target.value.trim() && e.target.value !== s.name &&
                                        run(updateStageApiV1CrmStagesStageIdPatch({ path: { stage_id: s.id }, body: { name: e.target.value.trim(), outcome: s.outcome as Outcome } }), "Stage renamed")} />
                                <NativeSelect aria-label="Outcome" className="w-28" value={s.outcome}
                                    onChange={(e) => run(updateStageApiV1CrmStagesStageIdPatch({ path: { stage_id: s.id }, body: { name: s.name, outcome: e.target.value as Outcome } }), "Saved")}>
                                    <option value="open">Open</option><option value="won">Won</option><option value="lost">Lost</option>
                                </NativeSelect>
                                <Button size="icon" variant="ghost" aria-label={`Delete ${s.name}`}
                                    onClick={() => run(deleteStageApiV1CrmStagesStageIdDelete({ path: { stage_id: s.id } }), "Stage deleted; its records keep everything else")}>
                                    <Trash2 className="h-4 w-4" />
                                </Button>
                            </li>
                        ))}
                    </ul>
                    <form className="flex flex-wrap items-end gap-2" onSubmit={async (e) => {
                        e.preventDefault();
                        if (await run(createStageApiV1CrmStagesPost({ body: stage }), "Stage added")) setStage({ name: "", outcome: "open" });
                    }}>
                        <Field label="New stage" htmlFor="st-name"><Input id="st-name" value={stage.name} onChange={(e) => setStage({ ...stage, name: e.target.value })} required maxLength={80} /></Field>
                        <NativeSelect aria-label="Outcome" className="w-28" value={stage.outcome} onChange={(e) => setStage({ ...stage, outcome: e.target.value as Outcome })}>
                            <option value="open">Open</option><option value="won">Won</option><option value="lost">Lost</option>
                        </NativeSelect>
                        <Button type="submit">Add</Button>
                    </form>
                </CardContent>
            </Card>

            <div className="grid gap-6 lg:grid-cols-2">
                <Card>
                    <CardHeader><CardTitle>Lead sources</CardTitle></CardHeader>
                    <CardContent className="space-y-3">
                        <ul className="flex flex-wrap gap-2">
                            {meta?.sources.map((s) => (
                                <li key={s.id} className="inline-flex items-center gap-1 rounded-full border px-3 py-1 text-sm">
                                    {s.name}
                                    <button type="button" aria-label={`Delete ${s.name}`} className="cursor-pointer text-muted-foreground hover:text-foreground"
                                        onClick={() => run(deleteSourceApiV1CrmSourcesSourceIdDelete({ path: { source_id: s.id } }), "Source deleted")}>
                                        <Trash2 className="h-3.5 w-3.5" />
                                    </button>
                                </li>
                            ))}
                        </ul>
                        <form className="flex gap-2" onSubmit={async (e) => {
                            e.preventDefault();
                            if (await run(createSourceApiV1CrmSourcesPost({ body: { name: source } }), "Source added")) setSource("");
                        }}>
                            <Input aria-label="New source" placeholder="e.g. Instagram" value={source} onChange={(e) => setSource(e.target.value)} required maxLength={80} />
                            <Button type="submit">Add</Button>
                        </form>
                    </CardContent>
                </Card>

                <Card>
                    <CardHeader><CardTitle>Your own fields</CardTitle><CardDescription>Up to 25. The agent never reads them unless a tool returns them.</CardDescription></CardHeader>
                    <CardContent className="space-y-3">
                        <ul className="divide-y text-sm">
                            {meta?.custom_fields.map((f) => (
                                <li key={f.id} className="flex items-center justify-between py-2">
                                    <span>{f.label} <span className="text-muted-foreground">· {humanize(f.field_type)}{f.required ? " · required" : ""}</span></span>
                                    <Button size="icon" variant="ghost" aria-label={`Delete ${f.label}`}
                                        onClick={() => run(deleteCustomFieldApiV1CrmCustomFieldsFieldIdDelete({ path: { field_id: f.id } }), "Field deleted")}>
                                        <Trash2 className="h-4 w-4" />
                                    </Button>
                                </li>
                            ))}
                        </ul>
                        <form className="grid gap-2 sm:grid-cols-2" onSubmit={async (e) => {
                            e.preventDefault();
                            const key = field.key || field.label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "f_$1");
                            const ok = await run(createCustomFieldApiV1CrmCustomFieldsPost({
                                body: {
                                    key, label: field.label, field_type: field.field_type, required: field.required,
                                    options: field.field_type === "select" ? field.options.split(",").map((o) => o.trim()).filter(Boolean) : null,
                                },
                            }), "Field added");
                            if (ok) setField({ label: "", key: "", field_type: "text", options: "", required: false });
                        }}>
                            <Field label="Label" htmlFor="f-label"><Input id="f-label" value={field.label} onChange={(e) => setField({ ...field, label: e.target.value })} required maxLength={80} /></Field>
                            <Field label="Type" htmlFor="f-type">
                                <NativeSelect id="f-type" value={field.field_type} onChange={(e) => setField({ ...field, field_type: e.target.value as FieldType })}>
                                    {["text", "number", "date", "select", "boolean"].map((t) => <option key={t} value={t}>{t === "select" ? "List" : t === "boolean" ? "Yes / no" : humanize(t)}</option>)}
                                </NativeSelect>
                            </Field>
                            {field.field_type === "select" && (
                                <Field label="Options, comma separated" htmlFor="f-opts" className="sm:col-span-2"><Input id="f-opts" value={field.options} onChange={(e) => setField({ ...field, options: e.target.value })} required /></Field>
                            )}
                            <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4" checked={field.required} onChange={(e) => setField({ ...field, required: e.target.checked })} />Required</label>
                            <Button type="submit" className="sm:justify-self-end">Add field</Button>
                        </form>
                    </CardContent>
                </Card>
            </div>
        </div>
    );
}
