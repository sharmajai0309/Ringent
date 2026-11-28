"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { createAppointmentApiV1CrmAppointmentsPost, getAvailabilityApiV1CrmAvailabilityGet } from "@/client/sdk.gen";
import type { ContactOut, SlotOut } from "@/client/types.gen";
import { ContactPicker } from "@/components/crm/ContactPicker";
import { Field, NativeSelect } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { crmLabel, formatTime, humanize, isoDay, useCrmMeta } from "@/lib/crm";
import { cn } from "@/lib/utils";

/** Book from real free slots (shifts minus leave minus bookings), or at a set time when
 * nobody's shift is involved. The server checks again and refuses a taken slot. */
export function BookAppointmentDialog({
    open,
    onOpenChange,
    contact: fixedContact,
    defaultKind,
    onBooked,
}: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    contact?: ContactOut | null;
    defaultKind?: string;
    onBooked: () => void;
}) {
    const { meta } = useCrmMeta();
    const timezone = useOrganizationTimezone();
    const [contact, setContact] = useState<ContactOut | null>(fixedContact ?? null);
    const [kind, setKind] = useState(defaultKind ?? meta?.appointment_kinds[0] ?? "appointment");
    const [day, setDay] = useState(isoDay(new Date(), timezone));
    const [minutes, setMinutes] = useState(60);
    const [staffId, setStaffId] = useState("");
    const [slots, setSlots] = useState<SlotOut[] | null>(null);
    const [slot, setSlot] = useState<SlotOut | null>(null);
    const [manualStart, setManualStart] = useState("");
    const [notes, setNotes] = useState("");
    const [saving, setSaving] = useState(false);
    const hasStaff = (meta?.staff.filter((s) => s.active).length ?? 0) > 0;

    useEffect(() => setContact(fixedContact ?? null), [fixedContact, open]);

    const findSlots = async () => {
        setSlot(null);
        const response = await getAvailabilityApiV1CrmAvailabilityGet({
            query: { day, days: 1, duration_minutes: minutes, staff_id: staffId ? [Number(staffId)] : undefined },
        });
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not load free times"));
            return;
        }
        setSlots(response.data ?? []);
    };

    const book = async () => {
        if (!contact) return;
        const start = slot ? new Date(slot.starts_at) : manualStart ? new Date(manualStart) : null;
        if (!start) return;
        setSaving(true);
        const response = await createAppointmentApiV1CrmAppointmentsPost({
            body: {
                contact_id: contact.id,
                kind,
                starts_at: start.toISOString(),
                ends_at: new Date(start.getTime() + minutes * 60000).toISOString(),
                staff_id: slot?.staff_id ?? null,
                notes: notes || null,
                title: `${humanize(kind)} with ${contact.name ?? "customer"}`,
            },
        });
        setSaving(false);
        if (response.error) {
            toast.error(detailFromError(response.error, "Could not book"));
            if (slot) void findSlots();
            return;
        }
        toast.success("Booked");
        onBooked();
        onOpenChange(false);
        setSlots(null);
        setSlot(null);
        setManualStart("");
        setNotes("");
    };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
                <DialogHeader>
                    <DialogTitle>Book an appointment</DialogTitle>
                    <DialogDescription>Times are in {timezone}. Only free times are offered.</DialogDescription>
                </DialogHeader>
                <div className="grid gap-3 sm:grid-cols-2">
                    <Field label={crmLabel(meta, "contact")} htmlFor="b-contact" className="sm:col-span-2">
                        {fixedContact ? (
                            <p className="text-sm font-medium">{fixedContact.name || fixedContact.phone}</p>
                        ) : (
                            <ContactPicker id="b-contact" value={contact} onChange={setContact} />
                        )}
                    </Field>
                    <Field label="What" htmlFor="b-kind">
                        <NativeSelect id="b-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
                            {(meta?.appointment_kinds ?? ["appointment"]).map((k) => <option key={k} value={k}>{humanize(k)}</option>)}
                        </NativeSelect>
                    </Field>
                    <Field label="Length" htmlFor="b-len">
                        <NativeSelect id="b-len" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
                            {[30, 45, 60, 90, 120].map((m) => <option key={m} value={m}>{m} minutes</option>)}
                        </NativeSelect>
                    </Field>
                    {hasStaff ? (
                        <>
                            <Field label="Day" htmlFor="b-day"><Input id="b-day" type="date" value={day} onChange={(e) => setDay(e.target.value)} /></Field>
                            <Field label={crmLabel(meta, "staff")} htmlFor="b-staff">
                                <NativeSelect id="b-staff" value={staffId} onChange={(e) => setStaffId(e.target.value)}>
                                    <option value="">Anyone free</option>
                                    {meta?.staff.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                                </NativeSelect>
                            </Field>
                            <div className="sm:col-span-2">
                                <Button type="button" variant="outline" onClick={findSlots}>Find free times</Button>
                            </div>
                            {slots !== null && (
                                <div className="sm:col-span-2" role="radiogroup" aria-label="Free times">
                                    {slots.length === 0 ? (
                                        <p className="text-sm text-muted-foreground">Nobody is free that day. Try another day, or check shifts in Workspace.</p>
                                    ) : (
                                        <div className="flex flex-wrap gap-2">
                                            {slots.map((s) => {
                                                const chosen = slot?.starts_at === s.starts_at && slot.staff_id === s.staff_id;
                                                return (
                                                    <button key={`${s.staff_id}-${s.starts_at}`} type="button" role="radio" aria-checked={chosen}
                                                        onClick={() => setSlot(s)}
                                                        className={cn("min-h-11 cursor-pointer rounded-lg border px-3 py-2 text-left text-sm transition-colors",
                                                            chosen ? "border-cta bg-cta/10 font-semibold" : "hover:bg-accent")}>
                                                        {formatTime(s.starts_at, timezone)}
                                                        <span className="block text-xs text-muted-foreground">{s.staff_name}</span>
                                                    </button>
                                                );
                                            })}
                                        </div>
                                    )}
                                </div>
                            )}
                        </>
                    ) : (
                        <Field label="Starts" htmlFor="b-start" hint="No staff with shifts yet, so any time can be booked." className="sm:col-span-2">
                            <Input id="b-start" type="datetime-local" value={manualStart} onChange={(e) => setManualStart(e.target.value)} />
                        </Field>
                    )}
                    <Field label="Notes" htmlFor="b-notes" className="sm:col-span-2">
                        <Textarea id="b-notes" value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={5000} rows={2} />
                    </Field>
                </div>
                <DialogFooter>
                    <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
                    <Button type="button" onClick={book} disabled={saving || !contact || !(slot || manualStart)}>
                        {saving ? "Booking…" : "Book"}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
