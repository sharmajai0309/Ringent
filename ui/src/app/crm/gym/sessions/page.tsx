"use client";

import { Plus, Users } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { bookSessionApiV1CrmGymSessionsSessionIdBookingsPost, createSessionApiV1CrmGymSessionsPost, listSessionsApiV1CrmGymSessionsGet, markBookingApiV1CrmGymBookingsBookingIdPatch, sessionBookingsApiV1CrmGymSessionsSessionIdBookingsGet, updateSessionApiV1CrmGymSessionsSessionIdPatch } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { ContactPicker } from "@/components/crm/ContactPicker";
import { Field, NativeSelect } from "@/components/crm/fields";
import { DataTable, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { humanize, useCrmMeta } from "@/lib/crm";
import type { Booking, GymSession } from "@/lib/gym";

const KINDS = [["group_class", "Group class"], ["personal_training", "Personal training"], ["trial", "Trial session"]] as const;
const when = (v: string) => new Date(v).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

function Bookings({ session, onClose, onChanged }: { session: GymSession; onClose: () => void; onChanged: () => void }) {
    const { can } = usePermissions();
    const [who, setWho] = useState<ContactOut | null>(null);
    const { data, reload } = useLoad<Booking[]>(async () => unwrap(await sessionBookingsApiV1CrmGymSessionsSessionIdBookingsGet({ path: { session_id: session.id } }), "Could not load bookings") as Booking[], [session.id]);
    const canManage = can("crm.appointments.manage"), canMark = can("crm.activities.manage");
    const book = async () => {
        if (!who) return;
        const r = await bookSessionApiV1CrmGymSessionsSessionIdBookingsPost({ path: { session_id: session.id }, body: { contact_id: who.id } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not book"));
        toast.success("Booked");
        setWho(null);
        await reload();
        onChanged();
    };
    const mark = async (id: number, status: "attended" | "absent" | "cancelled") => {
        const r = await markBookingApiV1CrmGymBookingsBookingIdPatch({ path: { booking_id: id }, body: { status } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not update"));
        await reload();
        onChanged();
    };
    return (
        <Dialog open onOpenChange={(v) => !v && onClose()}>
            <DialogContent className="max-w-xl">
                <DialogHeader><DialogTitle>{session.title}</DialogTitle><DialogDescription>{when(session.starts_at)} · {session.booked}/{session.capacity} places taken{session.trainer ? ` · ${session.trainer}` : ""}</DialogDescription></DialogHeader>
                {canManage && session.status === "scheduled" && (
                    <div className="flex items-end gap-2"><Field label="Add a member" htmlFor="bk" className="flex-1"><ContactPicker id="bk" value={who} onChange={setWho} /></Field><Button onClick={() => void book()} disabled={!who}>Book</Button></div>
                )}
                <ul className="divide-y text-sm">
                    {(data ?? []).length === 0 && <li className="py-3 text-muted-foreground">Nobody booked yet.</li>}
                    {(data ?? []).map((b) => (
                        <li key={b.id} className="flex items-center justify-between gap-2 py-2">
                            <span>{b.name}</span>
                            <span className="flex items-center gap-1"><State value={b.status} />
                                {canMark && b.status === "booked" && <><Button size="sm" variant="outline" onClick={() => void mark(b.id, "attended")}>Came</Button><Button size="sm" variant="outline" onClick={() => void mark(b.id, "absent")}>Missed</Button><Button size="sm" variant="ghost" onClick={() => void mark(b.id, "cancelled")}>Cancel</Button></>}
                            </span>
                        </li>
                    ))}
                </ul>
                <p className="text-xs text-muted-foreground">Missing a session is recorded as an absence. It does not freeze or extend the membership.</p>
            </DialogContent>
        </Dialog>
    );
}

export default function SessionsPage() {
    const { can } = usePermissions();
    const { meta } = useCrmMeta();
    const [kind, setKind] = useState("");
    const [open, setOpen] = useState<GymSession | null>(null);
    const [creating, setCreating] = useState(false);
    const [f, setF] = useState({ kind: "group_class", title: "", staff_id: "", starts_at: "", ends_at: "", capacity: "10", location: "" });
    const [problem, setProblem] = useState<string | null>(null);
    const { data, error, loading, reload } = useLoad<GymSession[]>(async () => unwrap(await listSessionsApiV1CrmGymSessionsGet({ query: { kind: (kind || undefined) as never } }), "Could not load sessions") as GymSession[], [kind]);
    const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((s) => ({ ...s, [k]: e.target.value }));
    const canManage = can("crm.appointments.manage");

    const create = async (e: React.FormEvent) => {
        e.preventDefault();
        const r = await createSessionApiV1CrmGymSessionsPost({ body: { kind: f.kind as never, title: f.title.trim(), staff_id: f.staff_id ? Number(f.staff_id) : null, starts_at: new Date(f.starts_at).toISOString(), ends_at: new Date(f.ends_at).toISOString(), capacity: f.kind === "personal_training" ? 1 : Number(f.capacity), location: f.location || null } });
        if (r.error) return setProblem(detailFromError(r.error, "Could not create the session"));
        toast.success("Session created");
        setCreating(false);
        setProblem(null);
        await reload();
    };
    const cancel = async (s: GymSession) => {
        const r = await updateSessionApiV1CrmGymSessionsSessionIdPatch({ path: { session_id: s.id }, body: { status: "cancelled" } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not cancel"));
        toast.success("Session cancelled");
        await reload();
    };

    return (
        <div className="space-y-4">
            <PageHeader title="Classes and sessions" description="Group classes, personal training and trial sessions for the coming week. A trainer can't run two at once." actions={canManage ? <Button size="sm" onClick={() => setCreating(true)}><Plus className="h-4 w-4" /> New session</Button> : undefined} />
            <NativeSelect aria-label="Type" className="w-56" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All types</option>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</NativeSelect>
            <DataTable<GymSession>
                caption="Sessions this week"
                columns={[
                    { key: "t", header: "When", cell: (s) => when(s.starts_at) },
                    { key: "n", header: "Session", cell: (s) => <div><span className="font-medium">{s.title}</span><span className="block text-xs text-muted-foreground">{humanize(s.kind)}{s.location ? ` · ${s.location}` : ""}</span></div> },
                    { key: "r", header: "Trainer", cell: (s) => s.trainer ?? "—", hideBelow: "md" },
                    { key: "c", header: "Places", cell: (s) => `${s.booked}/${s.capacity}` },
                    { key: "s", header: "Status", cell: (s) => <State value={s.status} /> },
                    { key: "x", header: <span className="sr-only">Actions</span>, cell: (s) => <div className="flex justify-end gap-1"><Button size="sm" variant="outline" onClick={() => setOpen(s)}>Bookings</Button>{canManage && s.status === "scheduled" && <Button size="sm" variant="ghost" onClick={() => void cancel(s)}>Cancel</Button>}</div> },
                ]}
                rows={data}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(s) => s.id}
                empty={{ icon: Users, title: "Nothing scheduled this week", description: "Create a class or a session and members can be booked into it.", action: canManage ? <Button onClick={() => setCreating(true)}>New session</Button> : undefined }}
            />
            {open && <Bookings session={open} onClose={() => setOpen(null)} onChanged={reload} />}
            <Dialog open={creating} onOpenChange={(v) => { setCreating(v); if (!v) setProblem(null); }}>
                <DialogContent>
                    <DialogHeader><DialogTitle>New session</DialogTitle><DialogDescription>Times are in your business time zone.</DialogDescription></DialogHeader>
                    <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
                        <Field label="Type" htmlFor="s-kind"><NativeSelect id="s-kind" value={f.kind} onChange={set("kind")}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</NativeSelect></Field>
                        <Field label="Title" htmlFor="s-title"><Input id="s-title" required value={f.title} onChange={set("title")} maxLength={160} /></Field>
                        <Field label="Starts" htmlFor="s-start"><Input id="s-start" type="datetime-local" required value={f.starts_at} onChange={set("starts_at")} /></Field>
                        <Field label="Ends" htmlFor="s-end"><Input id="s-end" type="datetime-local" required value={f.ends_at} min={f.starts_at} onChange={set("ends_at")} /></Field>
                        <Field label="Trainer" htmlFor="s-staff"><NativeSelect id="s-staff" value={f.staff_id} onChange={set("staff_id")}><option value="">Not assigned</option>{meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</NativeSelect></Field>
                        <Field label="Places" htmlFor="s-cap"><Input id="s-cap" type="number" min={1} max={500} disabled={f.kind === "personal_training"} value={f.kind === "personal_training" ? "1" : f.capacity} onChange={set("capacity")} /></Field>
                        <Field label="Room or location" htmlFor="s-loc" className="sm:col-span-2"><Input id="s-loc" value={f.location} onChange={set("location")} maxLength={160} /></Field>
                        {problem && <p role="alert" className="text-sm text-destructive sm:col-span-2">{problem}</p>}
                        <DialogFooter className="sm:col-span-2"><Button type="button" variant="outline" onClick={() => setCreating(false)}>Close</Button><Button type="submit">Create session</Button></DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
        </div>
    );
}
