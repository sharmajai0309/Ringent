"use client";

import { CalendarOff, Plus, UserRound } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
    addTimeOffApiV1CrmStaffStaffIdTimeOffPost,
    createStaffApiV1CrmStaffPost,
    getScheduleApiV1CrmStaffScheduleGet,
    setShiftsApiV1CrmStaffStaffIdShiftsPut,
    updateStaffApiV1CrmStaffStaffIdPatch,
} from "@/client/sdk.gen";
import type { ShiftOut, StaffOut } from "@/client/types.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { StatusChip } from "@/components/ui/status-chip";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { crmLabel, isoDay, memberLabel, useCrmMeta } from "@/lib/crm";

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

type ShiftRow = { weekday: number; start_time: string; end_time: string };
const hhmm = (t: string) => t.slice(0, 5);

/** The business's own people: profiles, weekly shifts and leave. A staff member needs no login. */
export function StaffPanel() {
    const { meta, reload } = useCrmMeta();
    const { can } = usePermissions();
    const canManage = can("crm.staff.manage");
    const timezone = useOrganizationTimezone();
    const [shifts, setShifts] = useState<ShiftOut[]>([]);
    const [editing, setEditing] = useState<StaffOut | "new" | null>(null);
    const [shiftsFor, setShiftsFor] = useState<StaffOut | null>(null);
    const [leaveFor, setLeaveFor] = useState<StaffOut | null>(null);

    const loadShifts = useCallback(async () => {
        const monday = new Date();
        monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
        const response = await getScheduleApiV1CrmStaffScheduleGet({ query: { week_start: isoDay(monday, timezone) } });
        setShifts(response.data?.shifts ?? []);
    }, [timezone]);

    useEffect(() => {
        void loadShifts();
    }, [loadShifts]);

    const staff = meta?.staff ?? [];
    const label = crmLabel(meta, "staff");

    return (
        <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-4">
                <div>
                    <CardTitle>{crmLabel(meta, "staff_plural")}</CardTitle>
                    <CardDescription>Shifts say when someone works. Bookings check them, plus leave and other bookings.</CardDescription>
                </div>
                {canManage && (
                    <Button onClick={() => setEditing("new")}><Plus className="mr-1 h-4 w-4" /> Add {label.toLowerCase()}</Button>
                )}
            </CardHeader>
            <CardContent>
                {staff.length === 0 ? (
                    <EmptyState icon={UserRound} title={`No ${crmLabel(meta, "staff_plural").toLowerCase()} yet`}
                        description="Add the people customers book with. They don't need to sign in." />
                ) : (
                    <ul className="divide-y">
                        {staff.map((s) => {
                            const mine = shifts.filter((x) => x.staff_id === s.id).sort((a, b) => a.weekday - b.weekday || a.start_time.localeCompare(b.start_time));
                            return (
                                <li key={s.id} className="flex flex-col gap-3 py-3 md:flex-row md:items-center md:justify-between">
                                    <div className="min-w-0">
                                        <p className="font-medium">
                                            {s.name}{" "}
                                            {!s.active && <StatusChip tone="neutral">Inactive</StatusChip>}
                                        </p>
                                        <p className="text-sm text-muted-foreground">
                                            {[s.job_title, s.user_id ? `signs in as ${memberLabel(meta, s.user_id)}` : "no login"].filter(Boolean).join(" · ")}
                                        </p>
                                        {s.responsibilities && <p className="text-sm">{s.responsibilities}</p>}
                                        <p className="mt-1 text-xs text-muted-foreground">
                                            {mine.length ? mine.map((x) => `${WEEKDAYS[x.weekday]} ${hhmm(x.start_time)}–${hhmm(x.end_time)}`).join(", ") : "No shifts set"}
                                        </p>
                                    </div>
                                    {canManage && (
                                        <div className="flex flex-wrap gap-2">
                                            <Button size="sm" variant="outline" onClick={() => setShiftsFor(s)}>Shifts</Button>
                                            <Button size="sm" variant="outline" onClick={() => setLeaveFor(s)}><CalendarOff className="mr-1 h-4 w-4" />Leave</Button>
                                            <Button size="sm" variant="ghost" onClick={() => setEditing(s)}>Edit</Button>
                                        </div>
                                    )}
                                </li>
                            );
                        })}
                    </ul>
                )}
            </CardContent>
            {editing && <StaffDialog staff={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={reload} />}
            {shiftsFor && (
                <ShiftsDialog staff={shiftsFor} initial={shifts.filter((x) => x.staff_id === shiftsFor.id)}
                    onClose={() => setShiftsFor(null)} onSaved={loadShifts} />
            )}
            {leaveFor && <LeaveDialog staff={leaveFor} onClose={() => setLeaveFor(null)} />}
        </Card>
    );
}

function StaffDialog({ staff, onClose, onSaved }: { staff: StaffOut | null; onClose: () => void; onSaved: () => Promise<void> }) {
    const { meta } = useCrmMeta();
    const [form, setForm] = useState({
        name: staff?.name ?? "", job_title: staff?.job_title ?? "", responsibilities: staff?.responsibilities ?? "",
        phone: staff?.phone ?? "", email: staff?.email ?? "", user_id: staff?.user_id ? String(staff.user_id) : "",
        active: staff?.active ?? true,
    });
    const [saving, setSaving] = useState(false);
    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        const body = {
            name: form.name, job_title: form.job_title || null, responsibilities: form.responsibilities || null,
            phone: form.phone || null, email: form.email || null, user_id: form.user_id ? Number(form.user_id) : null,
            active: form.active,
        };
        const response = staff
            ? await updateStaffApiV1CrmStaffStaffIdPatch({ path: { staff_id: staff.id }, body })
            : await createStaffApiV1CrmStaffPost({ body });
        setSaving(false);
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not save"));
            return;
        }
        await onSaved();
        onClose();
    };
    return (
        <Dialog open onOpenChange={(o) => !o && onClose()}>
            <DialogContent className="sm:max-w-lg">
                <form onSubmit={save} className="space-y-4">
                    <DialogHeader><DialogTitle>{staff ? `Edit ${staff.name}` : `Add ${crmLabel(meta, "staff").toLowerCase()}`}</DialogTitle></DialogHeader>
                    <div className="grid gap-3 sm:grid-cols-2">
                        <Field label="Name" htmlFor="s-name"><Input id="s-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required maxLength={120} /></Field>
                        <Field label="Job title" htmlFor="s-title"><Input id="s-title" value={form.job_title} onChange={(e) => setForm({ ...form, job_title: e.target.value })} maxLength={120} /></Field>
                        <Field label="Responsibilities" htmlFor="s-resp" className="sm:col-span-2"><Input id="s-resp" value={form.responsibilities} onChange={(e) => setForm({ ...form, responsibilities: e.target.value })} maxLength={500} /></Field>
                        <Field label="Phone" htmlFor="s-phone"><Input id="s-phone" type="tel" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field>
                        <Field label="Email" htmlFor="s-email"><Input id="s-email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
                        <Field label="Signs in as" htmlFor="s-user" hint="Link a team member so they see their own sessions." className="sm:col-span-2">
                            <NativeSelect id="s-user" value={form.user_id} onChange={(e) => setForm({ ...form, user_id: e.target.value })}>
                                <option value="">No login</option>
                                {meta?.members.map((m) => <option key={m.id} value={m.id}>{memberLabel(meta, m.id)}</option>)}
                            </NativeSelect>
                        </Field>
                        <label className="flex items-center gap-2 text-sm sm:col-span-2">
                            <input type="checkbox" checked={form.active} onChange={(e) => setForm({ ...form, active: e.target.checked })} className="h-4 w-4" />
                            Active (can be booked)
                        </label>
                    </div>
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
                        <Button type="submit" disabled={saving || !form.name.trim()}>{saving ? "Saving…" : "Save"}</Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}

