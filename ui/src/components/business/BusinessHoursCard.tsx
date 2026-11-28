"use client";

import { Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { getHoursApiV1BusinessesBusinessIdHoursGet, putHoursApiV1BusinessesBusinessIdHoursPut } from "@/client/sdk.gen";
import type { Holiday, Hours } from "@/client/types.gen";
import { SectionCard } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";

export const DAYS = [["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"], ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"]] as const;
type Shift = { start: string; end: string };
type Day = { set: boolean; open: boolean; shifts: Shift[] };
type HolidayRow = { day: string; until: string; closed: boolean; shifts: Shift[]; note: string };

const parse = (text: string | undefined): Shift[] =>
    !text || text === "closed" ? [] : text.split(",").map((r) => { const [start, end] = r.split("-"); return { start, end }; });
const join = (shifts: Shift[]) => shifts.map((s) => `${s.start}-${s.end}`).join(",");

/** The same rules the server applies: each shift closes after it opens, and shifts of one day do not overlap. */
export function shiftProblem(shifts: Shift[]): string | null {
    if (shifts.some((s) => !s.start || !s.end)) return "Fill in both times.";
    if (shifts.some((s) => s.end <= s.start)) return "A shift must close after it opens (same day).";
    const sorted = [...shifts].sort((a, b) => a.start.localeCompare(b.start));
    for (let i = 1; i < sorted.length; i++) if (sorted[i].start < sorted[i - 1].end) return "Two shifts overlap.";
    return null;
}

function fromServer(h: Hours): { days: Record<string, Day>; holidays: HolidayRow[] } {
    const days: Record<string, Day> = {};
    for (const [key] of DAYS) {
        const text = h.hours?.[key];
        days[key] = { set: text !== undefined, open: !!text && text !== "closed", shifts: text && text !== "closed" ? parse(text) : [{ start: "06:00", end: "22:00" }] };
    }
    const holidays = (h.holidays ?? []).map((x: Holiday) => ({
        day: x.day, until: x.until ?? "", closed: !x.hours || x.hours === "closed", shifts: x.hours && x.hours !== "closed" ? parse(x.hours) : [{ start: "08:00", end: "12:00" }], note: x.note ?? "",
    }));
    return { days, holidays };
}

function ShiftsEditor({ shifts, onChange, disabled, label }: { shifts: Shift[]; onChange: (s: Shift[]) => void; disabled: boolean; label: string }) {
    return (
        <div className="flex flex-wrap items-center gap-2">
            {shifts.map((s, i) => (
                <span key={i} className="flex items-center gap-1">
                    <Input type="time" aria-label={`${label} shift ${i + 1} opens`} className="w-28" value={s.start} disabled={disabled} onChange={(e) => onChange(shifts.map((x, j) => (j === i ? { ...x, start: e.target.value } : x)))} />
                    <span aria-hidden>–</span>
                    <Input type="time" aria-label={`${label} shift ${i + 1} closes`} className="w-28" value={s.end} disabled={disabled} onChange={(e) => onChange(shifts.map((x, j) => (j === i ? { ...x, end: e.target.value } : x)))} />
                    {shifts.length > 1 && !disabled && <Button type="button" size="icon" variant="ghost" aria-label={`Remove ${label} shift ${i + 1}`} onClick={() => onChange(shifts.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></Button>}
                </span>
            ))}
            {!disabled && shifts.length < 4 && <Button type="button" size="sm" variant="ghost" onClick={() => onChange([...shifts, { start: "", end: "" }])}><Plus className="h-3.5 w-3.5" /> Shift</Button>}
        </div>
    );
}

/** Weekly opening hours and holidays of one business. The phone agent quotes exactly what is saved here. */
export function BusinessHoursCard({ businessId }: { businessId: number }) {
    const { can } = usePermissions();
    const editable = can("settings.manage");
    const [days, setDays] = useState<Record<string, Day> | null>(null);
    const [holidays, setHolidays] = useState<HolidayRow[]>([]);
    const [timezone, setTimezone] = useState<string | null>(null);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const apply = (h: Hours) => { const v = fromServer(h); setDays(v.days); setHolidays(v.holidays); setTimezone(h.timezone ?? null); };
    useEffect(() => {
        void (async () => {
            const r = await getHoursApiV1BusinessesBusinessIdHoursGet({ path: { business_id: businessId } });
            if (r.data) apply(r.data); else setError(detailFromError(r.error, "Could not load the opening hours"));
        })();
    }, [businessId]);

    if (!days) return <SectionCard title="Opening hours">{error ? <p role="alert" className="text-sm text-destructive">{error}</p> : <div className="h-24 animate-pulse rounded bg-muted" />}</SectionCard>;

    const problems = [
        ...DAYS.flatMap(([k, name]) => (days[k].set && days[k].open && shiftProblem(days[k].shifts) ? [`${name}: ${shiftProblem(days[k].shifts)}`] : [])),
        ...holidays.flatMap((h, i) => {
            const p: string[] = [];
            if (!h.day) p.push(`Holiday ${i + 1}: choose a date.`);
            if (h.until && h.until < h.day) p.push(`Holiday ${i + 1}: the last day is before the first.`);
            if (!h.closed && shiftProblem(h.shifts)) p.push(`Holiday ${i + 1}: ${shiftProblem(h.shifts)}`);
            return p;
        }),
    ];

    const save = async () => {
        setSaving(true);
        setError(null);
        const hours: Record<string, string> = {};
        for (const [k] of DAYS) if (days[k].set) hours[k] = days[k].open ? join(days[k].shifts) : "closed";
        const body = { hours, holidays: holidays.map((h) => ({ day: h.day, until: h.until || null, hours: h.closed ? "closed" : join(h.shifts), note: h.note || null })) };
        const r = await putHoursApiV1BusinessesBusinessIdHoursPut({ path: { business_id: businessId }, body });
        setSaving(false);
        if (!r.data) return setError(detailFromError(r.error, "Could not save the opening hours"));
        apply(r.data); // show what the server stored, not what was typed
        toast.success("Opening hours saved");
    };

    const setDay = (k: string, d: Partial<Day>) => setDays({ ...days, [k]: { ...days[k], ...d } });
    const setHoliday = (i: number, h: Partial<HolidayRow>) => setHolidays(holidays.map((x, j) => (j === i ? { ...x, ...h } : x)));

    return (
        <SectionCard title="Opening hours" description={`What the phone agent tells callers. Times are in ${timezone ?? "the business's time zone"}. A day that is not set is "not set" to the agent, never guessed.`}>
            <div className="space-y-2">
                {DAYS.map(([k, name]) => (
                    <div key={k} className="flex flex-wrap items-center gap-3 border-b pb-2 last:border-0">
                        <span className="w-24 text-sm font-medium">{name}</span>
                        {!days[k].set ? (
                            editable ? <Button size="sm" variant="outline" onClick={() => setDay(k, { set: true, open: true })}>Set hours</Button> : <span className="text-sm text-muted-foreground">Not set</span>
                        ) : (
                            <>
                                <label className="flex items-center gap-2 text-sm">
                                    <Switch checked={days[k].open} disabled={!editable} onCheckedChange={(v) => setDay(k, { open: v })} aria-label={`${name} open`} />
                                    {days[k].open ? "Open" : "Closed"}
                                </label>
                                {days[k].open && <ShiftsEditor label={name} shifts={days[k].shifts} disabled={!editable} onChange={(s) => setDay(k, { shifts: s })} />}
                            </>
                        )}
                    </div>
                ))}
            </div>

            <div className="mt-6">
                <div className="mb-2 flex items-center justify-between">
                    <h3 className="text-sm font-semibold">Holidays and closures</h3>
                    {editable && <Button size="sm" variant="outline" onClick={() => setHolidays([...holidays, { day: "", until: "", closed: true, shifts: [{ start: "08:00", end: "12:00" }], note: "" }])}><Plus className="h-3.5 w-3.5" /> Add</Button>}
                </div>
                {holidays.length === 0 && <p className="text-sm text-muted-foreground">No holidays. On a holiday its hours replace the weekly hours.</p>}
                <ul className="space-y-3">
                    {holidays.map((h, i) => (
                        <li key={i} className="flex flex-wrap items-center gap-2 rounded-lg border p-3">
                            <Input type="date" aria-label={`Holiday ${i + 1} date`} className="w-40" value={h.day} disabled={!editable} onChange={(e) => setHoliday(i, { day: e.target.value })} />
                            <Input type="date" aria-label={`Holiday ${i + 1} last day (optional)`} className="w-40" value={h.until} disabled={!editable} onChange={(e) => setHoliday(i, { until: e.target.value })} />
                            <label className="flex items-center gap-2 text-sm">
                                <Switch checked={h.closed} disabled={!editable} onCheckedChange={(v) => setHoliday(i, { closed: v })} aria-label={`Holiday ${i + 1} closed`} />
                                {h.closed ? "Closed" : "Special hours"}
                            </label>
                            {!h.closed && <ShiftsEditor label={`Holiday ${i + 1}`} shifts={h.shifts} disabled={!editable} onChange={(s) => setHoliday(i, { shifts: s })} />}
                            <Input aria-label={`Holiday ${i + 1} note`} placeholder="Reason (e.g. Diwali)" className="w-48" value={h.note} disabled={!editable} maxLength={120} onChange={(e) => setHoliday(i, { note: e.target.value })} />
                            {editable && <Button size="icon" variant="ghost" aria-label={`Delete holiday ${i + 1}`} onClick={() => setHolidays(holidays.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></Button>}
                        </li>
                    ))}
                </ul>
            </div>

            {problems.length > 0 && <ul role="alert" className="mt-4 list-disc pl-5 text-sm text-destructive">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
            {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
            {editable && <div className="mt-4"><Button onClick={() => void save()} disabled={saving || problems.length > 0}>{saving ? "Saving…" : "Save opening hours"}</Button></div>}
        </SectionCard>
    );
}
