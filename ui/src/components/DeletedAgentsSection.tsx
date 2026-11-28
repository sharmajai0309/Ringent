"use client";

import { Loader2, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
    getWorkflowsApiV1WorkflowFetchGet,
    updateWorkflowStatusApiV1WorkflowWorkflowIdStatusPut,
} from "@/client/sdk.gen";
import type { WorkflowListResponse } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { formatDate } from "@/lib/dateTime";

const DAY_MS = 24 * 60 * 60 * 1000;

/** Whole days until an agent is removed for good (0 once the removal is due). */
export function daysLeft(purgeAt: string | null | undefined, now: number = Date.now()): number | null {
    if (!purgeAt) return null;
    const ms = new Date(purgeAt).getTime() - now;
    if (Number.isNaN(ms)) return null;
    return Math.max(0, Math.ceil(ms / DAY_MS));
}

/** Deleted agents: restorable until the date the server says they are removed for good. */
export function DeletedAgentsSection() {
    const { can } = usePermissions();
    const canRestore = can("agents.edit");
    const timezone = useOrganizationTimezone();
    const [agents, setAgents] = useState<WorkflowListResponse[] | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [restoringId, setRestoringId] = useState<number | null>(null);

    const load = useCallback(async () => {
        setError(null);
        try {
            const response = await getWorkflowsApiV1WorkflowFetchGet({ query: { status: "archived" } });
            if (response.error) {
                setError(detailFromError(response.error, "Could not load deleted agents."));
                setAgents((current) => current ?? []);
                return;
            }
            const data = response.data ?? [];
            const list = Array.isArray(data) ? data : [data];
            setAgents(
                list
                    .filter((agent) => agent.status === "archived")
                    .sort((a, b) => (a.purge_at ?? "").localeCompare(b.purge_at ?? "")),
            );
        } catch {
            setError("Could not load deleted agents.");
            setAgents((current) => current ?? []);
        }
    }, []);

    useEffect(() => {
        void load();
    }, [load]);

    const restore = async (agent: WorkflowListResponse) => {
        setRestoringId(agent.id);
        try {
            const response = await updateWorkflowStatusApiV1WorkflowWorkflowIdStatusPut({
                path: { workflow_id: agent.id },
                body: { status: "active" },
            });
            if (response.error || !response.data) {
                toast.error(detailFromError(response.error, "Could not restore the agent."));
                return;
            }
            toast.success(`"${agent.name}" restored. It is back in your agents.`);
            await load();
        } catch {
            toast.error("Could not restore the agent. Check your connection and try again.");
        } finally {
            setRestoringId(null);
        }
    };

    if (agents === null) {
        return (
            <div className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Loading deleted agents...
            </div>
        );
    }

    return (
        <div className="space-y-3">
            {error && (
                <div className="flex items-center justify-between gap-3 rounded-lg border border-destructive/40 p-3 text-sm" role="alert">
                    <span>{error}</span>
                    <Button variant="outline" size="sm" onClick={() => void load()}>
                        Try again
                    </Button>
                </div>
            )}
            {agents.length === 0 && !error ? (
                <p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
                    No deleted agents.
                </p>
            ) : (
                <ul className="divide-y divide-border/60 rounded-lg border">
                    {agents.map((agent) => {
                        const left = daysLeft(agent.purge_at);
                        return (
                            <li key={agent.id} className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
                                <div className="min-w-0">
                                    <p className="truncate font-medium">{agent.name}</p>
                                    <p className="text-sm text-muted-foreground">
                                        {agent.archived_at
                                            ? `Deleted on ${formatDate(agent.archived_at, timezone)}`
                                            : "Deleted"}
                                        {agent.purge_at && left !== null
                                            ? `. Removed for good on ${formatDate(agent.purge_at, timezone)} (${
                                                  left === 0 ? "due now" : `${left} day${left === 1 ? "" : "s"} left`
                                              }).`
                                            : "."}
                                    </p>
                                </div>
                                {canRestore && (
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        onClick={() => void restore(agent)}
                                        disabled={restoringId !== null}
                                        className="flex items-center gap-2 self-start sm:self-auto"
                                    >
                                        {restoringId === agent.id ? (
                                            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                                        ) : (
                                            <RotateCcw size={16} aria-hidden />
                                        )}
                                        Restore
                                    </Button>
                                )}
                            </li>
                        );
                    })}
                </ul>
            )}
        </div>
    );
}
