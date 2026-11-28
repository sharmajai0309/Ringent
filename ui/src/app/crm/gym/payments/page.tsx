"use client";

import { IndianRupee } from "lucide-react";
import Link from "next/link";

import { listPaymentsApiV1CrmGymPaymentsGet, outstandingApiV1CrmGymOutstandingGet } from "@/client/sdk.gen";
import { StatTile } from "@/components/crm/fields";
import { DataTable, day, SectionCard, unwrap, useLoad } from "@/components/crm/kit";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { formatMoney, humanize } from "@/lib/crm";
import type { Payment } from "@/lib/gym";

type Owing = { membership_id: number; contact_id: number; name: string | null; phone: string | null; ends_on: string; due: string };

export default function GymPaymentsPage() {
    const { can } = usePermissions();
    const allowed = can("crm.payments.view");
    const owing = useLoad<Owing[]>(async () => (allowed ? (unwrap(await outstandingApiV1CrmGymOutstandingGet(), "Could not load balances") as Owing[]) : []), [allowed]);
    const recent = useLoad<Payment[]>(async () => (allowed ? (unwrap(await listPaymentsApiV1CrmGymPaymentsGet(), "Could not load payments") as Payment[]) : []), [allowed]);
    if (!allowed) return <p className="text-sm text-muted-foreground">Your role cannot see payment details.</p>;
    const total = (owing.data ?? []).reduce((n, o) => n + Number(o.due), 0);
    return (
        <div className="space-y-4">
            <PageHeader title="Payments" description="What members paid the gym and what they still owe. Record a payment from the member's page. This is separate from your Ringent bill." />
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
                <StatTile label="Members with a balance" value={owing.data?.length ?? "—"} />
                <StatTile label="Total outstanding" value={owing.data ? formatMoney(total) : "—"} />
            </div>
            <SectionCard title="Outstanding balances">
                <DataTable<Owing>
                    caption="Outstanding balances"
                    columns={[
                        { key: "n", header: "Member", cell: (o) => <Link className="font-medium hover:underline" href={`/crm/gym/members/${o.contact_id}`}>{o.name}</Link> },
                        { key: "p", header: "Phone", cell: (o) => o.phone ?? "—", hideBelow: "md" },
                        { key: "e", header: "Membership ends", cell: (o) => day(o.ends_on) },
                        { key: "d", header: "Due", cell: (o) => <span className="font-semibold">{formatMoney(o.due)}</span> },
                    ]}
                    rows={owing.data}
                    loading={owing.loading}
                    error={owing.error}
                    onRetry={owing.reload}
                    rowKey={(o) => o.membership_id}
                    empty={{ icon: IndianRupee, title: "Nobody owes anything", description: "Every membership is paid up." }}
                />
            </SectionCard>
            <SectionCard title="Recent payments">
                <DataTable<Payment>
                    caption="Recent payments"
                    columns={[
                        { key: "d", header: "Date", cell: (p) => day(p.paid_on) },
                        { key: "m", header: "Member", cell: (p) => <Link className="hover:underline" href={`/crm/gym/members/${p.contact_id}`}>Open member</Link> },
                        { key: "k", header: "Type", cell: (p) => humanize(p.kind) },
                        { key: "a", header: "Amount", cell: (p) => <span className={p.kind === "refund" ? "text-destructive" : ""}>{p.kind === "refund" ? "−" : ""}{formatMoney(p.amount)}</span> },
                        { key: "h", header: "Method", cell: (p) => humanize(p.method), hideBelow: "md" },
                        { key: "r", header: "Reference", cell: (p) => p.reference ?? "—", hideBelow: "lg" },
                    ]}
                    rows={recent.data}
                    loading={recent.loading}
                    error={recent.error}
                    onRetry={recent.reload}
                    rowKey={(p) => p.id}
                    empty={{ icon: IndianRupee, title: "No payments recorded yet" }}
                />
            </SectionCard>
        </div>
    );
}
