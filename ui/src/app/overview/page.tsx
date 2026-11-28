"use client";

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';

import { WorkflowTesterPanel } from '@/app/workflow/[workflowId]/components/WorkflowTesterPanel';
import { getWorkflowsApiV1WorkflowFetchGet } from '@/client/sdk.gen';
import { WalletCard } from '@/components/billing/WalletCard';
import { AgentHealth } from '@/components/business/AgentHealth';
import { BusinessStats } from '@/components/business/BusinessStats';
import { SetupChecklist } from '@/components/business/SetupChecklist';
import { BusinessMetrics } from '@/components/platform/BusinessMetrics';
import { PreflightCard } from '@/components/platform/PreflightCard';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { PageHeader } from '@/components/ui/page-header';
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet';
import { usePermissions } from '@/context/PermissionsContext';
import { useAuth } from '@/lib/auth';
import { BRAND_DOCS_URL, BRAND_NAME, BRAND_SUPPORT_EMAIL } from '@/lib/brand';

/** A business's home: the wallet, and whether the phone agent is set up yet. */
function BusinessOverview() {
    const { user, loading: authLoading } = useAuth();
    const [agentIds, setAgentIds] = useState<number[] | null>(null);
    const [testOpen, setTestOpen] = useState(false);
    const loaded = useRef(false);
    const agents = agentIds === null ? null : agentIds.length;

    useEffect(() => {
        if (authLoading || !user || loaded.current) return;
        loaded.current = true;
        void (async () => {
            const res = await getWorkflowsApiV1WorkflowFetchGet({ query: { status: 'active' } });
            setAgentIds((res.data ?? []).map((workflow) => workflow.id));
        })();
    }, [authLoading, user]);

    return (
        <div className="container mx-auto p-6">
            <div className="space-y-6">
                <PageHeader
                    title={`Welcome${user?.displayName ? `, ${user.displayName.split(' ')[0]}` : ''}`}
                    description="Your phone agent, your calls and your balance in one place."
                />

                <AgentHealth />

                <WalletCard />

                <SetupChecklist
                    onTestAgent={agentIds?.[0] !== undefined ? () => setTestOpen(true) : undefined}
                    refreshKey={testOpen}
                />

                {agents !== null && agents > 0 && <BusinessStats />}

                {agentIds?.[0] !== undefined && <PreflightCard workflowId={agentIds[0]} refreshKey={testOpen} />}

                {agents !== null && agents > 0 && <BusinessMetrics />}

                <Card>
                    <CardHeader>
                        <CardTitle>Your phone agent</CardTitle>
                        <CardDescription>
                            {agents === null
                                ? 'Checking...'
                                : agents === 0
                                    ? 'Not set up yet. It takes a few minutes: tell us about your business, add your Plivo number and we do the rest.'
                                    : 'Talk to it here in the browser to hear how it answers, see your calls, or change what it says. The "Ready for callers?" list above says whether it can take real calls yet.'}
                        </CardDescription>
                    </CardHeader>
                    <CardContent className="flex flex-wrap gap-3">
                        {agents === 0 ? (
                            <Button asChild><Link href="/setup">Set up my agent</Link></Button>
                        ) : (
                            <>
                                <Button onClick={() => setTestOpen(true)}>Test my agent</Button>
                                <Button asChild variant="outline"><Link href="/agent-settings">Edit my agent</Link></Button>
                                <Button asChild variant="outline"><Link href="/workflow">Open my agent</Link></Button>
                                <Button asChild variant="outline"><Link href="/usage">See my calls</Link></Button>
                            </>
                        )}
                    </CardContent>
                </Card>
            </div>

            {/* The editor's own tester, so the owner can talk to the agent in the browser before anyone dials the number. */}
            {agentIds?.[0] !== undefined && (
                <Sheet open={testOpen} onOpenChange={setTestOpen}>
                    <SheetContent side="right" className="w-full max-w-none p-0 sm:max-w-xl">
                        <SheetTitle className="sr-only">Test your agent</SheetTitle>
                        <WorkflowTesterPanel
                            workflowId={agentIds[0]}
                            disabled={false}
                            disabledReason={null}
                            isVisible={testOpen}
                        />
                    </SheetContent>
                </Sheet>
            )}
        </div>
    );
}

export default function OverviewPage() {
    const { accountType, loading } = usePermissions();
    if (!loading && accountType === 'business') return <BusinessOverview />;
    return <GeneralOverview />;
}

function GeneralOverview() {
    const { user } = useAuth();

    return (
        <div className="container mx-auto p-6">
            <div>
                {/* Welcome Card */}
                <Card className="mb-8">
                    <CardHeader>
                        <CardTitle className="text-3xl">
                            {`Welcome to ${BRAND_NAME}${user?.displayName ? `, ${user.displayName.split(' ')[0]}` : ''}!`}
                        </CardTitle>
                        <CardDescription className="text-lg mt-2">
                            Build AI voice agents that answer, call and talk to your customers.
                        </CardDescription>
                    </CardHeader>
                </Card>

                {/* Quick Actions */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <Card>
                        <CardHeader>
                            <CardTitle>Create and Manage your Voice Agents</CardTitle>
                            <CardDescription>
                                Build powerful AI Voice Agents with our visual editor
                            </CardDescription>
                        </CardHeader>
                        <CardContent>
                            <Button asChild>
                                <Link href="/workflow">
                                    Go to Agents
                                </Link>
                            </Button>
                        </CardContent>
                    </Card>

                    <Card>
                        <CardHeader>
                            <CardTitle>Configure Services</CardTitle>
                            <CardDescription>
                                Set up your AI services like LLM, TTS, and STT providers
                            </CardDescription>
                        </CardHeader>
                        <CardContent>
                            <Button asChild variant="outline">
                                <Link href="/model-configurations">
                                    Configure Models
                                </Link>
                            </Button>
                        </CardContent>
                    </Card>
                </div>

                {/* Resources Section */}
                <Card className="mt-8">
                    <CardHeader>
                        <CardTitle>Resources</CardTitle>
                        <CardDescription>
                            Get help and learn more about Ringent
                        </CardDescription>
                    </CardHeader>
                    <CardContent>
                        <div className="flex flex-wrap gap-4">
                            {BRAND_DOCS_URL && (
                                <Button asChild variant="outline">
                                    <a href={BRAND_DOCS_URL} target="_blank" rel="noopener noreferrer">
                                        Documentation
                                    </a>
                                </Button>
                            )}
                            {BRAND_SUPPORT_EMAIL && (
                                <Button asChild variant="outline">
                                    <a href={`mailto:${BRAND_SUPPORT_EMAIL}`}>Contact Support</a>
                                </Button>
                            )}
                        </div>
                    </CardContent>
                </Card>
            </div>
        </div>
    );
}
