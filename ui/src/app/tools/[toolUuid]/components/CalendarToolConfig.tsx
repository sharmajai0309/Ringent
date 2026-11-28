"use client";

import { CredentialSelector } from "@/components/http";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export interface CalendarFieldsValue {
    credentialUuid: string;
    eventTypeId: string;
    timezone: string;
    fallbackEmail: string;
}

export const DEFAULT_CALENDAR_FIELDS: CalendarFieldsValue = {
    credentialUuid: "",
    eventTypeId: "",
    timezone: "Asia/Kolkata",
    fallbackEmail: "",
};

/** Returns an error message, or null when the fields can be saved. */
export function validateCalendarFields(value: CalendarFieldsValue): string | null {
    if (!value.credentialUuid) {
        return "Choose the credential that holds your Cal.com API key";
    }
    if (!/^\d+$/.test(value.eventTypeId.trim()) || Number(value.eventTypeId) <= 0) {
        return "Enter the Cal.com event type ID (a number)";
    }
    if (!value.timezone.trim()) {
        return "Enter a timezone, e.g. Asia/Kolkata";
    }
    if (value.fallbackEmail.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value.fallbackEmail.trim())) {
        return "Fallback email is not a valid email address";
    }
    return null;
}

/** Cal.com settings shared by the create dialog and the tool page. */
export function CalendarFields({
    value,
    onChange,
}: {
    value: CalendarFieldsValue;
    onChange: (value: CalendarFieldsValue) => void;
}) {
    const update = (patch: Partial<CalendarFieldsValue>) => onChange({ ...value, ...patch });
    return (
        <div className="space-y-4">
            <CredentialSelector
                value={value.credentialUuid}
                onChange={(credentialUuid) => update({ credentialUuid })}
                label="Cal.com API key"
                placeholder="Select your Cal.com credential"
                description="A Bearer Token credential holding your Cal.com API key (Cal.com > Settings > Developer > API keys)."
            />
            <div className="grid gap-2">
                <Label htmlFor="calendar-event-type">Event type ID</Label>
                <Input
                    id="calendar-event-type"
                    inputMode="numeric"
                    value={value.eventTypeId}
                    onChange={(e) => update({ eventTypeId: e.target.value.replace(/\D/g, "") })}
                    placeholder="e.g. 1234567"
                />
                <p className="text-xs text-muted-foreground">
                    The event type the agent books, e.g. &quot;30 min consultation&quot;. Its ID is the number in the event type&apos;s URL in Cal.com.
                </p>
            </div>
            <div className="grid gap-2">
                <Label htmlFor="calendar-timezone">Timezone</Label>
                <Input
                    id="calendar-timezone"
                    value={value.timezone}
                    onChange={(e) => update({ timezone: e.target.value })}
                    placeholder="Asia/Kolkata"
                />
            </div>
            <div className="grid gap-2">
                <Label htmlFor="calendar-fallback-email">Fallback email (optional)</Label>
                <Input
                    id="calendar-fallback-email"
                    type="email"
                    value={value.fallbackEmail}
                    onChange={(e) => update({ fallbackEmail: e.target.value })}
                    placeholder="bookings@yourbusiness.com"
                />
                <p className="text-xs text-muted-foreground">
                    Cal.com needs an attendee email. If set, phone callers who don&apos;t share one are booked under this address; otherwise the agent asks for their email.
                </p>
            </div>
        </div>
    );
}
