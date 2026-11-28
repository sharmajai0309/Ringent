"use client";

import { ArrowLeft, CalendarCheck, CreditCard, Pause, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { checkInApiV1CrmGymAttendancePost, endFreezeApiV1CrmGymFreezesFreezeIdEndPost, memberAttendanceApiV1CrmGymMembersContactIdAttendanceGet, memberDetailApiV1CrmGymMembersContactIdGet, membershipDetailApiV1CrmGymMembershipsMembershipIdGet } from "@/client/sdk.gen";
import { ActivityFeed } from "@/components/crm/ActivityFeed";
import { StatTile } from "@/components/crm/fields";
import { type DialogKind, MembershipDialogs } from "@/components/crm/gym/MembershipDialogs";
import { DataTable, day, SectionCard, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { formatMoney, humanize } from "@/lib/crm";
import type { MemberDetail, MembershipCard, MembershipDetail, Payment } from "@/lib/gym";

function Calendar({ contactId }: { contactId: number }) {
    const [month, setMonth] = useState(() => new Date().toLocaleDateString("en-CA").slice(0, 7));
    const { data, loading } = useLoad(async () => unwrap(await memberAttendanceApiV1CrmGymMembersContactIdAttendanceGet({ path: { contact_id: contactId }, query: { month } }), "Could not load attendance") as { days_in_month: number; attended_days: string[]; absent_sessions: string[] }, [contactId, month]);
    const [y, m] = month.split("-").map(Number);
    const lead = (new Date(y, m - 1, 1).getDay() + 6) % 7; // Monday first
    const present = new Set((data?.attended_days ?? []).map((d) => Number(d.slice(8, 10))));
    const absent = new Set((data?.absent_sessions ?? []).map((d) => new Date(d).getDate()));
    const shift = (n: number) => setMonth(new Date(y, m - 1 + n, 1).toLocaleDateString("en-CA").slice(0, 7));
    return (
        <div className="space-y-3" aria-busy={loading || undefined}>
            <div className="flex items-center justify-between">
                <Button size="sm" variant="outline" onClick={() => shift(-1)} aria-label="Previous month">‹</Button>
                <p className="font-medium">{new Date(y, m - 1, 1).toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</p>
                <Button size="sm" variant="outline" onClick={() => shift(1)} aria-label="Next month">›</Button>
            </div>
            <div className="grid grid-cols-7 gap-1 text-center text-xs" role="grid" aria-label="Attendance calendar">
                {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => <div key={i} className="text-muted-foreground">{d}</div>)}
                {Array.from({ length: lead }, (_, i) => <div key={`b${i}`} />)}
                {Array.from({ length: data?.days_in_month ?? 30 }, (_, i) => {
                    const n = i + 1;
                    const came = present.has(n), missed = absent.has(n);
                    return <div key={n} role="gridcell" title={came ? "Attended" : missed ? "Missed a booked session" : ""} className={`rounded-md py-2 ${came ? "bg-green-100 font-semibold text-green-900 dark:bg-green-950/60 dark:text-green-300" : missed ? "bg-amber-100 text-amber-900 dark:bg-amber-950/60 dark:text-amber-300" : "bg-muted/40"}`}>{n}</div>;
                })}
            </div>
            <p className="text-xs text-muted-foreground">Green = came in. Amber = missed a session they had booked. An absence never changes the membership end date; only an approved freeze does.</p>
        </div>
    );
}

function MembershipBlock({ card, current, canManage, canSettings, onAct, reload }: { card: MembershipCard; current: boolean; canManage: boolean; canSettings: boolean; onAct: (k: DialogKind, id: number) => void; reload: () => void }) {
    const [open, setOpen] = useState(false);
    const { data } = useLoad<MembershipDetail | null>(async () => (open ? (unwrap(await membershipDetailApiV1CrmGymMembershipsMembershipIdGet({ path: { membership_id: card.id } }), "") as MembershipDetail) : null), [open, card.id]);
    const endFreeze = async (id: number) => {
        const r = await endFreezeApiV1CrmGymFreezesFreezeIdEndPost({ path: { freeze_id: id } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not end the freeze"));
        toast.success("Freeze ended");
        reload();
    };
    const live = card.state !== "cancelled";
    return (
        <div className="rounded-lg border p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                    <p className="font-medium">{card.plan_name ?? "Membership"} {current && <span className="ml-1 text-xs text-muted-foreground">(current)</span>}</p>
                    <p className="text-sm text-muted-foreground">{day(card.starts_on)} to {day(card.ends_on)}{card.original_ends_on && card.original_ends_on !== card.ends_on ? ` (bought till ${day(card.original_ends_on)})` : ""}</p>
                </div>
                <div className="flex items-center gap-2"><State value={card.state} />{card.payment_status ? <State value={card.payment_status} /> : null}</div>
            </div>
            {card.price !== undefined && card.price !== null && <p className="mt-2 text-sm">Price {formatMoney(card.price)} · paid {formatMoney(card.paid)} · due <span className={Number(card.due) > 0 ? "font-semibold" : ""}>{formatMoney(card.due)}</span></p>}
            <div className="mt-3 flex flex-wrap gap-2">
                {live && canManage && <Button size="sm" variant="outline" onClick={() => onAct("renew", card.id)}><RefreshCw className="h-3.5 w-3.5" /> Renew</Button>}
                {live && canManage && <Button size="sm" variant="outline" onClick={() => onAct("freeze", card.id)}><Pause className="h-3.5 w-3.5" /> Freeze</Button>}
                {live && canSettings && <Button size="sm" variant="outline" onClick={() => onAct("extend", card.id)}>Extend</Button>}
                {live && canSettings && <Button size="sm" variant="ghost" onClick={() => onAct("cancel", card.id)}>Cancel</Button>}
                {card.price !== undefined && card.price !== null && <Button size="sm" variant="outline" onClick={() => onAct("payment", card.id)}><CreditCard className="h-3.5 w-3.5" /> Payment</Button>}
                <Button size="sm" variant="ghost" onClick={() => setOpen((v) => !v)}>{open ? "Hide history" : "History and freezes"}</Button>
            </div>
            {open && data && (
                <div className="mt-4 grid gap-4 md:grid-cols-2">
                    <div>
                        <p className="mb-1 text-sm font-medium">Freezes (allowance {data.freeze_allowance.allowance_days}, used {data.freeze_allowance.used_days})</p>
                        {data.freezes.length === 0 ? <p className="text-sm text-muted-foreground">None.</p> : (
                            <ul className="space-y-2 text-sm">
                                {data.freezes.map((f) => (
                                    <li key={f.id} className="flex items-center justify-between gap-2">
                                        <span>{day(f.starts_on)} to {day(f.ends_on)} · {f.days} day(s)<span className="block text-xs text-muted-foreground">{f.reason ?? ""}</span></span>
                                        <span className="flex items-center gap-2"><State value={f.status} />{canManage && (f.status === "approved" || f.status === "requested") && <Button size="sm" variant="ghost" onClick={() => void endFreeze(f.id)}>{f.status === "approved" ? "End" : "Cancel"}</Button>}</span>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </div>
                    <div>
                        <p className="mb-1 text-sm font-medium">History</p>
                        <ul className="space-y-1 text-sm">{data.history.map((h) => <li key={h.id}><span className="text-muted-foreground">{new Date(h.created_at).toLocaleDateString("en-IN")}</span> · {h.summary}</li>)}</ul>
                    </div>
                </div>
            )}
        </div>
    );
}

export default function MemberPage() {
    const { contactId } = useParams<{ contactId: string }>();
    const id = Number(contactId);
    const { can } = usePermissions();
    const [dialog, setDialog] = useState<{ kind: DialogKind; membershipId: number } | null>(null);
    const { data, error, loading, reload } = useLoad<MemberDetail>(async () => unwrap(await memberDetailApiV1CrmGymMembersContactIdGet({ path: { contact_id: id } }), "Could not load this member") as MemberDetail, [id]);

    const checkIn = async () => {
        const r = await checkInApiV1CrmGymAttendancePost({ body: { contact_id: id } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not check in"));
        toast.success("Checked in");
        reload();
    };

    if (error) return <div role="alert" className="rounded-lg border border-destructive/30 p-6 text-sm">{error} <Link className="underline" href="/crm/gym/members">Back to members</Link></div>;
    if (loading && !data) return <div className="space-y-3" aria-busy><div className="h-10 w-64 animate-pulse rounded bg-muted" /><div className="h-48 animate-pulse rounded-xl bg-muted" /></div>;
    if (!data) return null;
    const current = data.memberships.find((m) => m.id === data.current_membership_id) ?? null;
    const canManage = can("crm.contacts.manage"), canSettings = can("crm.settings.manage");

    return (
        <div className="space-y-6">
            <Link href="/crm/gym/members" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-4 w-4" /> Members</Link>
            <PageHeader
                title={data.name ?? data.phone ?? "Member"}
                description={<span>{data.member_code ?? "No member ID"} · {data.phone ?? "no phone"}{data.email ? ` · ${data.email}` : ""}</span>}
                actions={<>
                    {current && <State value={current.state} />}
                    {can("crm.activities.manage") && <Button size="sm" variant="outline" onClick={() => void checkIn()}><CalendarCheck className="h-4 w-4" /> Check in</Button>}
                    {canManage && current && current.state !== "cancelled" && <Button size="sm" onClick={() => setDialog({ kind: "renew", membershipId: current.id })}><RefreshCw className="h-4 w-4" /> Renew</Button>}
                </>}
            />
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <StatTile label="Visits, last 30 days" value={data.attendance.visits_last_30_days} />
                <StatTile label="Total visits" value={data.attendance.visits_total} hint={data.attendance.last_visit ? `last ${new Date(data.attendance.last_visit).toLocaleDateString("en-IN")}` : "none yet"} />
                <StatTile label="Missed sessions" value={data.attendance.absences} />
                <StatTile label="Freeze days left" value={data.freeze_allowance ? data.freeze_allowance.remaining_days : "—"} hint={data.freeze_allowance ? `of ${data.freeze_allowance.allowance_days}` : undefined} />
            </div>
            <Tabs defaultValue="overview">
                <TabsList className="flex-wrap">
                    <TabsTrigger value="overview">Overview</TabsTrigger>
                    <TabsTrigger value="memberships">Memberships</TabsTrigger>
                    <TabsTrigger value="attendance">Attendance</TabsTrigger>
                    {data.payments !== null && <TabsTrigger value="payments">Payments</TabsTrigger>}
                    <TabsTrigger value="activity">Activity</TabsTrigger>
                </TabsList>
                <TabsContent value="overview" className="mt-4 grid gap-4 md:grid-cols-2">
                    <SectionCard title="Profile">
                        <dl className="grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
                            <dt className="text-muted-foreground">Joined</dt><dd>{day(data.joined_on)}</dd>
                            <dt className="text-muted-foreground">Trainer</dt><dd>{data.trainer?.name ?? "Not assigned"}</dd>
                            <dt className="text-muted-foreground">Address</dt><dd>{data.address ?? "—"}</dd>
                            <dt className="text-muted-foreground">Emergency contact</dt><dd>{data.emergency_contact_name ? `${data.emergency_contact_name} · ${data.emergency_contact_phone ?? ""}` : "—"}</dd>
                            <dt className="text-muted-foreground">Notes</dt><dd>{data.notes ?? "—"}</dd>
                        </dl>
                    </SectionCard>
                    <SectionCard title="Coming up">
                        <ul className="space-y-1 text-sm">
                            {data.appointments.filter((a) => a.status === "booked").map((a) => <li key={a.id}>{humanize(a.kind)} · {new Date(a.starts_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</li>)}
                            {data.follow_ups.filter((t) => t.status === "open").map((t) => <li key={t.id}>Follow-up: {t.title}{t.due_at ? ` · due ${new Date(t.due_at).toLocaleDateString("en-IN")}` : ""}</li>)}
                            {data.appointments.every((a) => a.status !== "booked") && data.follow_ups.every((t) => t.status !== "open") && <li className="text-muted-foreground">Nothing scheduled.</li>}
                        </ul>
                    </SectionCard>
                </TabsContent>
                <TabsContent value="memberships" className="mt-4 space-y-3">
                    {data.memberships.length === 0 ? <p className="text-sm text-muted-foreground">No membership yet. Add one from Memberships or renew once a plan exists.</p> : data.memberships.map((m) => (
                        <MembershipBlock key={m.id} card={m} current={m.id === data.current_membership_id} canManage={canManage} canSettings={canSettings} onAct={(kind, membershipId) => setDialog({ kind, membershipId })} reload={reload} />
                    ))}
                </TabsContent>
                <TabsContent value="attendance" className="mt-4"><SectionCard title="Attendance calendar"><Calendar contactId={id} /></SectionCard></TabsContent>
                {data.payments !== null && (
                    <TabsContent value="payments" className="mt-4">
                        <SectionCard title="Payments" description="What this member paid the gym.">
                            <DataTable<Payment> caption="Payments" columns={[
                                { key: "d", header: "Date", cell: (p) => day(p.paid_on) },
                                { key: "k", header: "Type", cell: (p) => humanize(p.kind) },
                                { key: "a", header: "Amount", cell: (p) => <span className={p.kind === "refund" ? "text-destructive" : ""}>{p.kind === "refund" ? "−" : ""}{formatMoney(p.amount)}</span> },
                                { key: "m", header: "Method", cell: (p) => humanize(p.method) },
                                { key: "r", header: "Reference", cell: (p) => p.reference ?? "—", hideBelow: "md" },
                            ]} rows={data.payments} rowKey={(p) => p.id} empty={{ icon: CreditCard, title: "No payments recorded" }} />
                        </SectionCard>
                    </TabsContent>
                )}
                <TabsContent value="activity" className="mt-4"><ActivityFeed contactId={id} showFilter={false} /></TabsContent>
            </Tabs>
            <MembershipDialogs
                kind={dialog?.kind ?? null}
                membershipId={dialog?.membershipId ?? 0}
                contactId={id}
                allowance={data.freeze_allowance}
                canApproveNow={canSettings}
                onClose={() => setDialog(null)}
                onDone={reload}
            />
        </div>
    );
}