function ShiftsDialog({ staff, initial, onClose, onSaved }: { staff: StaffOut; initial: ShiftOut[]; onClose: () => void; onSaved: () => Promise<void> }) {
    const [rows, setRows] = useState<ShiftRow[]>(
        initial.map((s) => ({ weekday: s.weekday, start_time: hhmm(s.start_time), end_time: hhmm(s.end_time) })),
    );
    const [saving, setSaving] = useState(false);
    const update = (i: number, patch: Partial<ShiftRow>) => setRows((r) => r.map((row, j) => (i === j ? { ...row, ...patch } : row)));
    const save = async () => {
        setSaving(true);
        const response = await setShiftsApiV1CrmStaffStaffIdShiftsPut({ path: { staff_id: staff.id }, body: rows });
        setSaving(false);
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not save shifts"));
            return;
        }
        toast.success("Shifts saved");
        await onSaved();
        onClose();
    };
    const copyToWeekdays = () => {
        const first = rows[0];
        if (!first) return;
        setRows([0, 1, 2, 3, 4, 5].map((weekday) => ({ ...first, weekday })));
    };
    return (
        <Dialog open onOpenChange={(o) => !o && onClose()}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>{staff.name}&apos;s weekly shifts</DialogTitle>
                    <DialogDescription>Same day shifts may not overlap. A shift ends the day it starts.</DialogDescription>
                </DialogHeader>
                <div className="space-y-2">
                    {rows.map((row, i) => (
                        <div key={i} className="flex flex-wrap items-center gap-2">
                            <NativeSelect aria-label="Day" className="w-24" value={row.weekday} onChange={(e) => update(i, { weekday: Number(e.target.value) })}>
                                {WEEKDAYS.map((d, n) => <option key={d} value={n}>{d}</option>)}
                            </NativeSelect>
                            <Input aria-label="Starts" type="time" className="w-32" value={row.start_time} onChange={(e) => update(i, { start_time: e.target.value })} />
                            <span aria-hidden>–</span>
                            <Input aria-label="Ends" type="time" className="w-32" value={row.end_time} onChange={(e) => update(i, { end_time: e.target.value })} />
                            <Button type="button" size="sm" variant="ghost" onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>Remove</Button>
                        </div>
                    ))}
                    <div className="flex flex-wrap gap-2 pt-2">
                        <Button type="button" variant="outline" size="sm" onClick={() => setRows((r) => [...r, { weekday: 0, start_time: "09:00", end_time: "17:00" }])}>Add shift</Button>
                        {rows.length > 0 && <Button type="button" variant="ghost" size="sm" onClick={copyToWeekdays}>Copy first to Mon–Sat</Button>}
                    </div>
                </div>
                <DialogFooter>
                    <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
                    <Button type="button" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save shifts"}</Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

function LeaveDialog({ staff, onClose }: { staff: StaffOut; onClose: () => void }) {
    const [starts, setStarts] = useState("");
    const [ends, setEnds] = useState("");
    const [reason, setReason] = useState("");
    const [saving, setSaving] = useState(false);
    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        const response = await addTimeOffApiV1CrmStaffStaffIdTimeOffPost({
            path: { staff_id: staff.id },
            body: { starts_at: new Date(starts).toISOString(), ends_at: new Date(ends).toISOString(), reason: reason || null },
        });
        setSaving(false);
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not save leave"));
            return;
        }
        toast.success("Leave saved. It shows in the weekly schedule.");
        onClose();
    };
    return (
        <Dialog open onOpenChange={(o) => !o && onClose()}>
            <DialogContent className="sm:max-w-md">
                <form onSubmit={save} className="space-y-4">
                    <DialogHeader><DialogTitle>Leave for {staff.name}</DialogTitle></DialogHeader>
                    <Field label="From" htmlFor="l-from"><Input id="l-from" type="datetime-local" value={starts} onChange={(e) => setStarts(e.target.value)} required /></Field>
                    <Field label="Until" htmlFor="l-to"><Input id="l-to" type="datetime-local" value={ends} onChange={(e) => setEnds(e.target.value)} required /></Field>
                    <Field label="Reason (optional)" htmlFor="l-why"><Input id="l-why" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200} /></Field>
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
                        <Button type="submit" disabled={saving || !starts || !ends}>{saving ? "Saving…" : "Save leave"}</Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}
