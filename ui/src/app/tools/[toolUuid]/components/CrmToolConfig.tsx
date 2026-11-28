"use client";

import type { CrmToolDefinition } from "@/client/types.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { humanize, memberLabel, useCrmMeta } from "@/lib/crm";

export type CrmOperation = CrmToolDefinition["config"]["operations"][number];

/** What each operation lets the agent do, in the owner's words. */
export const CRM_OPERATIONS: { value: CrmOperation; label: string; writes: boolean }[] = [
    { value: "find_customer", label: "Look up the caller (status only, no personal details)", writes: false },
    { value: "create_lead", label: "Save a new enquiry", writes: true },
    { value: "update_lead_status", label: "Move the enquiry to a pipeline stage", writes: true },
    { value: "log_activity", label: "Add a call summary to the history", writes: true },
    { value: "create_follow_up", label: "Create a follow-up task for the team", writes: true },
    { value: "check_availability", label: "Check free times (shifts, leave, bookings)", writes: false },
    { value: "book_appointment", label: "Book an appointment in a free slot", writes: true },
    { value: "send_verification_code", label: "Send a one-time code to the member's registered mobile", writes: true },
    { value: "verify_code", label: "Check the code the caller reads out (needed before any private detail)", writes: false },
    { value: "membership_status", label: "Tell a verified member when their membership ends", writes: false },
    { value: "business_info", label: "Quote opening hours and membership prices from the business settings", writes: false },
    { value: "freeze_status", label: "Tell a member their freeze days used and left (verified callers only)", writes: false },
    { value: "my_appointments", label: "List the caller's own upcoming appointments (verified callers only)", writes: false },
    { value: "reschedule_appointment", label: "Move the caller's own appointment to a free slot (verified callers only)", writes: true },
    { value: "cancel_appointment", label: "Cancel the caller's own appointment (verified callers only)", writes: true },
    { value: "log_complaint", label: "Record a complaint as a task for the team", writes: true },
];

export interface CrmFieldsValue {
    operations: CrmOperation[];
    appointmentKind: string;
    appointmentMinutes: string;
    followUpUserId: string;
    followUpDueHours: string;
    waitMessage: string;
}

export const DEFAULT_CRM_FIELDS: CrmFieldsValue = {
    operations: ["find_customer", "create_lead", "create_follow_up"],
    appointmentKind: "trial",
    appointmentMinutes: "60",
    followUpUserId: "",
    followUpDueHours: "24",
    waitMessage: "One moment, booking that now.",
};

export function validateCrmFields(value: CrmFieldsValue): string | null {
    if (value.operations.length === 0) return "Turn on at least one thing the agent may do";
    const minutes = Number(value.appointmentMinutes);
    if (!Number.isInteger(minutes) || minutes < 15 || minutes > 480) return "Appointment length must be 15 to 480 minutes";
    const hours = Number(value.followUpDueHours);
    if (!Number.isInteger(hours) || hours < 1 || hours > 720) return "Follow-up due time must be 1 to 720 hours";
    if (!/^[a-z_]+$/.test(value.appointmentKind)) return "Pick what the agent books";
    return null;
}

export function crmFieldsFromDefinition(definition: unknown): CrmFieldsValue {
    const config = ((definition as { config?: Record<string, unknown> } | undefined)?.config ?? {}) as Record<string, unknown>;
    return {
        operations: (config.operations as CrmOperation[] | undefined) ?? [],
        appointmentKind: String(config.appointment_kind ?? "trial"),
        appointmentMinutes: String(config.appointment_minutes ?? 60),
        followUpUserId: config.follow_up_user_id != null ? String(config.follow_up_user_id) : "",
        followUpDueHours: String(config.follow_up_due_hours ?? 24),
        waitMessage: String(config.wait_message ?? ""),
    };
}

export function createCrmDefinition(value: CrmFieldsValue): CrmToolDefinition {
    return {
        schema_version: 1,
        type: "crm",
        config: {
            operations: value.operations,
            appointment_kind: value.appointmentKind,
            appointment_minutes: Number(value.appointmentMinutes),
            follow_up_user_id: value.followUpUserId ? Number(value.followUpUserId) : null,
            follow_up_due_hours: Number(value.followUpDueHours),
            wait_message: value.waitMessage.trim() || null,
        },
    };
}

