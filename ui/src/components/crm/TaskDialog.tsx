"use client";

import { useState } from "react";
import { toast } from "sonner";

import { createTaskApiV1CrmTasksPost } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { ContactPicker } from "@/components/crm/ContactPicker";
import { Field, NativeSelect } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { crmLabel, memberLabel, useCrmMeta } from "@/lib/crm";

export function TaskDialog({
    open,
    onOpenChange,
    contact: fixedContact,
    onCreated,
}: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    contact?: ContactOut | null;
    onCreated: () => void;
}) {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const [contact, setContact] = useState<ContactOut | null>(null);
    const [title, setTitle] = useState("");
    const [due, setDue] = useState("");
    const [assignee, setAssignee] = useState("");
    const [saving, setSaving] = useState(false);

    const save = async (event: React.FormEvent) => {
        event.preventDefault();
        setSaving(true);
        const response = await createTaskApiV1CrmTasksPost({
            body: {
                title,
                contact_id: (fixedContact ?? contact)?.id ?? null,
                due_at: due ? new Date(due).toISOString() : null,
                assigned_user_id: assignee ? Number(assignee) : null,
            },
        });
        setSaving(false);
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not add the task"));
            return;
        }
        toast.success("Task added");
        setTitle("");
        setDue("");
        setAssignee("");
        setContact(null);
        onCreated();
        onOpenChange(false);
    };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="sm:max-w-md">
                <form onSubmit={save} className="space-y-4">
                    <DialogHeader><DialogTitle>New follow-up task</DialogTitle></DialogHeader>
                    <Field label="What needs doing" htmlFor="t-title"><Input id="t-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} required autoFocus /></Field>
                    {!fixedContact && (
                        <Field label={`${crmLabel(meta, "contact")} (optional)`} htmlFor="t-contact"><ContactPicker id="t-contact" value={contact} onChange={setContact} /></Field>
                    )}
                    <Field label="Due" htmlFor="t-due"><Input id="t-due" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
                    {can("crm.assignments.manage") && (
                        <Field label="Assign to" htmlFor="t-assign">
                            <NativeSelect id="t-assign" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                                <option value="">Me</option>
                                {meta?.members.map((m) => <option key={m.id} value={m.id}>{memberLabel(meta, m.id)}</option>)}
                            </NativeSelect>
                        </Field>
                    )}
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
                        <Button type="submit" disabled={saving || !title.trim()}>{saving ? "Saving…" : "Add task"}</Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}
