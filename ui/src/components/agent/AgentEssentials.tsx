"use client";

import { Loader2, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import {
    getAgentEssentialsApiV1OnboardingAgentEssentialsWorkflowIdGet,
    putAgentEssentialsApiV1OnboardingAgentEssentialsWorkflowIdPut,
} from "@/client/sdk.gen";
import type { AgentEssentialsOut } from "@/client/types.gen";
import { AgentDocuments, ConfirmedFacts, FactConflicts, KnowledgeLimitNotice, useFactCheck } from "@/components/business/KnowledgeBaseImport";
import { VoicePicker } from "@/components/setup/VoicePicker";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { AGENT_LANGUAGES, type AgentLanguage } from "@/lib/agentLanguages";
import { detailFromError } from "@/lib/apiError";

const KEEP = "keep";
const CALL_MINUTES = [2, 3, 5, 10, 15, 20];

/**
 * The Quick setup choices for any agent. Saved as a draft, so nothing else in the
 * agent changes; it goes live with Publish like every other edit here.
 */
export function AgentEssentials({ workflowId, onSaved }: { workflowId: number; onSaved: () => void }) {
    const [loaded, setLoaded] = useState<AgentEssentialsOut | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [saving, setSaving] = useState(false);

    const [language, setLanguage] = useState<string>(KEEP);
    const [gender, setGender] = useState<"female" | "male">("female");
    const [voice, setVoice] = useState<string | null>(null);
    const [replySpeed, setReplySpeed] = useState<string>(KEEP);
    const [callMinutes, setCallMinutes] = useState<string>(KEEP);
    const [documents, setDocuments] = useState<string[]>([]);
    const [confirmedFacts, setConfirmedFacts] = useState<string[]>([]);
    const [ownerEmail, setOwnerEmail] = useState("");
    const [ownerPhone, setOwnerPhone] = useState("");
    const [calApiKey, setCalApiKey] = useState("");
    const [calEventType, setCalEventType] = useState("");
    const [calculator, setCalculator] = useState(false);
    const factCheck = useFactCheck();

    useEffect(() => {
        void getAgentEssentialsApiV1OnboardingAgentEssentialsWorkflowIdGet({
            path: { workflow_id: workflowId },
        }).then((res) => {
            if (res.error || !res.data) {
                setError(detailFromError(res.error, "Couldn't load these settings."));
                return;
            }
            const d = res.data;
            setLoaded(d);
            setLanguage(d.language ?? KEEP);
            setGender(d.agent_gender ?? "female");
            setVoice(d.voice ?? null);
            setReplySpeed(d.reply_speed ?? KEEP);
            setCallMinutes(d.max_call_minutes ? String(d.max_call_minutes) : KEEP);
            setDocuments(d.document_uuids ?? []);
            setConfirmedFacts(d.confirmed_facts ?? []);
            setOwnerEmail(d.owner_email ?? "");
            setOwnerPhone(d.owner_phone ?? "");
            setCalculator(d.calculator ?? false);
        });
    }, [workflowId]);

    const save = async (removeCalendar = false, facts: string[] = confirmedFacts) => {
        setSaving(true);
        try {
            const res = await putAgentEssentialsApiV1OnboardingAgentEssentialsWorkflowIdPut({
                path: { workflow_id: workflowId },
                body: {
                    language: language === KEEP ? null : (language as AgentLanguage),
                    agent_gender: gender,
                    voice,
                    reply_speed: replySpeed === KEEP ? null : (replySpeed as "fast" | "normal" | "patient"),
                    max_call_minutes: callMinutes === KEEP ? null : Number(callMinutes),
                    document_uuids: documents,
                    confirmed_facts: facts,
                    owner_email: ownerEmail.trim(),
                    owner_phone: ownerPhone.trim(),
                    calculator,
                    calendar:
                        calApiKey.trim() && calEventType
                            ? { api_key: calApiKey.trim(), event_type_id: Number(calEventType) }
                            : null,
                    remove_calendar: removeCalendar,
                },
            });
            if (res.error) {
                toast.error(detailFromError(res.error, "Couldn't save."));
                return;
            }
            toast.success("Saved as a draft. Publish the agent to use it on calls.");
            onSaved();
        } finally {
            setSaving(false);
        }
    };

    const header = (
        <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="h-4 w-4" />
                Agent essentials
            </CardTitle>
            <CardDescription>The same choices as Quick setup. The rest of your agent stays as it is.</CardDescription>
        </CardHeader>
    );

    if (error) {
        return (
            <Card id="essentials">
                {header}
                <CardContent><p role="alert" className="text-sm text-destructive">{error}</p></CardContent>
            </Card>
        );
    }
    if (!loaded) {
        return (
            <Card id="essentials">
                {header}
                <CardContent><Loader2 className="h-4 w-4 animate-spin" aria-label="Loading" /></CardContent>
            </Card>
        );
    }
    if (loaded.generated) {
        return (
            <Card id="essentials">
                {header}
                <CardContent className="text-sm">
                    This agent was made with Quick setup.{" "}
                    <Link href="/agent-settings" className="underline">Change these on its Edit agent page</Link>.
                </CardContent>
            </Card>
        );
    }

    return (
        <Card id="essentials">
            {header}
            <CardContent className="space-y-5">
                {loaded.managed ? (
                    <>
                        <div className="grid gap-4 sm:grid-cols-2">
                            <div className="space-y-2">
                                <Label htmlFor="ess-language">Language it speaks and listens in</Label>
                                <Select value={language} onValueChange={setLanguage}>
                                    <SelectTrigger id="ess-language" className="w-full"><SelectValue /></SelectTrigger>
                                    <SelectContent>
                                        {language === KEEP && <SelectItem value={KEEP}>Organization default</SelectItem>}
                                        {AGENT_LANGUAGES.map((l) => (
                                            <SelectItem key={l.value} value={l.value}>{l.label}</SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                                <p className="text-xs text-muted-foreground">
                                    This sets the voice and the listening. It does not translate your prompts.
                                </p>
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="ess-gender">Agent sounds like</Label>
                                <Select
                                    value={gender}
                                    onValueChange={(v) => {
                                        setGender(v as "female" | "male");
                                        setVoice(null);
                                    }}
                                >
                                    <SelectTrigger id="ess-gender" className="w-full"><SelectValue /></SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="female">A woman</SelectItem>
                                        <SelectItem value="male">A man</SelectItem>
                                    </SelectContent>
                                </Select>
                            </div>
                        </div>
                        <VoicePicker gender={gender} value={voice} onChange={setVoice} />
                    </>
                ) : (
                    <p className="text-sm text-muted-foreground">
                        Your organization uses its own AI keys, so the language and voice are set under Model Overrides.
                    </p>
                )}

                <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-2">
                        <Label htmlFor="ess-speed">Reply speed</Label>
                        <Select value={replySpeed} onValueChange={setReplySpeed}>
                            <SelectTrigger id="ess-speed" className="w-full"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {replySpeed === KEEP && <SelectItem value={KEEP}>Custom (set below)</SelectItem>}
                                <SelectItem value="fast">Fast</SelectItem>
                                <SelectItem value="normal">Normal</SelectItem>
                                <SelectItem value="patient">Patient</SelectItem>
                            </SelectContent>
                        </Select>
                    </div>
                    <div className="space-y-2">
                        <Label htmlFor="ess-minutes">Longest call</Label>
                        <Select value={callMinutes} onValueChange={setCallMinutes}>
                            <SelectTrigger id="ess-minutes" className="w-full"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {callMinutes === KEEP && <SelectItem value={KEEP}>Custom (set below)</SelectItem>}
                                {CALL_MINUTES.map((m) => (
                                    <SelectItem key={m} value={String(m)}>{m} minutes</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>
                </div>

                <div className="space-y-2">
                    <KnowledgeLimitNotice />
                    <AgentDocuments value={documents} onChange={setDocuments} />
                </div>

                <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-2">
                        <Label htmlFor="ess-email">Email each call to the owner (optional)</Label>
                        <Input id="ess-email" type="email" value={ownerEmail} onChange={(e) => setOwnerEmail(e.target.value)} autoComplete="off" />
                    </div>
                    <div className="space-y-2">
                        <Label htmlFor="ess-phone">Put callers through to the owner (optional)</Label>
                        <Input id="ess-phone" value={ownerPhone} onChange={(e) => setOwnerPhone(e.target.value)} placeholder="+919876543210" autoComplete="off" />
                    </div>
                </div>

                <div className="space-y-2">
                    <p className="text-sm font-medium">Cal.com calendar (optional)</p>
                    <div className="grid gap-4 sm:grid-cols-2">
                        <div className="space-y-2">
                            <Label htmlFor="ess-cal-key">API key</Label>
                            <Input id="ess-cal-key" type="password" value={calApiKey} onChange={(e) => setCalApiKey(e.target.value)} autoComplete="off" placeholder={loaded.has_calendar ? "Saved. Enter a new key to replace it." : ""} />
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="ess-cal-event">Event type ID</Label>
                            <Input id="ess-cal-event" inputMode="numeric" value={calEventType} onChange={(e) => setCalEventType(e.target.value.replace(/\D/g, ""))} autoComplete="off" />
                        </div>
                    </div>
                    {loaded.has_calendar && (
                        <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => void save(true)}>
                            Remove the calendar
                        </Button>
                    )}
                </div>

                <div className="flex items-center justify-between gap-4 rounded-md border px-4 py-3">
                    <div>
                        <Label htmlFor="ess-calculator">Work out totals with a calculator</Label>
                        <p className="text-xs text-muted-foreground">
                            Models can add up wrong. This reply takes about 1.5 seconds longer, only when a caller asks for a total.
                        </p>
                    </div>
                    <Switch id="ess-calculator" checked={calculator} onCheckedChange={setCalculator} />
                </div>

                <ConfirmedFacts facts={confirmedFacts} onChange={setConfirmedFacts} />
                <FactConflicts conflicts={factCheck.conflicts} onAnswer={factCheck.answer} />

                <Button
                    type="button"
                    disabled={saving || factCheck.checking}
                    onClick={() =>
                        void factCheck.checkThen(
                            {
                                workflow_id: workflowId,
                                document_uuids: documents,
                                confirmed_facts: confirmedFacts,
                                owner_email: ownerEmail.trim(),
                                owner_phone: ownerPhone.trim(),
                            },
                            (confirmed) => void save(false, [...confirmedFacts, ...confirmed]),
                        )
                    }
                >
                    {(saving || factCheck.checking) && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                    {factCheck.checking ? "Checking your details..." : "Save essentials"}
                </Button>
            </CardContent>
        </Card>
    );
}
