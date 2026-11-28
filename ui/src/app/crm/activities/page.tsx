"use client";

import { ActivityFeed } from "@/components/crm/ActivityFeed";
import { Card, CardContent } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";

export default function ActivitiesPage() {
    return (
        <div className="space-y-6">
            <PageHeader title="Activity" description="Every change to your customers, by people and by the voice agent." />
            <Card><CardContent className="pt-6"><ActivityFeed /></CardContent></Card>
        </div>
    );
}
