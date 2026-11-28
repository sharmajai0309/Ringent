"use client";

import Link from "next/link";

import { ActivityFeed } from "@/components/crm/ActivityFeed";
import { StaffPanel } from "@/components/crm/StaffPanel";
import { WeekSchedule } from "@/components/crm/WeekSchedule";
import { TeamSection } from "@/components/TeamSection";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { usePermissions } from "@/context/PermissionsContext";

export default function WorkspacePage() {
    const { can } = usePermissions();
    const crm = can("crm.contacts.view", "crm.leads.view", "crm.appointments.view", "crm.staff.manage");
    return (
        <div className="container mx-auto space-y-6 p-4 md:p-6">
            <PageHeader title="Workspace" description="Your team, who can do what, your staff's shifts and what everyone has been doing." />
            <Tabs defaultValue="team">
                <TabsList className="flex-wrap">
                    <TabsTrigger value="team">Team and roles</TabsTrigger>
                    {crm && <TabsTrigger value="staff">Staff and shifts</TabsTrigger>}
                    {crm && <TabsTrigger value="schedule">Schedule</TabsTrigger>}
                    {crm && <TabsTrigger value="activity">Activity</TabsTrigger>}
                </TabsList>
                <TabsContent value="team" className="mt-4">
                    <Card>
                        <CardHeader>
                            <CardTitle>Team members</CardTitle>
                            <CardDescription>Roles decide what each person may do; the server checks every request.</CardDescription>
                        </CardHeader>
                        <CardContent><TeamSection /></CardContent>
                    </Card>
                </TabsContent>
                {crm && <TabsContent value="staff" className="mt-4"><StaffPanel /></TabsContent>}
                {crm && <TabsContent value="schedule" className="mt-4"><WeekSchedule /></TabsContent>}
                {crm && (
                    <TabsContent value="activity" className="mt-4">
                        <Card>
                            <CardHeader>
                                <CardTitle>Business activity</CardTitle>
                                <CardDescription>
                                    Changes to customers, by people and by the voice agent.
                                    {can("audit.view") && <> Security changes are in <Link className="underline" href="/settings">Settings → Audit log</Link>.</>}
                                </CardDescription>
                            </CardHeader>
                            <CardContent><ActivityFeed /></CardContent>
                        </Card>
                    </TabsContent>
                )}
            </Tabs>
        </div>
    );
}
