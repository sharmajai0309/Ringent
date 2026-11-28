"use client";

import { ArrowLeft, CalendarPlus, ListPlus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
    addNoteApiV1CrmContactsContactIdNotesPost,
    deleteContactApiV1CrmContactsContactIdDelete,
    getContactApiV1CrmContactsContactIdGet,
    listAppointmentsApiV1CrmAppointmentsGet,
    listTasksApiV1CrmTasksGet,
    updateAppointmentApiV1CrmAppointmentsAppointmentIdPatch,
    updateContactApiV1CrmContactsContactIdPatch,
    updateTaskApiV1CrmTasksTaskIdPatch,
} from "@/client/sdk.gen";
import type { AppointmentOut, ContactOut, TaskOut } from "@/client/types.gen";
import { ActivityFeed } from "@/components/crm/ActivityFeed";
import { BookAppointmentDialog } from "@/components/crm/BookAppointmentDialog";
import { ConvertToMemberDialog } from "@/components/crm/ConvertToMemberDialog";
import { Field, NativeSelect } from "@/components/crm/fields";
import { MembershipsForContact } from "@/components/crm/GymMemberships";
import { TaskDialog } from "@/components/crm/TaskDialog";
import {
    AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
    AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { StatusChip } from "@/components/ui/status-chip";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { appointmentTone, crmLabel, hasModule, humanize, lifecycleTone, memberLabel, staffName, useCrmMeta } from "@/lib/crm";
import { formatDateTime } from "@/lib/dateTime";

export default function ContactPage() {
    const { contactId } = useParams<{ contactId: string }>();
    const id = Number(contactId);
    const router = useRouter();
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const timezone = useOrganizationTimezone();
    const [contact, setContact] = useState<ContactOut | null>(null);
    const [missing, setMissing] = useState(false);
    const [form, setForm] = useState<Record<string, string>>({});
    const [custom, setCustom] = useState<Record<string, unknown>>({});
    const [saving, setSaving] = useState(false);
    const [note, setNote] = useState("");
    const [refresh, setRefresh] = useState(0);
    const [tasks, setTasks] = useState<TaskOut[]>([]);
    const [appointments, setAppointments] = useState<AppointmentOut[]>([]);
    const [booking, setBooking] = useState(false);
    const [addingTask, setAddingTask] = useState(false);
    const [confirmDelete, setConfirmDelete] = useState(false);
    const [converting, setConverting] = useState(false);

    const fill = (c: ContactOut) => {
        setContact(c);
        setForm({
            name: c.name ?? "", phone: c.phone ?? "", email: c.email ?? "", interest: c.interest ?? "",
            lifecycle: c.lifecycle, stage_id: c.stage_id ? String(c.stage_id) : "", source_id: c.source_id ? String(c.source_id) : "",
            assigned_user_id: c.assigned_user_id ? String(c.assigned_user_id) : "",
        });
        setCustom(c.custom_fields ?? {});
    };

    const load = useCallback(async () => {
        const response = await getContactApiV1CrmContactsContactIdGet({ path: { contact_id: id } });
        if (response.error || !response.data) {
            setMissing(true);
            return;
        }
        fill(response.data);
        const [t, a] = await Promise.all([
            listTasksApiV1CrmTasksGet({ query: { contact_id: id, page_size: 50 } }),
            can("crm.appointments.view") ? listAppointmentsApiV1CrmAppointmentsGet({ query: { contact_id: id, page_size: 50 } }) : null,
        ]);
        setTasks(t.data?.items ?? []);
        setAppointments(a?.data?.items ?? []);
    }, [id, can]);

    useEffect(() => {
        void load();
    }, [load, refresh]);

    if (missing) {
        return (
            <div className="space-y-4">
                <p>This record doesn&apos;t exist, or isn&apos;t assigned to you.</p>
                <Link href="/crm/contacts" className="underline">Back to the list</Link>
            </div>
        );
    }
    if (!contact) return <div className="h-40 animate-pulse rounded-xl bg-muted" aria-busy />;

    const canEdit = can(contact.lifecycle === "lead" ? "crm.leads.manage" : "crm.contacts.manage");

    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        const body: Record<string, unknown> = {
            name: form.name || null, phone: form.phone || null, email: form.email || null, interest: form.interest || null,
            lifecycle: form.lifecycle, stage_id: form.stage_id ? Number(form.stage_id) : null,
            source_id: form.source_id ? Number(form.source_id) : null, custom_fields: custom,
        };
        if (can("crm.assignments.manage")) body.assigned_user_id = form.assigned_user_id ? Number(form.assigned_user_id) : null;
        const response = await updateContactApiV1CrmContactsContactIdPatch({ path: { contact_id: id }, body });
        setSaving(false);
        if (response.error || !response.data) {
            toast.error(detailFromError(response.error, "Could not save"));
            return;
        }
        fill(response.data);
        setRefresh((r) => r + 1);
        toast.success("Saved");
    };

    const addNote = async () => {
        const response = await addNoteApiV1CrmContactsContactIdNotesPost({ path: { contact_id: id }, body: { text: note } });
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not add the note"));
            return;
        }
        setNote("");
        setRefresh((r) => r + 1);
    };

    const setTaskStatus = async (task: TaskOut, status: "done" | "open" | "cancelled") => {
        const response = await updateTaskApiV1CrmTasksTaskIdPatch({ path: { task_id: task.id }, body: { status } });
        if (response.error) toast.error(detailFromError(response.error, "Could not update"));
        setRefresh((r) => r + 1);
    };

    const setAppointmentStatus = async (a: AppointmentOut, status: "completed" | "cancelled" | "no_show") => {
        const response = await updateAppointmentApiV1CrmAppointmentsAppointmentIdPatch({ path: { appointment_id: a.id }, body: { status } });
        if (response.error) toast.error(detailFromError(response.error, "Could not update"));
        setRefresh((r) => r + 1);
    };

    const remove = async () => {
        const response = await deleteContactApiV1CrmContactsContactIdDelete({ path: { contact_id: id } });
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not delete"));
            return;
        }
        toast.success("Deleted");
        router.push("/crm/contacts");
    };

    const set = (key: string) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));

    return (
        <div className="space-y-6">
            <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                <div>
                    <Link href="/crm/contacts" className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
                        <ArrowLeft className="h-4 w-4" /> {crmLabel(meta, "contacts")}
                    </Link>
                    <h1 className="flex flex-wrap items-center gap-2 text-2xl font-bold">
                        {contact.name || contact.phone || "Unnamed"}
                        <StatusChip tone={lifecycleTone(contact.lifecycle)}>{contact.lifecycle === "lead" ? crmLabel(meta, "lead") : humanize(contact.lifecycle)}</StatusChip>
                    </h1>
                    <p className="text-sm text-muted-foreground">
                        Added {formatDateTime(contact.created_at, timezone)} {contact.created_via === "agent" ? "by the voice agent" : ""} · {memberLabel(meta, contact.assigned_user_id)}
                    </p>
                </div>
                <div className="flex flex-wrap gap-2">
                    {can("crm.appointments.manage") && <Button onClick={() => setBooking(true)}><CalendarPlus className="mr-1 h-4 w-4" />Book</Button>}
                    {can("crm.activities.manage") && <Button variant="outline" onClick={() => setAddingTask(true)}><ListPlus className="mr-1 h-4 w-4" />Follow-up</Button>}
                    {contact.lifecycle === "lead" && hasModule(meta, "gym_memberships") && can("crm.contacts.manage") && (
                        <Button variant="secondary" onClick={() => setConverting(true)}>Register as member</Button>
                    )}
                    {can("crm.contacts.delete") && (
                        <Button variant="ghost" aria-label="Delete" onClick={() => setConfirmDelete(true)}><Trash2 className="h-4 w-4" /></Button>
                    )}
                </div>
            </div>

            <div className="grid gap-6 lg:grid-cols-[minmax(0,22rem)_1fr]">
                <Card>
                    <CardHeader><CardTitle className="text-base">Details</CardTitle></CardHeader>
                    <CardContent>
                        <form onSubmit={save} className="grid gap-3">
                            <fieldset disabled={!canEdit} className="grid gap-3">
                                <Field label="Name" htmlFor="d-name"><Input id="d-name" value={form.name} onChange={set("name")} /></Field>
                                <Field label="Phone" htmlFor="d-phone"><Input id="d-phone" type="tel" value={form.phone} onChange={set("phone")} /></Field>
                                <Field label="Email" htmlFor="d-email"><Input id="d-email" type="email" value={form.email} onChange={set("email")} /></Field>
                                <Field label="Interested in" htmlFor="d-int"><Input id="d-int" value={form.interest} onChange={set("interest")} /></Field>
                                <Field label="Type" htmlFor="d-life">
                                    <NativeSelect id="d-life" value={form.lifecycle} onChange={set("lifecycle")}>
                                        <option value="lead">{crmLabel(meta, "lead")}</option>
                                        <option value="customer">{crmLabel(meta, "contact")}</option>
                                        <option value="inactive">Inactive</option>
                                    </NativeSelect>
                                </Field>
                                <Field label="Stage" htmlFor="d-stage">
                                    <NativeSelect id="d-stage" value={form.stage_id} onChange={set("stage_id")}>
                                        <option value="">No stage</option>
                                        {meta?.stages.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                                    </NativeSelect>
                                </Field>
                                <Field label="Source" htmlFor="d-src">
                                    <NativeSelect id="d-src" value={form.source_id} onChange={set("source_id")}>
                                        <option value="">Not known</option>
                                        {meta?.sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                                    </NativeSelect>
                                </Field>
                                <Field label="Assigned to" htmlFor="d-assign">
                                    <NativeSelect id="d-assign" value={form.assigned_user_id} onChange={set("assigned_user_id")} disabled={!can("crm.assignments.manage")}>
                                        <option value="">Nobody</option>
                                        {meta?.members.map((m) => <option key={m.id} value={m.id}>{memberLabel(meta, m.id)}</option>)}
                                    </NativeSelect>
                                </Field>
                                {meta?.custom_fields.map((f) => (
                                    <Field key={f.id} label={f.label} htmlFor={`d-cf-${f.key}`}>
                                        {f.field_type === "select" ? (
                                            <NativeSelect id={`d-cf-${f.key}`} value={String(custom[f.key] ?? "")} onChange={(e) => setCustom((c) => ({ ...c, [f.key]: e.target.value || null }))}>
                                                <option value="">—</option>
                                                {(f.options ?? []).map((o) => <option key={o} value={o}>{o}</option>)}
                                            </NativeSelect>
                                        ) : (
                                            <Input id={`d-cf-${f.key}`} type={f.field_type === "number" ? "number" : f.field_type === "date" ? "date" : "text"}
                                                value={String(custom[f.key] ?? "")} onChange={(e) => setCustom((c) => ({ ...c, [f.key]: e.target.value || null }))} />
                                        )}
                                    </Field>
                                ))}
                            </fieldset>
                            {canEdit && <Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save changes"}</Button>}
                        </form>
                    </CardContent>
                </Card>

                <Tabs defaultValue="activity">
                    <TabsList className="flex-wrap">
                        <TabsTrigger value="activity">History</TabsTrigger>
                        <TabsTrigger value="tasks">Tasks ({tasks.filter((t) => t.status === "open").length})</TabsTrigger>
                        {can("crm.appointments.view") && <TabsTrigger value="appointments">Appointments ({appointments.length})</TabsTrigger>}
                        {hasModule(meta, "gym_memberships") && <TabsTrigger value="membership">Membership</TabsTrigger>}
                    </TabsList>
                    <TabsContent value="activity" className="mt-4 space-y-4">
                        {can("crm.activities.manage") && (
                            <div className="space-y-2">
                                <label htmlFor="note" className="text-sm font-medium">Add a note</label>
                                <Textarea id="note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={5000} />
                                <Button size="sm" onClick={addNote} disabled={!note.trim()}>Save note</Button>
                            </div>
                        )}
                        <ActivityFeed contactId={id} refreshKey={refresh} showFilter={false} />
                    </TabsContent>
                    <TabsContent value="tasks" className="mt-4">
                        {tasks.length === 0 ? <p className="text-sm text-muted-foreground">No tasks.</p> : (
                            <ul className="divide-y text-sm">
                                {tasks.map((t) => (
                                    <li key={t.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                                        <span className={t.status === "done" ? "text-muted-foreground line-through" : ""}>
                                            {t.title}{t.due_at && <span className="text-muted-foreground"> · due {formatDateTime(t.due_at, timezone)}</span>}
                                            <span className="text-muted-foreground"> · {memberLabel(meta, t.assigned_user_id)}</span>
                                        </span>
                                        {can("crm.activities.manage") && (t.status === "open"
                                            ? <Button size="sm" variant="outline" onClick={() => setTaskStatus(t, "done")}>Mark done</Button>
                                            : <Button size="sm" variant="ghost" onClick={() => setTaskStatus(t, "open")}>Reopen</Button>)}
                                    </li>
                                ))}
                            </ul>
                        )}
                    </TabsContent>
                    <TabsContent value="appointments" className="mt-4">
                        {appointments.length === 0 ? <p className="text-sm text-muted-foreground">Nothing booked.</p> : (
                            <ul className="divide-y text-sm">
                                {appointments.map((a) => (
                                    <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                                        <span>
                                            <span className="font-medium">{formatDateTime(a.starts_at, timezone)}</span> · {humanize(a.kind)} · {staffName(meta, a.staff_id)}
                                            {a.created_via === "agent" && <span className="text-muted-foreground"> · booked by agent</span>}
                                        </span>
                                        <span className="flex items-center gap-2">
                                            <StatusChip tone={appointmentTone(a.status)}>{humanize(a.status)}</StatusChip>
                                            {a.status === "booked" && can("crm.appointments.manage", "crm.activities.manage") && (
                                                <>
                                                    <Button size="sm" variant="outline" onClick={() => setAppointmentStatus(a, "completed")}>Done</Button>
                                                    <Button size="sm" variant="ghost" onClick={() => setAppointmentStatus(a, "no_show")}>No-show</Button>
                                                    {can("crm.appointments.manage") && <Button size="sm" variant="ghost" onClick={() => setAppointmentStatus(a, "cancelled")}>Cancel</Button>}
                                                </>
                                            )}
                                        </span>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </TabsContent>
                    {hasModule(meta, "gym_memberships") && (
                        <TabsContent value="membership" className="mt-4">
                            <MembershipsForContact contact={contact} onChanged={() => setRefresh((r) => r + 1)} />
                        </TabsContent>
                    )}
                </Tabs>
            </div>

            <ConvertToMemberDialog contactId={id} open={converting} onOpenChange={setConverting} onDone={() => setRefresh((n) => n + 1)} />
            <BookAppointmentDialog open={booking} onOpenChange={setBooking} contact={contact} onBooked={() => setRefresh((r) => r + 1)} />
            <TaskDialog open={addingTask} onOpenChange={setAddingTask} contact={contact} onCreated={() => setRefresh((r) => r + 1)} />
            <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
                <AlertDialogContent>
                    <AlertDialogHeader>
                        <AlertDialogTitle>Delete {contact.name || "this record"}?</AlertDialogTitle>
                        <AlertDialogDescription>It leaves your lists and its phone number can be used again. The deletion is recorded in the audit log.</AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                        <AlertDialogCancel>Keep</AlertDialogCancel>
                        <AlertDialogAction onClick={remove}>Delete</AlertDialogAction>
                    </AlertDialogFooter>
                </AlertDialogContent>
            </AlertDialog>
        </div>
    );
}
