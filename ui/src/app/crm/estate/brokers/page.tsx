"use client";

import { Briefcase } from "lucide-react";
import Link from "next/link";

import { brokersApiV1CrmEstateBrokersGet } from "@/client/sdk.gen";
import { DataTable, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import type { Broker } from "@/lib/estate";

export default function BrokersPage() {
    const { can } = usePermissions();
    const { data, error, loading, reload } = useLoad<Broker[]>(async () => unwrap(await brokersApiV1CrmEstateBrokersGet(), "Could not load brokers") as Broker[], []);
    return (
        <div className="space-y-4">
            <PageHeader title="Brokers" description="Your team, with the properties and open enquiries each one handles." actions={can("crm.staff.manage") ? <Button asChild size="sm" variant="outline"><Link href="/crm/settings">Add brokers and shifts</Link></Button> : undefined} />
            <DataTable<Broker>
                caption="Brokers"
                columns={[
                    { key: "n", header: "Broker", cell: (b) => <div><span className="font-medium">{b.name}</span><span className="block text-xs text-muted-foreground">{b.job_title ?? ""}{b.phone ? ` · ${b.phone}` : ""}</span></div> },
                    { key: "p", header: "Properties", cell: (b) => b.properties },
                    { key: "e", header: "Open enquiries", cell: (b) => b.open_enquiries },
                    { key: "s", header: "Status", cell: (b) => <State value={b.active ? "available" : "withdrawn"} /> },
                ]}
                rows={data}
                loading={loading}
                error={error}
                onRetry={reload}
                rowKey={(b) => b.id}
                empty={{ icon: Briefcase, title: "No brokers yet", description: "Add your brokers and their weekly shifts in setup so site visits can be booked." }}
            />
        </div>
    );
}
