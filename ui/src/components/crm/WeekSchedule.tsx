"use client";

import { ChevronLeft, ChevronRight, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { deleteTimeOffApiV1CrmStaffStaffIdTimeOffTimeOffIdDelete, getScheduleApiV1CrmStaffScheduleGet } from "@/client/sdk.gen";
import type { ScheduleOut } from "@/client/types.gen";
import { WEEKDAYS } from "@/components/crm/StaffPanel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { crmLabel, formatTime, humanize, isoDay, useCrmMeta } from "@/lib/crm";

function mondayOf(date: Date): Date {
    const d = new Date(date);
    d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
    return d;
}

/** One week per staff member: shift windows, leave and bookings, in the business's timezone. */
export function WeekSchedule() {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const [weekStart, setWeekStart] = useState(() => mondayOf(new Date()));
    const [data, setData] = useState<ScheduleOut | null>(null);
    const timezone = data?.timezone ?? "Asia/Kolkata";

    const load = useCallback(async () => {
        const response = await getScheduleApiV1CrmStaffScheduleGet({ query: { week_start: isoDay(weekStart, Intl.DateTimeFormat().resolvedOptions().timeZone) } });
        if (response.error) toast.error(detailFromError(response.error, "Could not load the schedule"));
        setData(response.data ?? null);
    }, [weekStart]);

    useEffect(() => {
        void load();
    }, [load]);

    const days = useMemo(
        () => Array.from({ length: 7 }, (_, i) => new Date(weekStart.getTime() + i * 86400000)),
        [weekStart],
    );
    const dayKey = (value: string) => isoDay(new Date(value), timezone);

    const removeLeave = async (staffId: number, id: number) => {
        const response = await deleteTimeOffApiV1CrmStaffStaffIdTimeOffTimeOffIdDelete({ path: { staff_id: staffId, time_off_id: id } });
        if (response.error) toast.error(detailFromError(response.error, "Could not remove leave"));
        await load();
    };

    const shift = (weeks: number) => setWeekStart((d) => new Date(d.getTime() + weeks * 7 * 86400000));

    return (
        <Card>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
                <div>
                    <CardTitle>Weekly schedule</CardTitle>
                    <CardDescription>Shifts, leave and bookings. Times in {timezone}.</CardDescription>
                </div>
                <div className="flex items-center gap-2">
                    <Button size="icon" variant="outline" aria-label="Previous week" onClick={() => shift(-1)}><ChevronLeft className="h-4 w-4" /></Button>
                    <span className="min-w-36 text-center text-sm font-medium">Week of {weekStart.toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</span>
                    <Button size="icon" variant="outline" aria-label="Next week" onClick={() => shift(1)}><ChevronRight className="h-4 w-4" /></Button>
                </div>
            </CardHeader>
            <CardContent className="overflow-x-auto">
                {!data || data.staff.length === 0 ? (
                    <p className="text-sm text-muted-foreground">Add {crmLabel(meta, "staff_plural").toLowerCase()} and their shifts to see the week.</p>
                ) : (
                    <table className="w-full min-w-[720px] border-collapse text-sm">
                        <thead>
                            <tr>
                                <th scope="col" className="w-40 p-2 text-left font-medium text-muted-foreground">{crmLabel(meta, "staff")}</th>
                                {days.map((d, i) => (
                                    <th key={i} scope="col" className="p-2 text-left font-medium text-muted-foreground">
                                        {WEEKDAYS[i]} <span className="font-normal">{d.getDate()}</span>
                                    </th>
                                ))}
                            </tr>
                        </thead>
                        <tbody>
                            {data.staff.filter((s) => s.active).map((s) => (
                                <tr key={s.id} className="border-t align-top">
                                    <th scope="row" className="p-2 text-left font-medium">{s.name}</th>
                                    {days.map((d, i) => {
                                        const key = isoDay(d, Intl.DateTimeFormat().resolvedOptions().timeZone);
                                        const shifts = data.shifts.filter((x) => x.staff_id === s.id && x.weekday === i);
                                        const leave = data.time_off.filter((t) => t.staff_id === s.id && dayKey(t.starts_at) <= key && key <= dayKey(t.ends_at));
                                        const booked = data.appointments.filter((a) => a.staff_id === s.id && dayKey(a.starts_at) === key && a.status !== "cancelled");
                                        return (
                                            <td key={i} className="space-y-1 p-2">
                                                {shifts.map((x) => (
                                                    <div key={x.id} className="rounded bg-muted px-1.5 py-0.5 text-xs">{x.start_time.slice(0, 5)}–{x.end_time.slice(0, 5)}</div>
                                                ))}
                                                {leave.map((t) => (
                                                    <div key={t.id} className="flex items-center justify-between gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-900 dark:bg-amber-950/60 dark:text-amber-300">
                                                        <span>Leave{t.reason ? `: ${t.reason}` : ""}</span>
                                                        {can("crm.staff.manage") && (
                                                            <button type="button" aria-label="Remove leave" className="cursor-pointer" onClick={() => removeLeave(s.id, t.id)}>
                                                                <Trash2 className="h-3 w-3" />
                                                            </button>
                                                        )}
                                                    </div>
                                                ))}
                                                {booked.map((a) => (
                                                    <div key={a.id} className="rounded border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-xs text-blue-900 dark:border-blue-900 dark:bg-blue-950/50 dark:text-blue-200">
                                                        {formatTime(a.starts_at, timezone)} {humanize(a.kind)} · {data.contact_names?.[a.contact_id] ?? ""}
                                                    </div>
                                                ))}
                                            </td>
                                        );
                                    })}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
            </CardContent>
        </Card>
    );
}
