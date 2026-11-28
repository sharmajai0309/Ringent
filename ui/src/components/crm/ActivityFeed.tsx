"use client";

import { Bot, MessageSquare, Phone, RefreshCw, UserRound } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { listActivitiesApiV1CrmActivitiesGet } from "@/client/sdk.gen";
import type { ActivityPage } from "@/client/types.gen";
import { NativeSelect, Pager } from "@/components/crm/fields";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { memberLabel, useCrmMeta } from "@/lib/crm";
import { formatDateTime } from "@/lib/dateTime";

const KINDS = ["", "call", "note", "status_change", "assignment", "appointment", "task", "membership", "created"];

/** CRM history: who did what to which record, newest first. Calls link to their recording. */
export function ActivityFeed({ contactId, refreshKey = 0, showFilter = true }: { contactId?: number; refreshKey?: number; showFilter?: boolean }) {
    const { meta } = useCrmMeta();
    const timezone = useOrganizationTimezone();
    const [kind, setKind] = useState("");
    const [page, setPage] = useState(1);
    const [data, setData] = useState<ActivityPage | null>(null);

    const load = useCallback(async () => {
        const response = await listActivitiesApiV1CrmActivitiesGet({
            query: { contact_id: contactId, kind: kind || undefined, page, page_size: 25 },
        });
        setData(response.data ?? null);
    }, [contactId, kind, page]);

    useEffect(() => {
        void load();
    }, [load, refreshKey]);

    return (
        <div className="space-y-3">
            {showFilter && (
                <div className="flex items-center gap-2">
                    <label htmlFor="act-kind" className="text-sm text-muted-foreground">Show</label>
                    <NativeSelect id="act-kind" className="w-48" value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }}>
                        {KINDS.map((k) => <option key={k} value={k}>{k ? k.replace("_", " ") : "Everything"}</option>)}
                    </NativeSelect>
                </div>
            )}
            {!data ? (
                <div className="space-y-2" aria-busy>{[0, 1, 2].map((i) => <div key={i} className="h-12 animate-pulse rounded bg-muted" />)}</div>
            ) : data.items.length === 0 ? (
                <p className="text-sm text-muted-foreground">Nothing recorded yet.</p>
            ) : (
                <ol className="space-y-3">
                    {data.items.map((a) => {
                        const Icon = a.actor_kind === "agent" ? Bot : a.actor_kind === "sync" ? RefreshCw : a.kind === "note" ? MessageSquare : a.kind === "call" ? Phone : UserRound;
                        return (
                            <li key={a.id} className="flex gap-3">
                                <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-muted">
                                    <Icon className="h-4 w-4 text-muted-foreground" aria-hidden />
                                </span>
                                <div className="min-w-0 text-sm">
                                    <p>
                                        <span className="font-medium">{a.summary}</span>
                                        {!contactId && a.contact_id != null && (
                                            <> · <Link className="underline" href={`/crm/contacts/${a.contact_id}`}>{data.contact_names?.[a.contact_id] ?? `#${a.contact_id}`}</Link></>
                                        )}
                                    </p>
                                    {a.body && a.body !== a.summary && <p className="whitespace-pre-wrap text-muted-foreground">{a.body}</p>}
                                    <p className="text-xs text-muted-foreground">
                                        {formatDateTime(a.created_at, timezone)} · {a.actor_kind === "agent" ? "Voice agent" : a.actor_kind === "user" ? memberLabel(meta, a.actor_user_id) : a.actor_kind}
                                        {a.workflow_run_id != null && data.run_workflows?.[a.workflow_run_id] != null && (
                                            <> · <Link className="underline" href={`/workflow/${data.run_workflows[a.workflow_run_id]}/run/${a.workflow_run_id}`}>open call #{a.workflow_run_id}</Link></>
                                        )}
                                    </p>
                                </div>
                            </li>
                        );
                    })}
                </ol>
            )}
            {data && <Pager page={page} pageSize={25} total={data.total} onPage={setPage} />}
        </div>
    );
}
