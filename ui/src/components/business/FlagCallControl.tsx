"use client";

import { Flag, Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { flagWorkflowRunApiV1WorkflowWorkflowIdRunsRunIdFlagPut } from "@/client/sdk.gen";
import { Button } from "@/components/ui/button";
import { detailFromError } from "@/lib/apiError";

type Flag = { note?: string } | null | undefined;

/** "This call went wrong": one button and a short note, so the owner can find the call again. */
export function FlagCallControl({
    workflowId,
    runId,
    initialFlag,
}: {
    workflowId: number;
    runId: number;
    initialFlag?: Flag;
}) {
    const [flagged, setFlagged] = useState(Boolean(initialFlag));
    const [saved, setSaved] = useState(initialFlag?.note ?? "");
    const [editing, setEditing] = useState(false);
    const [note, setNote] = useState(initialFlag?.note ?? "");
    const [busy, setBusy] = useState(false);

    const send = async (next: boolean) => {
        setBusy(true);
        try {
            const res = await flagWorkflowRunApiV1WorkflowWorkflowIdRunsRunIdFlagPut({
                path: { workflow_id: workflowId, run_id: runId },
                body: { flagged: next, note: next ? note.trim() : "" },
            });
            if (res.error) throw new Error(detailFromError(res.error));
            setFlagged(next);
            setSaved(next ? note.trim() : "");
            if (!next) setNote("");
            setEditing(false);
            toast.success(next ? "Call flagged. It shows on your Overview." : "Flag removed");
        } catch (err) {
            toast.error(err instanceof Error ? err.message : "Could not save the flag");
        } finally {
            setBusy(false);
        }
    };

    if (editing) {
        return (
            <div className="flex w-72 flex-col gap-2">
                <label htmlFor="flag-note" className="text-sm font-medium">What went wrong? (optional)</label>
                <textarea
                    id="flag-note"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    rows={3}
                    maxLength={500}
                    className="w-full rounded-md border bg-transparent px-3 py-2 text-sm"
                    placeholder="It asked for my name twice."
                />
                <div className="flex gap-2">
                    <Button size="sm" onClick={() => send(true)} disabled={busy}>
                        {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                        Flag this call
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => setEditing(false)} disabled={busy}>
                        Cancel
                    </Button>
                </div>
            </div>
        );
    }

    if (flagged) {
        return (
            <div className="flex flex-col items-start gap-1">
                <span className="flex items-center gap-1 text-sm font-medium text-amber-700 dark:text-amber-400">
                    <Flag className="h-4 w-4" /> Flagged{saved ? `: ${saved}` : ""}
                </span>
                <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => setEditing(true)} disabled={busy}>
                        Edit note
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => send(false)} disabled={busy}>
                        Remove flag
                    </Button>
                </div>
            </div>
        );
    }

    return (
        <Button variant="outline" className="gap-2" onClick={() => setEditing(true)}>
            <Flag className="h-4 w-4" /> Flag this call
        </Button>
    );
}