/** Each CRM operation is opt-in. The agent only ever touches this organization's records,
 * and says something happened only when Ringent confirmed it. */
export function CrmFields({ value, onChange }: { value: CrmFieldsValue; onChange: (value: CrmFieldsValue) => void }) {
    const { meta } = useCrmMeta();
    const update = (patch: Partial<CrmFieldsValue>) => onChange({ ...value, ...patch });
    const toggle = (op: CrmOperation, on: boolean) =>
        update({ operations: on ? [...value.operations, op] : value.operations.filter((o) => o !== op) });
    const kinds = Array.from(new Set([...(meta?.appointment_kinds ?? []), value.appointmentKind, "appointment"]));
    const installed = meta?.templates.filter((t) => t.installed_version != null) ?? [];
    return (
        <div className="space-y-4">
            {installed.map((t) => (
                <div key={t.key} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-dashed p-3 text-sm">
                    <span>Suggested for {t.name}: {t.agent_operations.map(humanize).join(", ")}</span>
                    <button type="button" className="cursor-pointer font-medium underline"
                        onClick={() => update({
                            operations: t.agent_operations as CrmOperation[],
                            appointmentKind: t.appointment_kinds[0] ?? value.appointmentKind,
                        })}>
                        Use these
                    </button>
                </div>
            ))}
            <fieldset className="space-y-2">
                <legend className="mb-1 text-sm font-medium">What the agent may do</legend>
                {CRM_OPERATIONS.map((op) => (
                    <label key={op.value} className="flex min-h-9 cursor-pointer items-start gap-2 text-sm">
                        <input type="checkbox" className="mt-0.5 h-4 w-4" checked={value.operations.includes(op.value)}
                            onChange={(e) => toggle(op.value, e.target.checked)} />
                        <span>{op.label}{op.writes && <span className="text-muted-foreground"> · saves data</span>}</span>
                    </label>
                ))}
            </fieldset>
            {(value.operations.includes("check_availability") || value.operations.includes("book_appointment")) && (
                <div className="grid gap-3 sm:grid-cols-2">
                    <Field label="What it books" htmlFor="crm-kind">
                        <NativeSelect id="crm-kind" value={value.appointmentKind} onChange={(e) => update({ appointmentKind: e.target.value })}>
                            {kinds.map((k) => <option key={k} value={k}>{humanize(k)}</option>)}
                        </NativeSelect>
                    </Field>
                    <Field label="Length (minutes)" htmlFor="crm-min">
                        <Input id="crm-min" type="number" min={15} max={480} value={value.appointmentMinutes} onChange={(e) => update({ appointmentMinutes: e.target.value })} />
                    </Field>
                    {value.operations.includes("book_appointment") && (
                        <Field label="Said before booking" htmlFor="crm-wait" hint="Booking takes a few seconds; this keeps the caller from waiting in silence. Leave empty to say nothing." className="sm:col-span-2">
                            <Input id="crm-wait" value={value.waitMessage} maxLength={200} onChange={(e) => update({ waitMessage: e.target.value })} />
                        </Field>
                    )}
                </div>
            )}
            {value.operations.includes("create_follow_up") && (
                <div className="grid gap-3 sm:grid-cols-2">
                    <Field label="Follow-ups go to" htmlFor="crm-assignee" hint="Empty: whoever the customer is assigned to.">
                        <NativeSelect id="crm-assignee" value={value.followUpUserId} onChange={(e) => update({ followUpUserId: e.target.value })}>
                            <option value="">The customer&apos;s owner</option>
                            {meta?.members.map((m) => <option key={m.id} value={m.id}>{memberLabel(meta, m.id)}</option>)}
                        </NativeSelect>
                    </Field>
                    <Field label="Due after (hours)" htmlFor="crm-due">
                        <Input id="crm-due" type="number" min={1} max={720} value={value.followUpDueHours} onChange={(e) => update({ followUpDueHours: e.target.value })} />
                    </Field>
                </div>
            )}
            <div className="rounded-md bg-muted/50 p-3 text-xs text-muted-foreground">
                <Label className="text-xs">How it stays safe</Label>
                <p>The agent works only on your business&apos;s records, gets no phone numbers or payment details back, and a repeated request in a call does not save twice. Caller ID finds a record but is not proof of identity.</p>
            </div>
        </div>
    );
}
