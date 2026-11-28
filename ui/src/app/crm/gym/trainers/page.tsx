"use client";

import { UserRound } from "lucide-react";
import Link from "next/link";

import { trainersApiV1CrmGymTrainersGet } from "@/client/sdk.gen";
import { DataTable, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import type { Trainer } from "@/lib/gym";

export default function TrainersPage() {
    const { can } = usePermissions();
    const { data, error, loading, reload } = useLoad<Trainer[]>(async () => unwrap(await trainersApiV1CrmGymTrainersGet(), "Could not load trainers") as Trainer[], []);
    return (
        <div className="space-y-4">
            <PageHeader
                title="Trainers"
                description="Who is in today, who is on leave, and how many members each trainer looks after."
                actions={can("crm.staff.manage") ? <Button asChild size="sm" variant="outline"><Link href="/crm/settings">Add trainers and shifts</Link></Button> : undefined}
            />
            <DataTable<Trainer>
                caption="Trainers"
                columns={[
                    { key: "n", header: "Trainer", cell: (t) => <div><span className="font-medium">{t.name}</span><span className="block text-xs text-muted-foreground">{t.specialization ?? t.job_title ?? ""}</span></div> },
                    { key: "a", header: "Today", cell: (t) => (!t.active ? <State value="withdrawn" /> : t.on_leave_today ? <State value="absent" /> : t.available_today ? <State value="available" /> : <span className="text-muted-foreground">No shift today</span>) },
                    { key: "s", header: "Shift", cell: (t) => (t.shifts_today.length ? t.shifts_today.map((s) => `${s.start}–${s.end}`).join(", ") : "—"), hideBelow: "md" },
                    { key: "m", header: "Members", cell: (t) => t.assigned_members },
                    { key: "x", header: "Booked today", cell: (t) => `${t.sessions_today} sessions · ${t.appointments_today} appointments`, hideBelow: "lg" },
                ]}
                rows={data}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(t) => t.id}
                empty={{ icon: UserRound, title: "No trainers yet", description: "Add your trainers and their weekly shifts in setup so trial slots and classes can be booked." }}
            />
            <p className="text-xs text-muted-foreground">“On leave” comes from the leave you record in setup; bookings are refused during it.</p>
        </div>
    );
}
