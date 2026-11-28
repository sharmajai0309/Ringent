"use client";

import { useState } from "react";

import { Field, NativeSelect } from "@/components/crm/fields";
import { MembershipsTable } from "@/components/crm/GymMemberships";
import { FilterBar } from "@/components/crm/kit";
import { PageHeader } from "@/components/ui/page-header";

type View = "all" | "expiring" | "expired" | "cancelled";

export default function MembershipsPage() {
    const [view, setView] = useState<View>("expiring");
    const query = view === "expiring" ? { expiring_within_days: 30 } : view === "expired" ? { expired: true } : view === "cancelled" ? { status: "cancelled" as const } : {};
    return (
        <div className="space-y-4">
            <PageHeader title="Memberships" description="Every membership sold. Open a member to renew, freeze, extend or cancel one." />
            <FilterBar>
                <Field label="Show" htmlFor="mv">
                    <NativeSelect id="mv" value={view} onChange={(e) => setView(e.target.value as View)}>
                        <option value="expiring">Ending in the next 30 days</option>
                        <option value="expired">Expired</option>
                        <option value="cancelled">Cancelled</option>
                        <option value="all">All</option>
                    </NativeSelect>
                </Field>
            </FilterBar>
            <MembershipsTable key={view} query={query} />
        </div>
    );
}
