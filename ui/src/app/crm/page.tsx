"use client";

import { CalendarClock, ListTodo } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import {
    gymDashboardApiV1CrmGymDashboardGet,
    listAppointmentsApiV1CrmAppointmentsGet,
    listContactsApiV1CrmContactsGet,
    listTasksApiV1CrmTasksGet,
} from "@/client/sdk.gen";
import type { AppointmentPage, GymDashboardOut, TaskPage } from "@/client/types.gen";
import { ActivityFeed } from "@/components/crm/ActivityFeed";
import { StatTile } from "@/components/crm/fields";
import { TemplatePicker } from "@/components/crm/TemplatePicker";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip } from "@/components/ui/status-chip";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { appointmentTone, crmLabel, hasModule, humanize, staffName, useCrmMeta } from "@/lib/crm";
import { formatDateTime } from "@/lib/dateTime";

export default function CrmOverviewPage() {
    const { meta } = useCrmMeta();
    const { can } = usePermissions();
    const timezone = useOrganizationTimezone();
    const gym = hasModule(meta, "gym_memberships") && can("crm.contacts.view");
    const [counts, setCounts] = useState<{ leads?: number; customers?: number } | null>(null);
    const [dash, setDash] = useState<GymDashboardOut | null>(null);
    const [tasks, setTasks] = useState<TaskPage | null>(null);
    const [appointments, setAppointments] = useState<AppointmentPage | null>(null);

    useEffect(() => {
        void (async () => {
            const now = new Date();
            const week = new Date(now.getTime() + 7 * 86400000);
            const [leads, customers, myTasks, upcoming] = await Promise.all([
                can("crm.leads.view") ? listContactsApiV1CrmContactsGet({ query: { lifecycle: "lead", page_size: 1 } }) : null,
                can("crm.contacts.view") ? listContactsApiV1CrmContactsGet({ query: { lifecycle: "customer", page_size: 1 } }) : null,
                listTasksApiV1CrmTasksGet({ query: { status: "open", page_size: 8 } }),
                can("crm.appointments.view")
                    ? listAppointmentsApiV1CrmAppointmentsGet({ query: { starts_after: now.toISOString(), starts_before: week.toISOString(), status: "booked", page_size: 8 } })
                    : null,
            ]);
            setCounts({ leads: leads?.data?.total, customers: customers?.data?.total });
            setTasks(myTasks.data ?? null);
            setAppointments(upcoming?.data ?? null);
        })();
    }, [can]);

    useEffect(() => {
        if (!gym) return;
        void gymDashboardApiV1CrmGymDashboardGet().then((r) => setDash(r.data ?? null));
    }, [gym]);

    const noTemplate = meta && !meta.templates.some((t) => t.installed_version != null);

    return (
        <div className="space-y-6">
            <PageHeader title="Business CRM" description="Customers, enquiries, bookings and follow-ups, kept by your team and your voice agents." />

            {noTemplate && can("crm.settings.manage") && (
                <Card>
                    <CardHeader>
                        <CardTitle>Pick your business type</CardTitle>
                        <CardDescription>It sets up your pipeline, fields and screens. You can change everything afterwards.</CardDescription>
                    </CardHeader>
                    <CardContent><TemplatePicker compact /></CardContent>
                </Card>
            )}

            {gym && dash ? (
                <section aria-label="Numbers" className="grid grid-cols-2 gap-3 md:grid-cols-4">
                    <StatTile label={crmLabel(meta, "contacts")} value={dash.total_members} />
                    <StatTile label="New enquiries (7 days)" value={dash.new_leads_7d} hint={`${dash.open_leads} open in all`} />
                    <StatTile label="Active memberships" value={dash.active_memberships} hint={`${dash.expiring_30d} end within 30 days`} />
                    <StatTile label="Upcoming trials" value={dash.upcoming_trials} hint={`${dash.open_follow_ups} follow-ups open`} />
                </section>
            ) : (
                <section aria-label="Numbers" className="grid grid-cols-2 gap-3 md:grid-cols-4">
                    <StatTile label={crmLabel(meta, "leads")} value={counts?.leads ?? "—"} />
                    <StatTile label={crmLabel(meta, "contacts")} value={counts?.customers ?? "—"} />
                    <StatTile label="Open tasks" value={tasks?.total ?? "—"} />
                    <StatTile label="Booked this week" value={appointments?.total ?? "—"} />
                </section>
            )}

            <div className="grid gap-6 lg:grid-cols-2">
                <Card>
                    <CardHeader className="flex flex-row items-center justify-between">
                        <CardTitle className="text-base">Open tasks</CardTitle>
                        <Link href="/crm/tasks" className="text-sm underline">All tasks</Link>
                    </CardHeader>
                    <CardContent>
                        {tasks && tasks.items.length === 0 ? (
                            <EmptyState icon={ListTodo} title="Nothing to follow up" className="py-6" />
                        ) : (
                            <ul className="divide-y text-sm">
                                {tasks?.items.map((t) => (
                                    <li key={t.id} className="flex items-center justify-between gap-3 py-2">
                                        <span className="min-w-0 truncate">
                                            {t.title}
                                            {t.contact_id != null && <> · <Link className="underline" href={`/crm/contacts/${t.contact_id}`}>{tasks.contact_names?.[t.contact_id]}</Link></>}
                                        </span>
                                        {t.due_at && (
                                            <span className={new Date(t.due_at) < new Date() ? "shrink-0 font-medium text-red-700 dark:text-red-400" : "shrink-0 text-muted-foreground"}>
                                                {formatDateTime(t.due_at, timezone)}
                                            </span>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        )}
                    </CardContent>
                </Card>
                {can("crm.appointments.view") && (
                    <Card>
                        <CardHeader className="flex flex-row items-center justify-between">
                            <CardTitle className="text-base">Next 7 days</CardTitle>
                            <Link href="/crm/appointments" className="text-sm underline">All appointments</Link>
                        </CardHeader>
                        <CardContent>
                            {appointments && appointments.items.length === 0 ? (
                                <EmptyState icon={CalendarClock} title="Nothing booked this week" className="py-6" />
                            ) : (
                                <ul className="divide-y text-sm">
                                    {appointments?.items.map((a) => (
                                        <li key={a.id} className="flex items-center justify-between gap-3 py-2">
                                            <span className="min-w-0 truncate">
                                                <span className="font-medium">{formatDateTime(a.starts_at, timezone)}</span> · {humanize(a.kind)} ·{" "}
                                                <Link className="underline" href={`/crm/contacts/${a.contact_id}`}>{appointments.contact_names?.[a.contact_id]}</Link>
                                                {a.staff_id != null && <span className="text-muted-foreground"> with {staffName(meta, a.staff_id)}</span>}
                                            </span>
                                            <StatusChip tone={appointmentTone(a.status)}>{humanize(a.status)}</StatusChip>
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </CardContent>
                    </Card>
                )}
            </div>

            <Card>
                <CardHeader><CardTitle className="text-base">Recent activity</CardTitle></CardHeader>
                <CardContent><ActivityFeed showFilter={false} /></CardContent>
            </Card>
        </div>
    );
}
