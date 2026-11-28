"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { getSmbAgentApiV1OnboardingSmbAgentGet, updateSmbAgentApiV1OnboardingSmbAgentWorkflowIdPut } from "@/client/sdk.gen";
import type { AgentSettings } from "@/client/types.gen";
import { DetailsCount, MAX_DETAILS } from "@/components/business/DetailsCount";
import { AgentDocuments, ConfirmedFacts, FactConflicts, KnowledgeBaseImport, useFactCheck } from "@/components/business/KnowledgeBaseImport";
import { VoicePicker } from "@/components/setup/VoicePicker";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StickySaveBar } from "@/components/ui/sticky-save-bar";
import { Switch } from "@/components/ui/switch";
import { AGENT_LANGUAGES, type AgentLanguage, isNewLanguage, NEW_LANGUAGE_HINT } from "@/lib/agentLanguages";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";

type BusinessType = NonNullable<AgentSettings["business_type"]>;

const BUSINESS_TYPES: { value: BusinessType; label: string }[] = [
    { value: "salon", label: "Salon" },
    { value: "clinic", label: "Clinic or doctor" },
    { value: "real_estate", label: "Real estate" },
    { value: "restaurant", label: "Restaurant" },
    { value: "gym", label: "Gym or fitness" },
    { value: "coaching", label: "Coaching institute" },
    { value: "car_service", label: "Car or bike service" },
    { value: "shop", label: "Shop" },
    { value: "other", label: "Something else" },
];

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DEFAULT_DAYS = [0, 1, 2, 3, 4, 5];
const CALL_MINUTES = [2, 3, 5, 10, 15, 20];
const REPLY_SPEEDS: { value: "fast" | "normal" | "patient"; label: string }[] = [
    { value: "fast", label: "Fast (answers quickly, may cut in on a pause)" },
    { value: "normal", label: "Normal" },
    { value: "patient", label: "Patient (waits longer for the caller)" },
];
const MAX_FAQS = 30;
const MAX_FAQ_TOTAL = 8000;

type FaqRow = { question: string; answer: string };

