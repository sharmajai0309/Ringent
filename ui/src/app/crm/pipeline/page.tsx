"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { listContactsApiV1CrmContactsGet, updateContactApiV1CrmContactsContactIdPatch } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { NativeSelect } from "@/components/crm/fields";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { crmLabel, memberLabel, useCrmMeta } from "@/lib/crm";
import { cn } from "@/lib/utils";

/** Open enquiries by stage. Moving one records the change on its history; a "won" stage
 * makes the person a customer. */
export default function PipelinePage() {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const [leads, setLeads] = useState<ContactOut[] | null>(null);
    const [total, setTotal] = useState(0);

    const load = useCallback(async () => {
        const response = await listContactsApiV1CrmContactsGet({ query: { lifecycle: "lead", page_size: 100, sort: "-updated_at" } });
        setLeads(response.data?.items ?? []);
        setTotal(response.data?.total ?? 0);
    }, []);

    useEffect(() => {
        void load();
    }, [load]);

    const move = async (lead: ContactOut, stageId: string) => {
        const response = await updateContactApiV1CrmContactsContactIdPatch({
            path: { contact_id: lead.id },
            body: { stage_id: stageId ? Number(stageId) : null },
        });
        if (response.error) toast.error(detailFromError(response.error, "Could not move"));
        await load();
    };

    const stages = meta?.stages ?? [];
    const columns = [{ id: null as number | null, name: "No stage", outcome: "open" }, ...stages];

    return (
        <div className="space-y-6">
            <PageHeader title="Pipeline" description={`${total} open ${crmLabel(meta, "leads").toLowerCase()}${total > 100 ? ", showing the 100 most recently changed" : ""}.`} />
            {stages.length === 0 && <p className="text-sm text-muted-foreground">No stages yet. Add them in <Link className="underline" href="/crm/settings">Setup</Link> or install a business template.</p>}
            <div className="flex gap-4 overflow-x-auto pb-4" role="list" aria-label="Pipeline stages">
                {columns.map((col) => {
                    const inStage = (leads ?? []).filter((l) => (l.stage_id ?? null) === col.id);
                    if (col.id === null && inStage.length === 0) return null;
                    return (
                        <section key={col.id ?? "none"} role="listitem" aria-label={col.name} className="w-72 shrink-0 rounded-xl border bg-muted/30 p-3">
                            <h2 className="mb-3 flex items-center justify-between text-sm font-semibold">
                                <span className={cn(col.outcome === "won" && "text-green-700 dark:text-green-400", col.outcome === "lost" && "text-muted-foreground")}>{col.name}</span>
                                <span className="rounded-full bg-background px-2 text-xs tabular-nums">{inStage.length}</span>
                            </h2>
                            <ul className="space-y-2">
                                {inStage.map((lead) => (
                                    <li key={lead.id} className="rounded-lg border bg-card p-3 text-sm shadow-xs">
                                        <Link href={`/crm/contacts/${lead.id}`} className="font-medium hover:underline">{lead.name || lead.phone || "Unnamed"}</Link>
                                        {lead.interest && <p className="text-muted-foreground">{lead.interest}</p>}
                                        <p className="text-xs text-muted-foreground">{memberLabel(meta, lead.assigned_user_id)}{lead.created_via === "agent" ? " · from a call" : ""}</p>
                                        {can("crm.leads.manage") && (
                                            <NativeSelect aria-label={`Move ${lead.name ?? "lead"}`} className="mt-2 h-8" value={lead.stage_id ?? ""} onChange={(e) => move(lead, e.target.value)}>
                                                <option value="">No stage</option>
                                                {stages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                                            </NativeSelect>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        </section>
                    );
                })}
            </div>
        </div>
    );
}
