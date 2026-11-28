'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';

import {
    createCallPlanApiV1WorkflowCreatePlanPost,
    createWorkflowFromPlanApiV1WorkflowCreateFromPlanPost,
    createWorkflowFromTemplateApiV1WorkflowCreateTemplatePost,
} from '@/client/sdk.gen';
import type { CallPlan } from '@/client/types.gen';
import { AgentDocuments, ConfirmedFacts, FactConflicts, KnowledgeBaseImport, useFactCheck } from '@/components/business/KnowledgeBaseImport';
import { VoicePicker } from '@/components/setup/VoicePicker';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { CallPlanReview } from '@/components/workflow/CallPlanReview';
import { usePermissions } from '@/context/PermissionsContext';
import { AGENT_LANGUAGES, type AgentLanguage } from '@/lib/agentLanguages';
import { detailFromError } from '@/lib/apiError';
import { useAuth } from '@/lib/auth';
import { describeBusiness } from '@/lib/describeBusiness';
import logger from '@/lib/logger';

export default function CreateWorkflowPage() {
    const router = useRouter();
    const { user, getAccessToken } = useAuth();
    const { can, loading: permissionsLoading } = usePermissions();
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [showSuccessModal, setShowSuccessModal] = useState(false);
    const [workflowId, setWorkflowId] = useState<string | null>(null);

    const [callType, setCallType] = useState<'inbound' | 'outbound'>('inbound');
    const [useCase, setUseCase] = useState('');
    const [activityDescription, setActivityDescription] = useState('');
    const [businessName, setBusinessName] = useState('');
    const [language, setLanguage] = useState<AgentLanguage>('hi');
    const [agentGender, setAgentGender] = useState<'female' | 'male'>('female');
    const [voice, setVoice] = useState<string | null>(null);
    const [documentUuids, setDocumentUuids] = useState<string[]>([]);
    const [confirmedFacts, setConfirmedFacts] = useState<string[]>([]);
    const [openingHours, setOpeningHours] = useState('');
    const [faqs, setFaqs] = useState([{ question: '', answer: '' }]);
    const [step, setStep] = useState<'describe' | 'review'>('describe');
    const [plan, setPlan] = useState<CallPlan | null>(null);
    const [planSource, setPlanSource] = useState<'ai' | 'headings'>('headings');
    const [isPlanning, setIsPlanning] = useState(false);

    const handleCreateWorkflow = async () => {
        if (!useCase || !activityDescription) {
            setError('Please fill in all fields');
            return;
        }

        if (!user) {
            setError('You must be logged in to create a workflow');
            return;
        }

        setIsLoading(true);
        setError(null);

        try {
            const accessToken = await getAccessToken();

            // Call the API to create workflow from template
            const response = await createWorkflowFromTemplateApiV1WorkflowCreateTemplatePost({
                body: {
                    call_type: callType,
                    use_case: useCase,
                    activity_description: activityDescription,
                },
                headers: {
                    'Authorization': `Bearer ${accessToken}`,
                },
            });

            if (response.data?.id) {
                setWorkflowId(String(response.data.id));
                setShowSuccessModal(true);
            }
        } catch (err) {
            setError('Failed to create workflow. Please try again.');
            logger.error(`Error creating workflow: ${err}`);
        } finally {
            setIsLoading(false);
        }
    };

    const factCheck = useFactCheck();
    const checkThenPlan = () => {
        if (!businessName.trim() || !activityDescription.trim()) {
            setError('Please fill in the business name and the description');
            return;
        }
        void factCheck.checkThen(
            {
                details: describeBusiness(activityDescription, openingHours, faqs),
                document_uuids: documentUuids,
                confirmed_facts: confirmedFacts,
            },
            (confirmed) => {
                if (confirmed.length > 0) setConfirmedFacts((facts) => [...facts, ...confirmed]);
                void handlePlanAgent();
            },
        );
    };

    const handlePlanAgent = async () => {
        setIsPlanning(true);
        setError(null);
        try {
            const accessToken = await getAccessToken();
            const response = await createCallPlanApiV1WorkflowCreatePlanPost({
                body: {
                    business_name: businessName.trim(),
                    use_case: useCase.trim(),
                    activity_description: describeBusiness(activityDescription, openingHours, faqs),
                    language,
                    agent_gender: agentGender,
                },
                headers: { Authorization: `Bearer ${accessToken}` },
            });
            if (response.error || !response.data) {
                setError(detailFromError(response.error, 'Could not plan the agent. Please try again.'));
                return;
            }
            setPlan(response.data.plan);
            setPlanSource(response.data.source);
            setStep('review');
        } catch (err) {
            setError('Could not plan the agent. Please try again.');
            logger.error(`Error planning agent: ${err}`);
        } finally {
            setIsPlanning(false);
        }
    };

    const handleCreateFromPlan = async () => {
        if (!plan) return;
        setIsLoading(true);
        setError(null);
        try {
            const accessToken = await getAccessToken();
            const response = await createWorkflowFromPlanApiV1WorkflowCreateFromPlanPost({
                body: { plan, voice, document_uuids: documentUuids, confirmed_facts: confirmedFacts },
                headers: { Authorization: `Bearer ${accessToken}` },
            });
            if (response.error || !response.data) {
                setError(detailFromError(response.error, 'Failed to create the agent. Please try again.'));
                return;
            }
            setWorkflowId(String(response.data.id));
            setShowSuccessModal(true);
        } catch (err) {
            setError('Failed to create the agent. Please try again.');
            logger.error(`Error creating agent from plan: ${err}`);
        } finally {
            setIsLoading(false);
        }
    };

    const handleModalContinue = () => {
        if (!workflowId) return;
        router.push(`/workflow/${workflowId}?onboarding=web_call`);
    };

    if (!permissionsLoading && !can("agents.edit")) {
        return (
            <div className="container mx-auto p-6">
                <div className="rounded-xl border border-border/60 bg-card p-8 text-center shadow-sm">
                <h1 className="mb-2 text-3xl font-bold">No agents yet</h1>
                <p className="text-muted-foreground">
                    Your role can view agents but not create them. Ask the team owner, an admin or a developer to build one.
                </p>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen">
            <div className="container mx-auto p-6">
                <div className="mb-6">
                    <h1 className="text-3xl font-bold mb-2">Create Voice Agent</h1>
                    <p className="text-muted-foreground">
                        Tell us about your use case and we&apos;ll create a customized voice agent for you
                    </p>
                </div>

                {step === 'review' && plan ? (
                    <CallPlanReview
                        plan={plan}
                        source={planSource}
                        creating={isLoading}
                        error={error}
                        onChange={setPlan}
                        onBack={() => {
                            setStep('describe');
                            setError(null);
                        }}
                        onCreate={handleCreateFromPlan}
                    />
                ) : (
                <Card>
                    <CardHeader>
                        <CardTitle>Agent Details</CardTitle>
                        <CardDescription>
                            Configure your voice agent settings
                        </CardDescription>
                    </CardHeader>
                    <CardContent className="space-y-6">
                        <div className="space-y-2">
                            <Label htmlFor="call-type">Call Type</Label>
                            <Select value={callType} onValueChange={(value) => setCallType(value as 'inbound' | 'outbound')}>
                                <SelectTrigger id="call-type">
                                    <SelectValue placeholder="Select type" />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="inbound">
                                        Inbound (Users call AI)
                                    </SelectItem>
                                    <SelectItem value="outbound">
                                        Outbound (AI calls users)
                                    </SelectItem>
                                </SelectContent>
                            </Select>
                            <p className="text-sm text-muted-foreground">
                                Choose whether users will call your AI or your AI will call users
                            </p>
                        </div>

                        <div className="space-y-2">
                            <Label htmlFor="use-case">Use Case</Label>
                            <Input
                                id="use-case"
                                placeholder="e.g., Lead Qualification, HR Screening, Customer Support"
                                value={useCase}
                                onChange={(e) => setUseCase(e.target.value)}
                            />
                            <p className="text-sm text-muted-foreground">
                                Describe the primary purpose of your voice agent
                            </p>
                        </div>

                        <div className="space-y-2">
                            <Label htmlFor="activity-description">Activity Description</Label>
                            <Textarea
                                id="activity-description"
                                placeholder="Describe what your voice agent will do. You can paste your whole business document, up to 30,000 characters: prices, offers, rules, FAQs. Headings such as '## Pricing' or '## EMI' help us split it into topics."
                                value={activityDescription}
                                onChange={(e) => setActivityDescription(e.target.value)}
                                className="min-h-[200px]"
                                maxLength={30000}
                            />
                            <p className="text-sm text-muted-foreground">
                                {activityDescription.length.toLocaleString()} / 30,000 characters. The more your agent should know, the more you should write; none of it is cut.
                            </p>
                        </div>

                        {callType === 'inbound' && (
                            <div className="grid gap-4 sm:grid-cols-3">
                                <div className="space-y-2 sm:col-span-3">
                                    <Label htmlFor="business-name">Business name</Label>
                                    <Input
                                        id="business-name"
                                        placeholder="e.g., Mobile Plaza"
                                        value={businessName}
                                        onChange={(e) => setBusinessName(e.target.value)}
                                    />
                                </div>
                                <div className="space-y-2 sm:col-span-1">
                                    <Label htmlFor="plan-language">Language</Label>
                                    <Select value={language} onValueChange={(v) => setLanguage(v as AgentLanguage)}>
                                        <SelectTrigger id="plan-language">
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent>
                                            {AGENT_LANGUAGES.map((l) => (
                                                <SelectItem key={l.value} value={l.value}>{l.label}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                </div>
                                <div className="space-y-2 sm:col-span-2">
                                    <Label htmlFor="plan-gender">Agent sounds like</Label>
                                    <Select
                                        value={agentGender}
                                        onValueChange={(v) => {
                                            setAgentGender(v as 'female' | 'male');
                                            setVoice(null);
                                        }}
                                    >
                                        <SelectTrigger id="plan-gender">
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent>
                                            <SelectItem value="female">A woman</SelectItem>
                                            <SelectItem value="male">A man</SelectItem>
                                        </SelectContent>
                                    </Select>
                                </div>
                                <div className="sm:col-span-3">
                                    <VoicePicker gender={agentGender} value={voice} onChange={setVoice} />
                                </div>
                                <div className="space-y-4 sm:col-span-3">
                                    <KnowledgeBaseImport current={activityDescription} onChange={setActivityDescription} />
                                    <ConfirmedFacts facts={confirmedFacts} onChange={setConfirmedFacts} />
                                    <AgentDocuments value={documentUuids} onChange={setDocumentUuids} />
                                </div>
                                <div className="space-y-2 sm:col-span-3">
                                    <Label htmlFor="plan-hours">Opening hours (optional)</Label>
                                    <Input
                                        id="plan-hours"
                                        placeholder="Mon to Sat 10 am to 8 pm, closed on Sundays"
                                        value={openingHours}
                                        onChange={(e) => setOpeningHours(e.target.value)}
                                    />
                                </div>
                                <div className="space-y-2 sm:col-span-3">
                                    <Label>Questions callers often ask (optional)</Label>
                                    {faqs.map((faq, i) => (
                                        <div key={i} className="grid gap-2 sm:grid-cols-2">
                                            <Input
                                                aria-label={`Question ${i + 1}`}
                                                placeholder="Question"
                                                value={faq.question}
                                                onChange={(e) => setFaqs(faqs.map((f, j) => (j === i ? { ...f, question: e.target.value } : f)))}
                                            />
                                            <Input
                                                aria-label={`Answer ${i + 1}`}
                                                placeholder="Answer"
                                                value={faq.answer}
                                                onChange={(e) => setFaqs(faqs.map((f, j) => (j === i ? { ...f, answer: e.target.value } : f)))}
                                            />
                                        </div>
                                    ))}
                                    <Button type="button" variant="outline" size="sm" onClick={() => setFaqs([...faqs, { question: '', answer: '' }])}>
                                        Add a question
                                    </Button>
                                </div>
                            </div>
                        )}

                        {error && (
                            <p className="text-sm text-red-500">{error}</p>
                        )}

                        <FactConflicts conflicts={factCheck.conflicts} onAnswer={factCheck.answer} />

                        <div className="space-y-3 pt-4">
                            {callType === 'inbound' && (
                                <Button
                                    onClick={checkThenPlan}
                                    disabled={factCheck.checking || isPlanning || isLoading || !businessName.trim() || !activityDescription.trim()}
                                    className="w-full"
                                >
                                    {factCheck.checking ? 'Checking your details...' : isPlanning ? 'Planning your agent...' : 'Plan my agent'}
                                </Button>
                            )}
                            <Button
                                onClick={handleCreateWorkflow}
                                variant={callType === 'inbound' ? 'outline' : 'default'}
                                disabled={isLoading || isPlanning || !useCase || !activityDescription}
                                className="w-full"
                            >
                                {isLoading ? 'Creating...' : callType === 'inbound' ? 'Quick create (simple agent)' : 'Create Agent'}
                            </Button>
                            {callType === 'inbound' && (
                                <p className="text-xs text-muted-foreground">
                                    &quot;Plan my agent&quot; builds a bigger call flow with a step for each topic in your description and lets you review it first. &quot;Quick create&quot; makes a short, simple agent from a few lines.
                                </p>
                            )}
                        </div>
                    </CardContent>
                </Card>
                )}
            </div>

            {/* Loading Overlay */}
            {(isLoading || isPlanning) && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
                    <Card className="mx-6 w-full p-8">
                        <div className="flex flex-col items-center space-y-6">
                            {/* Animated spinner */}
                            <div className="relative">
                                <div className="w-16 h-16 border-4 border-muted rounded-full"></div>
                                <div className="absolute top-0 left-0 w-16 h-16 border-4 border-transparent border-t-primary rounded-full animate-spin"></div>
                            </div>

                            <div className="text-center space-y-2">
                                <h3 className="text-lg font-semibold">
                                    {isPlanning ? 'Planning Your Agent' : 'Creating Your Workflow'}
                                </h3>
                                <p className="text-sm text-muted-foreground max-w-xs">
                                    {isPlanning
                                        ? 'Reading your description and grouping it into topics. This can take up to a minute...'
                                        : 'We\u2019re setting up your voice agent with your specifications. This will just take a moment...'}
                                </p>
                            </div>
                        </div>
                    </Card>
                </div>
            )}

            {/* Success Modal */}
            <Dialog open={showSuccessModal} onOpenChange={setShowSuccessModal}>
                <DialogContent className="sm:max-w-lg">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2">
                            <svg className="w-5 h-5 text-green-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                            </svg>
                            Workflow Created Successfully!
                        </DialogTitle>
                        <DialogDescription asChild>
                            <div className="mt-4 space-y-3">
                                <p>
                                    A voice agent workflow has been generated for your use case, with some artificial data and sample actions.
                                </p>
                                {!plan && (
                                    <p>
                                        The voice bot is pre-set to communicate in English with an American accent.
                                    </p>
                                )}
                                <p>
                                    Next steps would be to test the voice bot in the editor, and then modify it to suit your use case.
                                </p>
                            </div>
                        </DialogDescription>
                    </DialogHeader>
                    <DialogFooter className="mt-6">
                        <Button
                            onClick={handleModalContinue}
                            className="w-full"
                        >
                            Open and Test Agent
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}