function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: React.ReactNode }) {
    return (
        <div className="space-y-2">
            <Label htmlFor={id}>{label}</Label>
            {children}
            {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
        </div>
    );
}

/** Change what the ready-made agent says, without doing Quick setup again. */
export default function AgentSettingsPage() {
    const { user, loading: authLoading, getAccessToken } = useAuth();
    const loaded = useRef(false);
    const [state, setState] = useState<"loading" | "missing" | "ready">("loading");
    const [workflowId, setWorkflowId] = useState<number | null>(null);

    const [businessName, setBusinessName] = useState("");
    const [businessType, setBusinessType] = useState<BusinessType>("other");
    const [language, setLanguage] = useState<AgentLanguage>("hi");
    const [agentGender, setAgentGender] = useState<"female" | "male">("female");
    const [agentName, setAgentName] = useState("");
    const [details, setDetails] = useState("");
    const [documentUuids, setDocumentUuids] = useState<string[]>([]);
    const [confirmedFacts, setConfirmedFacts] = useState<string[]>([]);
    const [voice, setVoice] = useState<string | null>(null);
    const [ownerEmail, setOwnerEmail] = useState("");
    const [ownerPhone, setOwnerPhone] = useState("");
    const [useCrm, setUseCrm] = useState(false);
    const [useHours, setUseHours] = useState(false);
    const [openDays, setOpenDays] = useState<number[]>(DEFAULT_DAYS);
    const [openTime, setOpenTime] = useState("10:00");
    const [closeTime, setCloseTime] = useState("19:00");
    const [closedDates, setClosedDates] = useState("");
    // "custom" means the agent has a value that is not one of the choices (set in the
    // editor). It is kept as it is unless the owner picks a choice.
    const [callMinutes, setCallMinutes] = useState<string>("5");
    const [replySpeed, setReplySpeed] = useState<string>("normal");
    const [faqs, setFaqs] = useState<FaqRow[]>([]);
    const [saving, setSaving] = useState(false);

    useEffect(() => {
        if (authLoading || !user || loaded.current) return;
        loaded.current = true;
        void (async () => {
            const token = await getAccessToken();
            const res = await getSmbAgentApiV1OnboardingSmbAgentGet({ headers: { Authorization: `Bearer ${token}` } });
            if (res.error || !res.data) {
                setState("missing");
                return;
            }
            const s = res.data.settings;
            setWorkflowId(res.data.workflow_id);
            setBusinessName(s.business_name);
            setBusinessType(s.business_type ?? "other");
            setLanguage(s.language ?? "hi");
            setAgentGender(s.agent_gender ?? "female");
            setAgentName(s.agent_name ?? "");
            setDetails(s.details ?? "");
            setDocumentUuids(s.document_uuids ?? []);
            setConfirmedFacts(s.confirmed_facts ?? []);
            setVoice(s.voice ?? null);
            setOwnerEmail(s.owner_email ?? "");
            setOwnerPhone(s.owner_phone ?? "");
            setUseCrm(s.use_crm ?? false);
            setCallMinutes(s.max_call_minutes ? String(s.max_call_minutes) : "custom");
            setReplySpeed(s.reply_speed ?? "custom");
            setFaqs((s.faqs ?? []).map((f) => ({ question: f.question, answer: f.answer })));
            if (s.hours) {
                setUseHours(true);
                setOpenDays(s.hours.days);
                setOpenTime(s.hours.open_time ?? "10:00");
                setCloseTime(s.hours.close_time ?? "19:00");
                setClosedDates((s.hours.closed_dates ?? []).join(", "));
            }
            setState("ready");
        })();
    }, [authLoading, user, getAccessToken]);

    const closedDateList = closedDates.split(/[\s,]+/).filter(Boolean);
    const emailValid = ownerEmail.trim() === "" || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(ownerEmail.trim());
    const phoneValid = ownerPhone.trim() === "" || /^\+?[\d\s\-()]{10,20}$/.test(ownerPhone.trim());
    const hoursValid =
        !useHours
        || (openDays.length > 0
            && openTime < closeTime
            && closedDateList.every((d) => /^\d{4}-\d{2}-\d{2}$/.test(d)));
    // A row with nothing in it is simply dropped; a half-filled row blocks saving.
    const filledFaqs = faqs
        .map((f) => ({ question: f.question.trim(), answer: f.answer.trim() }))
        .filter((f) => f.question !== "" || f.answer !== "");
    const faqTotal = filledFaqs.reduce((sum, f) => sum + f.question.length + f.answer.length, 0);
    const faqsValid =
        filledFaqs.every((f) => f.question !== "" && f.answer !== "") && filledFaqs.length <= MAX_FAQS && faqTotal <= MAX_FAQ_TOTAL;
    const canSave = !saving && businessName.trim() !== "" && details.length <= MAX_DETAILS && emailValid && phoneValid && hoursValid && faqsValid;

    // Unsaved changes: compare the form with how it looked when it loaded or was last saved.
    const form = {
        businessName, businessType, language, agentGender, agentName, details, documentUuids, confirmedFacts, voice, ownerEmail, ownerPhone,
        useHours, openDays, openTime, closeTime, closedDates, callMinutes, replySpeed, faqs,
    };
    const snapshot = JSON.stringify(form);
    const [baseline, setBaseline] = useState<string | null>(null);
    useEffect(() => {
        if (state === "ready" && baseline === null) setBaseline(snapshot);
    }, [state, baseline, snapshot]);
    const dirty = baseline !== null && snapshot !== baseline;
    useEffect(() => {
        if (!dirty) return;
        const warn = (e: BeforeUnloadEvent) => e.preventDefault();
        window.addEventListener("beforeunload", warn);
        return () => window.removeEventListener("beforeunload", warn);
    }, [dirty]);
    const discard = () => {
        if (baseline === null) return;
        const b = JSON.parse(baseline) as typeof form;
        setBusinessName(b.businessName);
        setBusinessType(b.businessType);
        setLanguage(b.language);
        setAgentGender(b.agentGender);
        setAgentName(b.agentName);
        setDetails(b.details);
        setDocumentUuids(b.documentUuids);
        setConfirmedFacts(b.confirmedFacts);
        setVoice(b.voice);
        setOwnerEmail(b.ownerEmail);
        setOwnerPhone(b.ownerPhone);
        setUseHours(b.useHours);
        setOpenDays(b.openDays);
        setOpenTime(b.openTime);
        setCloseTime(b.closeTime);
        setClosedDates(b.closedDates);
        setCallMinutes(b.callMinutes);
        setReplySpeed(b.replySpeed);
        setFaqs(b.faqs);
    };

    const factCheck = useFactCheck();
    const checkThenSave = () =>
        factCheck.checkThen(
            {
                details: details.trim(),
                document_uuids: documentUuids,
                confirmed_facts: confirmedFacts,
                faqs: filledFaqs,
                owner_email: ownerEmail.trim(),
                owner_phone: ownerPhone.trim(),
                hours: useHours
                    ? { days: openDays, open_time: openTime, close_time: closeTime, closed_dates: closedDateList }
                    : null,
            },
            (confirmed) => {
                const facts = [...confirmedFacts, ...confirmed];
                setConfirmedFacts(facts);
                void save(facts);
            },
        );

    const save = async (facts: string[] = confirmedFacts) => {
        if (workflowId === null) return;
        setSaving(true);
        try {
            const token = await getAccessToken();
            const res = await updateSmbAgentApiV1OnboardingSmbAgentWorkflowIdPut({
                headers: { Authorization: `Bearer ${token}` },
                path: { workflow_id: workflowId },
                body: {
                    business_name: businessName.trim(),
                    business_type: businessType,
                    language,
                    agent_gender: agentGender,
                    agent_name: agentName.trim(),
                    details: details.trim(),
                    document_uuids: documentUuids,
                    confirmed_facts: facts,
                    voice,
                    owner_email: ownerEmail.trim(),
                    owner_phone: ownerPhone.trim(),
                    use_crm: useCrm,
                    faqs: filledFaqs,
                    max_call_minutes: callMinutes === "custom" ? null : Number(callMinutes),
                    reply_speed: replySpeed === "custom" ? null : (replySpeed as "fast" | "normal" | "patient"),
                    hours: useHours
                        ? { days: openDays, open_time: openTime, close_time: closeTime, closed_dates: closedDateList }
                        : null,
                },
            });
            if (res.error) throw new Error(detailFromError(res.error));
            setBaseline(snapshot);
            toast.success("Saved. Your agent uses the new settings from the next call.");
        } catch (err) {
            toast.error(err instanceof Error ? err.message : "Could not save");
        } finally {
            setSaving(false);
        }
    };

    if (state === "loading") {
        return (
            <div className="container mx-auto flex items-center gap-2 p-6 text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading your agent...
            </div>
        );
    }
    if (state === "missing") {
        return (
            <div className="container mx-auto space-y-4 p-6">
                <h1 className="text-3xl font-bold">Edit your agent</h1>
                <p className="text-muted-foreground">
                    We could not find an agent that Quick setup made for you, so there is nothing to edit here. If you
                    set it up before this page existed, run Quick setup once more and it will appear.
                </p>
                <Button asChild><Link href="/setup">Go to Quick setup</Link></Button>
            </div>
        );
    }

    return (
        <div className="container mx-auto space-y-6 p-6">
            <div>
                <h1 className="mb-2 text-3xl font-bold">Edit your agent</h1>
                <p className="text-muted-foreground">
                    Change what your agent says and who gets told. Your Plivo account, number, calendar and WhatsApp
                    stay as they are.
                </p>
            </div>

            <Card>
                <CardHeader>
                    <CardTitle>Your business</CardTitle>
                </CardHeader>
                <CardContent className="grid gap-4 sm:grid-cols-2">
                    <Field id="as-name" label="Business name">
                        <Input id="as-name" value={businessName} onChange={(e) => setBusinessName(e.target.value)} autoComplete="off" />
                    </Field>
                    <Field id="as-type" label="Type of business">
                        <Select value={businessType} onValueChange={(v) => setBusinessType(v as BusinessType)}>
                            <SelectTrigger id="as-type" className="w-full"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {BUSINESS_TYPES.map((t) => (
                                    <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </Field>
                    <Field
                        id="as-language"
                        label="Language"
                        hint={isNewLanguage(language) ? NEW_LANGUAGE_HINT : undefined}
                    >
                        <Select value={language} onValueChange={(v) => setLanguage(v as AgentLanguage)}>
                            <SelectTrigger id="as-language" className="w-full"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {AGENT_LANGUAGES.map((l) => (
                                    <SelectItem key={l.value} value={l.value}>{l.label}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </Field>
                    <Field id="as-gender" label="Agent sounds like">
                        <Select
                            value={agentGender}
                            onValueChange={(v) => {
                                setAgentGender(v as "female" | "male");
                                setVoice(null); // the other gender has its own voices
                            }}
                        >
                            <SelectTrigger id="as-gender" className="w-full"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                <SelectItem value="female">A woman</SelectItem>
                                <SelectItem value="male">A man</SelectItem>
                            </SelectContent>
                        </Select>
                    </Field>
                    <Field id="as-agent-name" label="Agent's name (optional)" hint="Leave empty to use the default name.">
                        <Input id="as-agent-name" value={agentName} onChange={(e) => setAgentName(e.target.value)} maxLength={60} autoComplete="off" />
                    </Field>
                    <div className="sm:col-span-2">
                        <VoicePicker gender={agentGender} value={voice} onChange={setVoice} />
                    </div>
                    <div className="sm:col-span-2">
                        <Field
                            id="as-details"
                            label="Anything the agent may tell callers (optional)"
                            hint="Address, prices, rules. The agent never makes up anything that is not written here."
                        >
                            <textarea
                                id="as-details"
                                value={details}
                                onChange={(e) => setDetails(e.target.value)}
                                rows={4}
                                aria-describedby="as-details-count"
                                className="w-full rounded-md border bg-transparent px-3 py-2 text-sm"
                            />
                            <div id="as-details-count">
                                <DetailsCount length={details.length} />
                            </div>
                        </Field>
                    </div>
                    <div className="space-y-4 sm:col-span-2">
                        <KnowledgeBaseImport current={details} onChange={setDetails} />
                        <ConfirmedFacts facts={confirmedFacts} onChange={setConfirmedFacts} />
                        <AgentDocuments value={documentUuids} onChange={setDocumentUuids} />
                    </div>
                </CardContent>
            </Card>

            <Card>
                <CardHeader>
                    <CardTitle>Questions callers ask</CardTitle>
                    <CardDescription>
                        Add the questions you hear every day with the answer you want given, for example prices, parking
                        or payment. The agent answers these in a sentence and then offers to book.
                    </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                    {faqs.map((faq, index) => (
                        <div key={index} className="space-y-2 rounded-md border p-3">
                            <Field id={`faq-q-${index}`} label={`Question ${index + 1}`}>
                                <Input
                                    id={`faq-q-${index}`}
                                    value={faq.question}
                                    maxLength={200}
                                    onChange={(e) =>
                                        setFaqs((rows) => rows.map((r, i) => (i === index ? { ...r, question: e.target.value } : r)))
                                    }
                                    autoComplete="off"
                                />
                            </Field>
                            <Field id={`faq-a-${index}`} label={`Answer ${index + 1}`}>
                                <textarea
                                    id={`faq-a-${index}`}
                                    value={faq.answer}
                                    rows={2}
                                    maxLength={600}
                                    className="w-full rounded-md border bg-transparent px-3 py-2 text-sm"
                                    onChange={(e) =>
                                        setFaqs((rows) => rows.map((r, i) => (i === index ? { ...r, answer: e.target.value } : r)))
                                    }
                                />
                            </Field>
                            <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                onClick={() => setFaqs((rows) => rows.filter((_, i) => i !== index))}
                            >
                                Remove question {index + 1}
                            </Button>
                        </div>
                    ))}
                    <div className="flex items-center gap-3">
                        <Button
                            type="button"
                            variant="outline"
                            disabled={faqs.length >= MAX_FAQS}
                            onClick={() => setFaqs((rows) => [...rows, { question: "", answer: "" }])}
                        >
                            Add a question
                        </Button>
                        <span className="text-xs text-muted-foreground">
                            {filledFaqs.length} of {MAX_FAQS}, {faqTotal} of {MAX_FAQ_TOTAL} characters used
                        </span>
                    </div>
                    {!faqsValid && (
                        <p role="alert" className="text-sm text-destructive">
                            Every question needs an answer. You can add up to {MAX_FAQS} questions and {MAX_FAQ_TOTAL} characters in all.
                        </p>
                    )}
                </CardContent>
            </Card>

            <Card>
                <CardHeader>
                    <CardTitle>Basic settings</CardTitle>
                    <CardDescription>
                        Every agent keeps these. Change them if your callers need something different.
                    </CardDescription>
                </CardHeader>
                <CardContent className="grid gap-4 sm:grid-cols-2">
                    <Field
                        id="as-call-length"
                        label="Longest call"
                        hint="A call is ended after this long, so one stuck call cannot use up your wallet."
                    >
                        <Select value={callMinutes} onValueChange={setCallMinutes}>
                            <SelectTrigger id="as-call-length" className="w-full"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {callMinutes === "custom" && <SelectItem value="custom">Custom (keep as it is)</SelectItem>}
                                {CALL_MINUTES.map((m) => (
                                    <SelectItem key={m} value={String(m)}>{m} minutes</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </Field>
                    <Field
                        id="as-reply-speed"
                        label="How quickly the agent replies"
                        hint="After the caller stops talking, the agent waits a moment before it answers."
                    >
                        <Select value={replySpeed} onValueChange={setReplySpeed}>
                            <SelectTrigger id="as-reply-speed" className="w-full"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {replySpeed === "custom" && <SelectItem value="custom">Custom (keep as it is)</SelectItem>}
                                {REPLY_SPEEDS.map((r) => (
                                    <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </Field>
                </CardContent>
            </Card>

            <Card>
                <CardHeader>
                    <CardTitle>Who gets told</CardTitle>
                </CardHeader>
                <CardContent className="space-y-6">
                    <Field
                        id="as-email"
                        label="Email me every booking and message"
                        hint="Leave empty to turn the emails off."
                    >
                        <Input id="as-email" type="email" value={ownerEmail} onChange={(e) => setOwnerEmail(e.target.value)} autoComplete="off" />
                    </Field>
                    <Field
                        id="as-phone"
                        label="Your phone number (put callers through to you)"
                        hint="When a caller asks for the owner, the agent calls you. If you do not pick up, it takes a message. Leave empty to turn this off."
                    >
                        <Input id="as-phone" type="tel" value={ownerPhone} onChange={(e) => setOwnerPhone(e.target.value)} autoComplete="off" />
                    </Field>
                    <label htmlFor="as-crm" className="flex cursor-pointer items-start gap-3 rounded-lg border p-3">
                        <input id="as-crm" type="checkbox" className="mt-1 h-4 w-4" checked={useCrm} onChange={(e) => setUseCrm(e.target.checked)} />
                        <span>
                            <span className="block font-medium">Save callers and bookings in Ringent CRM</span>
                            <span className="block text-sm text-muted-foreground">
                                Callers are looked up and saved as enquiries, messages become tasks, and without a Cal.com
                                calendar the agent books free times from your staff shifts.
                            </span>
                        </span>
                    </label>
                </CardContent>
            </Card>

            <Card>
                <CardHeader>
                    <div className="flex items-center justify-between gap-4">
                        <div>
                            <CardTitle>Opening hours</CardTitle>
                            <CardDescription>
                                The agent answers at any hour, but never books a time when you are closed.
                            </CardDescription>
                        </div>
                        <Switch checked={useHours} onCheckedChange={setUseHours} aria-label="Opening hours" />
                    </div>
                </CardHeader>
                {useHours && (
                    <CardContent className="space-y-4">
                        <div className="flex flex-wrap gap-2" role="group" aria-label="Open days">
                            {WEEKDAYS.map((day, index) => (
                                <Button
                                    key={day}
                                    type="button"
                                    size="sm"
                                    variant={openDays.includes(index) ? "default" : "outline"}
                                    aria-pressed={openDays.includes(index)}
                                    onClick={() =>
                                        setOpenDays((days) =>
                                            days.includes(index) ? days.filter((d) => d !== index) : [...days, index].sort(),
                                        )
                                    }
                                >
                                    {day}
                                </Button>
                            ))}
                        </div>
                        <div className="grid gap-4 sm:grid-cols-2">
                            <Field id="as-open" label="Opens at">
                                <Input id="as-open" type="time" value={openTime} onChange={(e) => setOpenTime(e.target.value)} />
                            </Field>
                            <Field id="as-close" label="Closes at">
                                <Input id="as-close" type="time" value={closeTime} onChange={(e) => setCloseTime(e.target.value)} />
                            </Field>
                        </div>
                        <Field id="as-closed" label="Closed on these dates (optional)" hint="Holidays as YYYY-MM-DD, separated by commas, for example 2026-12-25.">
                            <Input id="as-closed" value={closedDates} onChange={(e) => setClosedDates(e.target.value)} autoComplete="off" />
                        </Field>
                        {!hoursValid && (
                            <p role="alert" className="text-sm text-destructive">
                                Pick at least one day, closing time after opening time, and dates like 2026-12-25.
                            </p>
                        )}
                    </CardContent>
                )}
            </Card>

            <div className="flex gap-3">
                <Button asChild variant="outline"><Link href="/overview">Back</Link></Button>
            </div>
            <FactConflicts conflicts={factCheck.conflicts} onAnswer={factCheck.answer} />
            <StickySaveBar dirty={dirty} saving={saving || factCheck.checking} canSave={canSave} onSave={checkThenSave} onDiscard={discard} />
        </div>
    );
}
