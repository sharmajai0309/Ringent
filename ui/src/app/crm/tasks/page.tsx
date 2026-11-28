"use client";

import { ListTodo, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { listTasksApiV1CrmTasksGet, updateTaskApiV1CrmTasksTaskIdPatch } from "@/client/sdk.gen";
import type { TaskOut, TaskPage } from "@/client/types.gen";
import { NativeSelect, Pager } from "@/components/crm/fields";
import { TaskDialog } from "@/components/crm/TaskDialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip } from "@/components/ui/status-chip";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { memberLabel, useCrmMeta } from "@/lib/crm";
import { formatDateTime } from "@/lib/dateTime";

type View = "open" | "mine" | "overdue" | "done" | "all";

export default function TasksPage() {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const timezone = useOrganizationTimezone();
    const [view, setView] = useState<View>("open");
    const [page, setPage] = useState(1);
    const [data, setData] = useState<TaskPage | null>(null);
    const [adding, setAdding] = useState(false);

    const load = useCallback(async () => {
        const query = {
            open: { status: "open" as const },
            mine: { status: "open" as const, mine: true },
            overdue: { overdue: true },
            done: { status: "done" as const },
            all: {},
        }[view];
        const response = await listTasksApiV1CrmTasksGet({ query: { ...query, page, page_size: 50 } });
        setData(response.data ?? null);
    }, [view, page]);

    useEffect(() => {
        void load();
    }, [load]);

    const setStatus = async (task: TaskOut, status: "done" | "open" | "cancelled") => {
        const response = await updateTaskApiV1CrmTasksTaskIdPatch({ path: { task_id: task.id }, body: { status } });
        if (response.error) toast.error(detailFromError(response.error, "Could not update"));
        await load();
    };

    const reassign = async (task: TaskOut, userId: string) => {
        const response = await updateTaskApiV1CrmTasksTaskIdPatch({ path: { task_id: task.id }, body: { assigned_user_id: userId ? Number(userId) : null } });
        if (response.error) toast.error(detailFromError(response.error, "Could not reassign"));
        await load();
    };

    return (
        <div className="space-y-6">
            <PageHeader title="Tasks" description="Follow-ups from your team and from calls."
                actions={can("crm.activities.manage") && <Button onClick={() => setAdding(true)}><Plus className="mr-1 h-4 w-4" />New task</Button>} />
            <Card>
                <CardContent className="space-y-4 pt-6">
                    <div className="flex items-center gap-2">
                        <label htmlFor="t-view" className="text-sm text-muted-foreground">Show</label>
                        <NativeSelect id="t-view" className="w-44" value={view} onChange={(e) => { setView(e.target.value as View); setPage(1); }}>
                            <option value="open">Open</option>
                            <option value="mine">Mine, open</option>
                            <option value="overdue">Overdue</option>
                            <option value="done">Done</option>
                            <option value="all">All</option>
                        </NativeSelect>
                    </div>
                    {!data ? <div className="h-24 animate-pulse rounded bg-muted" aria-busy /> : data.items.length === 0 ? (
                        <EmptyState icon={ListTodo} title="No tasks here" />
                    ) : (
                        <ul className="divide-y">
                            {data.items.map((t) => {
                                const overdue = t.status === "open" && t.due_at && new Date(t.due_at) < new Date();
                                return (
                                    <li key={t.id} className="flex flex-col gap-2 py-3 md:flex-row md:items-center md:justify-between">
                                        <div className="min-w-0 text-sm">
                                            <p className={t.status === "done" ? "text-muted-foreground line-through" : "font-medium"}>{t.title}</p>
                                            <p className="text-xs text-muted-foreground">
                                                {t.contact_id != null && <><Link className="underline" href={`/crm/contacts/${t.contact_id}`}>{data.contact_names?.[t.contact_id]}</Link> · </>}
                                                {t.due_at ? <span className={overdue ? "font-semibold text-red-700 dark:text-red-400" : ""}>due {formatDateTime(t.due_at, timezone)}</span> : "no due date"}
                                                {t.created_via === "agent" && " · from a call"}
                                            </p>
                                        </div>
                                        <div className="flex flex-wrap items-center gap-2">
                                            {overdue && <StatusChip tone="danger">Overdue</StatusChip>}
                                            {can("crm.assignments.manage") ? (
                                                <NativeSelect aria-label="Assigned to" className="h-8 w-48" value={t.assigned_user_id ?? ""} onChange={(e) => reassign(t, e.target.value)}>
                                                    <option value="">Unassigned</option>
                                                    {meta?.members.map((m) => <option key={m.id} value={m.id}>{memberLabel(meta, m.id)}</option>)}
                                                </NativeSelect>
                                            ) : <span className="text-xs text-muted-foreground">{memberLabel(meta, t.assigned_user_id)}</span>}
                                            {can("crm.activities.manage") && (t.status === "open"
                                                ? <Button size="sm" variant="outline" onClick={() => setStatus(t, "done")}>Done</Button>
                                                : <Button size="sm" variant="ghost" onClick={() => setStatus(t, "open")}>Reopen</Button>)}
                                        </div>
                                    </li>
                                );
                            })}
                        </ul>
                    )}
                    {data && <Pager page={page} pageSize={50} total={data.total} onPage={setPage} />}
                </CardContent>
            </Card>
            <TaskDialog open={adding} onOpenChange={setAdding} onCreated={load} />
        </div>
    );
}
