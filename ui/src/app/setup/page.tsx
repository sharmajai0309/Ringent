"use client";

import { Check, Copy, Loader2, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { getProfileApiV1OnboardingProfileGet, smbSetupApiV1OnboardingSmbSetupPost } from "@/client/sdk.gen";
import type { SmbSetupRequest, SmbSetupResponse } from "@/client/types.gen";
import { DetailsCount, MAX_DETAILS } from "@/components/business/DetailsCount";
import { AgentDocuments, ConfirmedFacts, FactConflicts, KnowledgeBaseImport, useFactCheck } from "@/components/business/KnowledgeBaseImport";
import { VoicePicker } from "@/components/setup/VoicePicker";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { AGENT_LANGUAGES, type AgentLanguage, isNewLanguage, languageLabel, NEW_LANGUAGE_HINT } from "@/lib/agentLanguages";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { copyTextToClipboard } from "@/lib/clipboard";

type BusinessType = NonNullable<SmbSetupRequest["business_type"]>;
type Gender = "female" | "male";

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

function Field({
    id,
    label,
    hint,
    children,
}: {
    id: string;
    label: string;
    hint?: string;
    children: React.ReactNode;
}) {
    return (
        <div className="space-y-2">
            <Label htmlFor={id}>{label}</Label>
            {children}
            {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
        </div>
    );
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const STEP_LABELS = ["Your business", "Plivo number", "Extras", "Review"];

function Summary({ label, value }: { label: string; value: string }) {
    return (
        <div className="flex justify-between gap-3 border-b border-border/50 py-1">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="text-right font-medium">{value}</dd>
        </div>
    );
}

function CopyRow({ label, value }: { label: string; value: string }) {
    const copy = async () => {
        try {
            await copyTextToClipboard(value);
            toast.success(`${label} copied`);
        } catch {
            toast.error("Could not copy. Select the text and copy it by hand.");
        }
    };
    return (
        <div className="flex items-center justify-between gap-3 rounded-md border px-3 py-2">
            <div className="min-w-0">
                <p className="text-xs text-muted-foreground">{label}</p>
                <p className="break-all font-mono text-sm">{value}</p>
            </div>
            <Button type="button" size="sm" variant="outline" onClick={copy}>
                <Copy className="h-4 w-4" />
                <span className="sr-only">Copy {label}</span>
            </Button>
        </div>
    );
}

export default function SetupPage() {
    const { user, getAccessToken, loading: authLoading } = useAuth();

    const [businessName, setBusinessName] = useState("");
    const [businessType, setBusinessType] = useState<BusinessType>("salon");
    const prefilled = useRef(false);

    // Start from what they told us when they signed up.
    useEffect(() => {
        if (authLoading || !user || prefilled.current) return;
        prefilled.current = true;
        void (async () => {
            const res = await getProfileApiV1OnboardingProfileGet();
            if (res.error || !res.data) return;
            if (res.data.company_name) setBusinessName((current) => current || res.data!.company_name!);
            const known = BUSINESS_TYPES.find((type) => type.value === res.data!.business_type);
            if (known) setBusinessType(known.value);
        })();
    }, [authLoading, user]);
    const [language, setLanguage] = useState<AgentLanguage>("hi");
    const [agentGender, setAgentGender] = useState<Gender>("female");
    // A voice the owner picked after listening; null keeps the default for the gender.
    const [voice, setVoice] = useState<string | null>(null);
    const [details, setDetails] = useState("");
    const [documentUuids, setDocumentUuids] = useState<string[]>([]);
    const [confirmedFacts, setConfirmedFacts] = useState<string[]>([]);

    const [authId, setAuthId] = useState("");
    const [authToken, setAuthToken] = useState("");
    const [phoneNumber, setPhoneNumber] = useState("");

    const [useCalendar, setUseCalendar] = useState(false);
    const [calKey, setCalKey] = useState("");
    const [calEventType, setCalEventType] = useState("");
    const [calEmail, setCalEmail] = useState("");

    const [ownerEmail, setOwnerEmail] = useState("");
    const [ownerPhone, setOwnerPhone] = useState("");
    const [useCrm, setUseCrm] = useState(false);

    const [useHours, setUseHours] = useState(false);
    const [openDays, setOpenDays] = useState<number[]>([0, 1, 2, 3, 4, 5]);
    const [openTime, setOpenTime] = useState("10:00");
    const [closeTime, setCloseTime] = useState("19:00");
    const [closedDates, setClosedDates] = useState("");

    const [useWhatsApp, setUseWhatsApp] = useState(false);
    const [waPhoneId, setWaPhoneId] = useState("");
    const [waToken, setWaToken] = useState("");
    const [waTemplate, setWaTemplate] = useState("");

    const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
    const [submitting, setSubmitting] = useState(false);
    const [result, setResult] = useState<SmbSetupResponse | null>(null);

    const eventTypeId = Number(calEventType);
    const calendarValid = !useCalendar || (calKey.trim() !== "" && Number.isInteger(eventTypeId) && eventTypeId > 0);
    const whatsAppValid = !useWhatsApp || (waPhoneId.trim() !== "" && waToken.trim() !== "" && waTemplate.trim() !== "");
    const emailValid = ownerEmail.trim() === "" || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(ownerEmail.trim());
    const phoneValid = ownerPhone.trim() === "" || /^\+?[\d\s\-()]{10,20}$/.test(ownerPhone.trim());
    const closedDateList = closedDates.split(/[\s,]+/).filter(Boolean);
    const hoursValid =
        !useHours
        || (openDays.length > 0
            && openTime !== ""
            && closeTime !== ""
            && openTime < closeTime
            && closedDateList.every((d) => /^\d{4}-\d{2}-\d{2}$/.test(d)));
    const stepValid = {
        1: businessName.trim() !== "" && details.length <= MAX_DETAILS,
        2: authId.trim() !== "" && authToken.trim() !== "" && phoneNumber.trim() !== "",
        3: emailValid && phoneValid && hoursValid && calendarValid && whatsAppValid,
    } as const;
    const canSubmit =
        !submitting
        && emailValid
        && phoneValid
        && hoursValid
        && businessName.trim() !== ""
        && authId.trim() !== ""
        && authToken.trim() !== ""
        && phoneNumber.trim() !== ""
        && calendarValid
        && whatsAppValid;

    const factCheck = useFactCheck();
    // Everything the agent will be told is known by the end of the Extras step.
    const goNext = () => {
        const next = () => setStep((s) => (s + 1) as 2 | 3 | 4);
        if (step !== 3) {
            next();
            return;
        }
        void factCheck.checkThen(
            {
                details: details.trim(),
                document_uuids: documentUuids,
                confirmed_facts: confirmedFacts,
                faqs: [],
                owner_email: ownerEmail.trim(),
                owner_phone: ownerPhone.trim(),
                hours: useHours
                    ? { days: openDays, open_time: openTime, close_time: closeTime, closed_dates: closedDateList }
                    : null,
            },
            (confirmed) => {
                if (confirmed.length > 0) setConfirmedFacts((facts) => [...facts, ...confirmed]);
                next();
            },
        );
    };

    const submit = async () => {
        if (authLoading || !user) return;
        setSubmitting(true);
        setResult(null);
        try {
            const token = await getAccessToken();
            const res = await smbSetupApiV1OnboardingSmbSetupPost({
                headers: { Authorization: `Bearer ${token}` },
                body: {
                    business_name: businessName.trim(),
                    business_type: businessType,
                    language,
                    agent_gender: agentGender,
                    voice,
                    details: details.trim(),
                    document_uuids: documentUuids,
                    confirmed_facts: confirmedFacts,
                    owner_email: ownerEmail.trim(),
                    owner_phone: ownerPhone.trim(),
                    use_crm: useCrm,
                    hours: useHours
                        ? { days: openDays, open_time: openTime, close_time: closeTime, closed_dates: closedDateList }
                        : null,
                    plivo: {
                        auth_id: authId.trim(),
                        auth_token: authToken.trim(),
                        phone_number: phoneNumber.trim(),
                    },
                    calendar: useCalendar
                        ? {
                            api_key: calKey.trim(),
                            event_type_id: eventTypeId,
                            fallback_email: calEmail.trim(),
                        }
                        : null,
                    whatsapp: useWhatsApp
                        ? {
                            phone_number_id: waPhoneId.trim(),
                            access_token: waToken.trim(),
                            template_name: waTemplate.trim(),
                        }
                        : null,
                },
            });
            if (res.error) throw new Error(detailFromError(res.error));
            setResult(res.data ?? null);
            if (res.data?.ok) toast.success("Your agent is ready");
        } catch (err) {
            toast.error(err instanceof Error ? err.message : "Setup failed");
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="container mx-auto space-y-6 p-6">
            <div>
                <h1 className="mb-2 text-3xl font-bold">Set up your phone agent</h1>
                <p className="text-muted-foreground">
                    Tell us about your business and your Plivo number. We create the agent, the voice and the
                    connection for you. Prefer to build it yourself?{" "}
                    <Link href="/workflow/create" className="underline underline-offset-2">
                        Create an agent manually
                    </Link>
                    .
                </p>
            </div>

            {!result?.ok && (
                <ol className="grid grid-cols-4 gap-2 text-xs" aria-label="Setup steps">
                    {STEP_LABELS.map((label, index) => (
                        <li key={label} aria-current={step === index + 1 ? "step" : undefined}>
                            <span className={`mb-1.5 block h-1 rounded-full ${index + 1 <= step ? "bg-cta" : "bg-border"}`} />
                            <span className={step === index + 1 ? "font-medium text-foreground" : "text-muted-foreground"}>
                                {index + 1}. {label}
                            </span>
                        </li>
                    ))}
                </ol>
            )}

            {step === 1 && !result?.ok && (
            <Card>
                <CardHeader>
                    <CardTitle>1. Your business</CardTitle>
                </CardHeader>
                <CardContent className="grid gap-4 sm:grid-cols-2">
                    <Field id="biz-name" label="Business name">
                        <Input
                            id="biz-name"
                            value={businessName}
                            onChange={(e) => setBusinessName(e.target.value)}
                            placeholder="Glow Salon"
                            autoComplete="off"
                        />
                    </Field>
                    <Field id="biz-type" label="Type of business">
                        <Select value={businessType} onValueChange={(v) => setBusinessType(v as BusinessType)}>
                            <SelectTrigger id="biz-type" className="w-full">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                {BUSINESS_TYPES.map((t) => (
                                    <SelectItem key={t.value} value={t.value}>
                                        {t.label}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </Field>
                    <Field
                        id="biz-language"
                        label="Language"
                        hint={isNewLanguage(language) ? NEW_LANGUAGE_HINT : "The agent speaks and listens in this language."}
                    >
                        <Select value={language} onValueChange={(v) => setLanguage(v as AgentLanguage)}>
                            <SelectTrigger id="biz-language" className="w-full">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                {AGENT_LANGUAGES.map((l) => (
                                    <SelectItem key={l.value} value={l.value}>
                                        {l.label}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </Field>
                    <Field id="biz-gender" label="Agent sounds like">
                        <Select
                            value={agentGender}
                            onValueChange={(v) => {
                                setAgentGender(v as Gender);
                                setVoice(null); // the list changes with the gender
                            }}
                        >
                            <SelectTrigger id="biz-gender" className="w-full">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="female">A woman</SelectItem>
                                <SelectItem value="male">A man</SelectItem>
                            </SelectContent>
                        </Select>
                    </Field>
                    <div className="sm:col-span-2">
                        <VoicePicker gender={agentGender} value={voice} onChange={setVoice} />
                    </div>
                    <div className="sm:col-span-2">
                        <Field
                            id="biz-details"
                            label="Anything the agent may tell callers (optional)"
                            hint="Opening hours, address, prices. The agent never makes up anything that is not written here."
                        >
                            <textarea
                                id="biz-details"
                                value={details}
                                onChange={(e) => setDetails(e.target.value)}
                                rows={3}
                                aria-describedby="biz-details-count"
                                className="w-full rounded-md border bg-transparent px-3 py-2 text-sm"
                                placeholder="Open 10 am to 8 pm, closed on Sundays."
                            />
                            <div id="biz-details-count">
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
            )}

            {step === 2 && !result?.ok && (
            <Card>
                <CardHeader>
                    <CardTitle>2. Your Plivo account</CardTitle>
                    <CardDescription>
                        Find the Auth ID and Auth Token on the Overview page of the Plivo console. The number must be
                        an India number on this account with its KYC done, or calls will not connect.
                    </CardDescription>
                </CardHeader>
                <CardContent className="grid gap-4 sm:grid-cols-2">
                    <Field id="pl-id" label="Auth ID">
                        <Input
                            id="pl-id"
                            name="plivo-auth-id"
                            value={authId}
                            onChange={(e) => setAuthId(e.target.value)}
                            autoComplete="off"
                        />
                    </Field>
                    <Field id="pl-number" label="Your Plivo number" hint="Include the country code, e.g. +9180XXXXXXXX">
                        <Input
                            id="pl-number"
                            name="plivo-number"
                            value={phoneNumber}
                            onChange={(e) => setPhoneNumber(e.target.value)}
                            placeholder="+918012345678"
                            autoComplete="off"
                        />
                    </Field>
                    <Field id="pl-token" label="Auth Token">
                        <Input
                            id="pl-token"
                            name="plivo-auth-token"
                            type="password"
                            value={authToken}
                            onChange={(e) => setAuthToken(e.target.value)}
                            autoComplete="new-password"
                        />
                    </Field>
                </CardContent>
            </Card>
            )}

            {step === 3 && !result?.ok && (
            <Card>
                <CardHeader>
                    <CardTitle>3. Extras (optional)</CardTitle>
                </CardHeader>
                <CardContent className="space-y-6">
                    <Field
                        id="owner-email"
                        label="Email me every booking and message"
                        hint="We email the name and details after each booked call, and the message when a caller leaves one. Leave empty to skip."
                    >
                        <Input
                            id="owner-email"
                            type="email"
                            value={ownerEmail}
                            onChange={(e) => setOwnerEmail(e.target.value)}
                            placeholder="you@yourbusiness.com"
                            autoComplete="off"
                        />
                    </Field>

                    <Field
                        id="owner-phone"
                        label="Your phone number (put callers through to you)"
                        hint="When a caller asks for the owner, the agent calls this number and connects them. If you do not pick up, the agent takes a message. Leave empty to skip."
                    >
                        <Input
                            id="owner-phone"
                            type="tel"
                            value={ownerPhone}
                            onChange={(e) => setOwnerPhone(e.target.value)}
                            placeholder="98765 43210"
                            autoComplete="off"
                        />
                    </Field>

                    <label htmlFor="use-crm" className="flex cursor-pointer items-start gap-3 rounded-lg border p-3">
                        <input
                            id="use-crm"
                            type="checkbox"
                            className="mt-1 h-4 w-4"
                            checked={useCrm}
                            onChange={(e) => setUseCrm(e.target.checked)}
                        />
                        <span>
                            <span className="block font-medium">Save callers and bookings in Ringent CRM</span>
                            <span className="block text-sm text-muted-foreground">
                                The agent looks callers up, saves new ones as enquiries and turns messages into tasks for
                                your team. Without a Cal.com calendar it books real free times from your staff shifts (set
                                them in Workspace).
                            </span>
                        </span>
                    </label>

                    <div className="space-y-4">
                        <div className="flex items-center justify-between gap-4">
                            <div>
                                <p className="font-medium">Opening hours</p>
                                <p className="text-sm text-muted-foreground">
                                    The agent answers at any hour, but never books a time when you are closed and can
                                    tell callers when you are open.
                                </p>
                            </div>
                            <Switch checked={useHours} onCheckedChange={setUseHours} aria-label="Opening hours" />
                        </div>
                        {useHours && (
                            <div className="space-y-4">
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
                                                    days.includes(index) ? days.filter((d) => d !== index) : [...days, index],
                                                )
                                            }
                                        >
                                            {day}
                                        </Button>
                                    ))}
                                </div>
                                <div className="grid gap-4 sm:grid-cols-2">
                                    <Field id="hours-open" label="Opens at">
                                        <Input id="hours-open" type="time" value={openTime} onChange={(e) => setOpenTime(e.target.value)} />
                                    </Field>
                                    <Field id="hours-close" label="Closes at">
                                        <Input id="hours-close" type="time" value={closeTime} onChange={(e) => setCloseTime(e.target.value)} />
                                    </Field>
                                </div>
                                <Field
                                    id="hours-closed"
                                    label="Holidays (optional)"
                                    hint="Dates you are closed, as year-month-day, separated by commas. Example: 2026-11-08, 2026-12-25"
                                >
                                    <Input id="hours-closed" value={closedDates} onChange={(e) => setClosedDates(e.target.value)} autoComplete="off" />
                                </Field>
                                {!hoursValid && (
                                    <p role="alert" className="text-sm text-destructive">
                                        Pick at least one open day, a closing time after the opening time, and holidays as 2026-11-08.
                                    </p>
                                )}
                            </div>
                        )}
                    </div>

                    <div className="space-y-4">
                        <div className="flex items-center justify-between gap-4">
                            <div>
                                <p className="font-medium">Book into your calendar (Cal.com)</p>
                                <p className="text-sm text-muted-foreground">
                                    The agent offers your real free times and books one. Needs a Cal.com account
                                    connected to your Google or Outlook calendar.
                                </p>
                            </div>
                            <Switch checked={useCalendar} onCheckedChange={setUseCalendar} />
                        </div>
                        {useCalendar && (
                            <div className="grid gap-4 sm:grid-cols-2">
                                <Field id="cal-key" label="Cal.com API key">
                                    <Input
                                        id="cal-key"
                                        type="password"
                                        value={calKey}
                                        onChange={(e) => setCalKey(e.target.value)}
                                        autoComplete="new-password"
                                    />
                                </Field>
                                <Field id="cal-event" label="Event type ID" hint="The number in your event type's URL.">
                                    <Input
                                        id="cal-event"
                                        inputMode="numeric"
                                        value={calEventType}
                                        onChange={(e) => setCalEventType(e.target.value)}
                                        autoComplete="off"
                                    />
                                </Field>
                                <div className="sm:col-span-2">
                                    <Field
                                        id="cal-email"
                                        label="Your email (optional)"
                                        hint="Used when a caller does not give an email, because Cal.com needs one for every booking."
                                    >
                                        <Input
                                            id="cal-email"
                                            type="email"
                                            value={calEmail}
                                            onChange={(e) => setCalEmail(e.target.value)}
                                            autoComplete="off"
                                        />
                                    </Field>
                                </div>
                            </div>
                        )}
                    </div>

                    <div className="space-y-4">
                        <div className="flex items-center justify-between gap-4">
                            <div>
                                <p className="font-medium">Send a WhatsApp confirmation</p>
                                <p className="text-sm text-muted-foreground">
                                    Needs a WhatsApp Business account and a message template that Meta has approved.
                                </p>
                            </div>
                            <Switch checked={useWhatsApp} onCheckedChange={setUseWhatsApp} />
                        </div>
                        {useWhatsApp && (
                            <div className="grid gap-4 sm:grid-cols-2">
                                <Field id="wa-phone" label="Phone number ID">
                                    <Input
                                        id="wa-phone"
                                        value={waPhoneId}
                                        onChange={(e) => setWaPhoneId(e.target.value)}
                                        autoComplete="off"
                                    />
                                </Field>
                                <Field id="wa-template" label="Template name">
                                    <Input
                                        id="wa-template"
                                        value={waTemplate}
                                        onChange={(e) => setWaTemplate(e.target.value)}
                                        autoComplete="off"
                                    />
                                </Field>
                                <div className="sm:col-span-2">
                                    <Field id="wa-token" label="Permanent access token">
                                        <Input
                                            id="wa-token"
                                            type="password"
                                            value={waToken}
                                            onChange={(e) => setWaToken(e.target.value)}
                                            autoComplete="new-password"
                                        />
                                    </Field>
                                </div>
                            </div>
                        )}
                    </div>
                </CardContent>
            </Card>

            )}

            {step === 4 && !result?.ok && (
                <Card>
                    <CardHeader>
                        <CardTitle>4. Check and create</CardTitle>
                        <CardDescription>
                            Nothing is created until you press the button. Your Plivo details are saved only to set up your number.
                        </CardDescription>
                    </CardHeader>
                    <CardContent className="space-y-5">
                        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
                            <Summary label="Business" value={`${businessName.trim()} (${BUSINESS_TYPES.find((t) => t.value === businessType)?.label})`} />
                            <Summary label="Agent" value={`${languageLabel(language)}, ${agentGender === "female" ? "a woman" : "a man"}`} />
                            <Summary label="Plivo number" value={phoneNumber.trim()} />
                            <Summary label="Plivo account" value={authId.trim()} />
                            <Summary label="Booking and message emails" value={ownerEmail.trim() || "Off"} />
                            <Summary label="Put callers through to" value={ownerPhone.trim() || "Off"} />
                            <Summary
                                label="Opening hours"
                                value={useHours ? `${openDays.map((d) => WEEKDAYS[d]).join(", ")}, ${openTime} to ${closeTime}` : "Not set"}
                            />
                            <Summary label="Calendar" value={useCalendar ? "Cal.com" : useCrm ? "Ringent CRM (staff shifts)" : "Off"} />
                            <Summary label="Ringent CRM" value={useCrm ? "On" : "Off"} />
                            <Summary label="WhatsApp confirmation" value={useWhatsApp ? "On" : "Off"} />
                        </dl>
                        <Button className="w-full" size="lg" onClick={submit} disabled={!canSubmit}>
                            {submitting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                            {result && !result.ok ? "Try again" : "Set up my agent"}
                        </Button>
                    </CardContent>
                </Card>
            )}

            {step === 3 && !result?.ok && (
                <FactConflicts conflicts={factCheck.conflicts} onAnswer={factCheck.answer} />
            )}
            {!result?.ok && (
                <div className="flex justify-between gap-3">
                    <Button variant="outline" onClick={() => setStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3) : s))} disabled={step === 1 || submitting}>
                        Back
                    </Button>
                    {step < 4 && (
                        <Button onClick={goNext} disabled={!stepValid[step as 1 | 2 | 3] || factCheck.checking}>
                            {factCheck.checking ? "Checking your details..." : step === 3 ? "Review" : "Next"}
                        </Button>
                    )}
                </div>
            )}

            {result && (
                <Card>
                    <CardHeader>
                        <CardTitle>{result.ok ? "Your agent is ready" : "Setup did not finish"}</CardTitle>
                        {!result.ok && (
                            <CardDescription>
                                Fix the step below and press Try again. Steps that already worked are not repeated.
                            </CardDescription>
                        )}
                    </CardHeader>
                    <CardContent className="space-y-6">
                        <ul className="space-y-2">
                            {result.steps.map((step) => (
                                <li key={step.key} className="flex items-start gap-2 text-sm">
                                    {step.ok ? (
                                        <Check className="mt-0.5 h-4 w-4 text-primary" />
                                    ) : (
                                        <X className="mt-0.5 h-4 w-4 text-destructive" />
                                    )}
                                    <span>
                                        <span className="font-medium">{step.title}</span>
                                        {step.message && (
                                            <span className="block text-muted-foreground">{step.message}</span>
                                        )}
                                    </span>
                                </li>
                            ))}
                        </ul>

                        {result.ok && (
                            <p className="text-sm text-muted-foreground">
                                Nothing more to do in Plivo. Call your number to hear the agent, or press Test my agent on
                                the Overview page to try it in the browser first.
                            </p>
                        )}

                        {result.ok && result.whatsapp_template_text && (
                            <div className="space-y-2">
                                <p className="font-medium">WhatsApp template text</p>
                                <p className="text-sm text-muted-foreground">
                                    Create this template in WhatsApp Manager and get it approved by Meta, with exactly
                                    these three variables.
                                </p>
                                <CopyRow label="Template text" value={result.whatsapp_template_text} />
                            </div>
                        )}

                        {result.ok && result.workflow_id && (
                            <Button asChild variant="outline">
                                <Link href={`/workflow/${result.workflow_id}`}>Open and test your agent</Link>
                            </Button>
                        )}
                    </CardContent>
                </Card>
            )}
        </div>
    );
}
