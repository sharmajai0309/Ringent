"use client";

import { CalendarClock, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { listAppointmentsApiV1CrmAppointmentsGet, updateAppointmentApiV1CrmAppointmentsAppointmentIdPatch } from "@/client/sdk.gen";
import type { AppointmentOut, AppointmentPage } from "@/client/types.gen";
import { BookAppointmentDialog } from "@/components/crm/BookAppointmentDialog";
import { NativeSelect } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { appointmentTone, humanize, isoDay, staffName, useCrmMeta } from "@/lib/crm";
import { formatDateTime } from "@/lib/dateTime";

type Status = "booked" | "completed" | "cancelled" | "no_show";

export default function AppointmentsPage() {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const timezone = useOrganizationTimezone();
    const [from, setFrom] = useState(isoDay(new Date(), timezone));
    const [days, setDays] = useState(7);
    const [status, setStatus] = useState<string>("booked");
    const [kind, setKind] = useState("");
    const [staff, setStaff] = useState("");
    const [data, setData] = useState<AppointmentPage | null>(null);
    const [booking, setBooking] = useState(false);

    const load = useCallback(async () => {
        const start = new Date(`${from}T00:00:00`);
        const response = await listAppointmentsApiV1CrmAppointmentsGet({
            query: {
                starts_after: start.toISOString(),
                starts_before: new Date(start.getTime() + days * 86400000).toISOString(),
                status: (status || undefined) as Status | undefined,
                kind: kind || undefined,
                staff_id: staff ? Number(staff) : undefined,
                page_size: 200,
            },
        });
        setData(response.data ?? null);
    }, [from, days, status, kind, staff]);

    useEffect(() => {
        void load();
    }, [load]);

    const change = async (a: AppointmentOut, next: Status) => {
        const response = await updateAppointmentApiV1CrmAppointmentsAppointmentIdPatch({ path: { appointment_id: a.id }, body: { status: next } });
        if (response.error) toast.error(detailFromError(response.error, "Could not update"));
        await load();
    };

    return (
        <div className="space-y-6">
            <PageHeader title="Appointments" description={`Trials, sessions and visits. Times in ${timezone}.`}
                actions={can("crm.appointments.manage") && <Button onClick={() => setBooking(true)}><Plus className="mr-1 h-4 w-4" />Book</Button>} />
            <Card>
                <CardContent className="space-y-4 pt-6">
                    <div className="grid gap-2 sm:grid-cols-2 md:grid-cols-5">
                        <Input aria-label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
                        <NativeSelect aria-label="Range" value={days} onChange={(e) => setDays(Number(e.target.value))}>
                            <option value={1}>1 day</option><option value={7}>7 days</option><option value={30}>30 days</option>
                        </NativeSelect>
                        <NativeSelect aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
                            <option value="">Any status</option>
                            {["booked", "completed", "cancelled", "no_show"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
                        </NativeSelect>
                        <NativeSelect aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)}>
                            <option value="">Any kind</option>
                            {(meta?.appointment_kinds ?? []).map((k) => <option key={k} value={k}>{humanize(k)}</option>)}
                        </NativeSelect>
                        <NativeSelect aria-label="Staff" value={staff} onChange={(e) => setStaff(e.target.value)}>
                            <option value="">Anyone</option>
                            {meta?.staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                        </NativeSelect>
                    </div>
                    {!data ? <div className="h-24 animate-pulse rounded bg-muted" aria-busy /> : data.items.length === 0 ? (
                        <EmptyState icon={CalendarClock} title="Nothing in this range" />
                    ) : (
                        <div className="overflow-x-auto">
                            <Table>
                                <TableHeader>
                                    <TableRow><TableHead>When</TableHead><TableHead>Who</TableHead><TableHead>What</TableHead><TableHead>With</TableHead><TableHead>Status</TableHead><TableHead className="text-right">Outcome</TableHead></TableRow>
                                </TableHeader>
                                <TableBody>
                                    {data.items.map((a) => (
                                        <TableRow key={a.id}>
                                            <TableCell className="whitespace-nowrap font-medium">{formatDateTime(a.starts_at, timezone)}</TableCell>
                                            <TableCell><Link className="hover:underline" href={`/crm/contacts/${a.contact_id}`}>{data.contact_names?.[a.contact_id]}</Link></TableCell>
                                            <TableCell>{humanize(a.kind)}{a.created_via === "agent" && <span className="block text-xs text-muted-foreground">booked by agent</span>}</TableCell>
                                            <TableCell>{staffName(meta, a.staff_id)}</TableCell>
                                            <TableCell><StatusChip tone={appointmentTone(a.status)}>{humanize(a.status)}</StatusChip></TableCell>
                                            <TableCell className="text-right">
                                                {a.status === "booked" && can("crm.appointments.manage", "crm.activities.manage") && (
                                                    <div className="flex justify-end gap-1">
                                                        <Button size="sm" variant="outline" onClick={() => change(a, "completed")}>Done</Button>
                                                        <Button size="sm" variant="ghost" onClick={() => change(a, "no_show")}>No-show</Button>
                                                        {can("crm.appointments.manage") && <Button size="sm" variant="ghost" onClick={() => change(a, "cancelled")}>Cancel</Button>}
                                                    </div>
                                                )}
                                            </TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                    )}
                </CardContent>
            </Card>
            <BookAppointmentDialog open={booking} onOpenChange={setBooking} onBooked={load} />
        </div>
    );
}
