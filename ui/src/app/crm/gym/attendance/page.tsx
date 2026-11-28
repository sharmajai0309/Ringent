"use client";

import { CalendarCheck, LogOut } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { attendanceDayApiV1CrmGymAttendanceDayGet, attendanceSummaryApiV1CrmGymAttendanceSummaryGet, checkInApiV1CrmGymAttendancePost, checkOutApiV1CrmGymAttendanceAttendanceIdCheckOutPost } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { ContactPicker } from "@/components/crm/ContactPicker";
import { Field } from "@/components/crm/fields";
import { BarList, DataTable, SectionCard, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import type { AttendanceVisit } from "@/lib/gym";

const time = (v: string | null) => (v ? new Date(v).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }) : "—");

export default function AttendancePage() {
    const { can } = usePermissions();
    const [dayValue, setDayValue] = useState(() => new Date().toLocaleDateString("en-CA"));
    const [who, setWho] = useState<ContactOut | null>(null);
    const canMark = can("crm.activities.manage");
    const visits = useLoad<{ visits: AttendanceVisit[] }>(async () => unwrap(await attendanceDayApiV1CrmGymAttendanceDayGet({ query: { day: dayValue } }), "Could not load attendance") as { visits: AttendanceVisit[] }, [dayValue]);
    const summary = useLoad<{ days: { day: string; visits: number; members: number }[] }>(async () => unwrap(await attendanceSummaryApiV1CrmGymAttendanceSummaryGet({ query: {} }), "Could not load the summary") as never, []);

    const checkIn = async () => {
        if (!who) return;
        const r = await checkInApiV1CrmGymAttendancePost({ body: { contact_id: who.id } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not check in"));
        toast.success(`${who.name ?? "Member"} checked in`);
        setWho(null);
        await Promise.all([visits.reload(), summary.reload()]);
    };
    const checkOut = async (id: number) => {
        const r = await checkOutApiV1CrmGymAttendanceAttendanceIdCheckOutPost({ path: { attendance_id: id } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not check out"));
        await visits.reload();
    };

    return (
        <div className="space-y-4">
            <PageHeader title="Attendance" description="Check members in at the desk. No agent or app is needed." />
            {canMark && (
                <div className="flex flex-col gap-2 rounded-lg border bg-card p-3 sm:flex-row sm:items-end">
                    <Field label="Check a member in" htmlFor="ci" className="flex-1"><ContactPicker id="ci" value={who} onChange={setWho} /></Field>
                    <Button onClick={() => void checkIn()} disabled={!who}><CalendarCheck className="h-4 w-4" /> Check in</Button>
                </div>
            )}
            <div className="grid gap-4 lg:grid-cols-3">
                <div className="lg:col-span-2">
                    <SectionCard title="Check-ins" actions={<Input aria-label="Day" type="date" className="w-44" value={dayValue} max={new Date().toLocaleDateString("en-CA")} onChange={(e) => setDayValue(e.target.value)} />}>
                        <DataTable<AttendanceVisit>
                            caption="Check-ins"
                            columns={[
                                { key: "n", header: "Member", cell: (v) => <div><Link className="font-medium hover:underline" href={`/crm/gym/members/${v.contact_id}`}>{v.name}</Link><span className="block text-xs text-muted-foreground">{v.member_code ?? ""}</span></div> },
                                { key: "i", header: "In", cell: (v) => time(v.checked_in_at) },
                                { key: "o", header: "Out", cell: (v) => time(v.checked_out_at) },
                                ...(canMark ? [{ key: "x", header: <span className="sr-only">Actions</span>, cell: (v: AttendanceVisit) => (v.checked_out_at ? null : <Button size="sm" variant="outline" onClick={() => void checkOut(v.id)}><LogOut className="h-3.5 w-3.5" /> Check out</Button>) }] : []),
                            ]}
                            rows={visits.data?.visits}
                            loading={visits.loading}
                            error={visits.error}
                            onRetry={visits.reload}
                            rowKey={(v) => v.id}
                            empty={{ icon: CalendarCheck, title: "Nobody checked in on this day" }}
                        />
                    </SectionCard>
                </div>
                <BarList title="Members per day, last 14 days" rows={(summary.data?.days ?? []).map((d) => ({ label: d.day.slice(5), value: d.members }))} empty="No check-ins yet." />
            </div>
        </div>
    );
}
