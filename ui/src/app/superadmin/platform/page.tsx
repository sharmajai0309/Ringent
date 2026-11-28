"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { client } from "@/client/client.gen";
import { Field, NativeSelect } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip, type StatusTone } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { formatDateTime } from "@/lib/dateTime";
import { api, rupees } from "@/lib/platform";

const P = "/superuser/platform";
const label = (s: string | null | undefined) => (s ?? "—").replace(/_/g, " ");

function useLoad<T>(path: string, query: Record<string, string | number | undefined> = {}) {
    const [data, setData] = useState<T | null>(null);
    const [error, setError] = useState<string | null>(null);
    const key = JSON.stringify(query);
    const load = useCallback(async () => {
        try { setData(await api<T>("GET", path, { query: JSON.parse(key) })); setError(null); }
        catch (e) { setError((e as Error).message); }
    }, [path, key]);
    useEffect(() => { void load(); }, [load]);
    return { data, error, reload: load };
}

function Problem({ error }: { error: string | null }) {
    return error ? <p role="alert" className="text-sm text-red-700 dark:text-red-400">{error}</p> : null;
}
function Loading() { return <div className="h-24 animate-pulse rounded-lg bg-muted" aria-busy />; }
function Stat({ label: l, value, hint }: { label: string; value: string | number; hint?: string }) {
    return <div className="rounded-lg border p-3"><p className="text-xs text-muted-foreground">{l}</p><p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>{hint && <p className="text-xs text-muted-foreground">{hint}</p>}</div>;
}

export default function PlatformPage() {
    return (
        <div className="container mx-auto space-y-6 p-6">
            <PageHeader title="Platform" description="Customers, plans, usage, support and pilots across every organization. Changes here are audited." />
            <Tabs defaultValue="overview">
                <TabsList className="flex-wrap">
                    {["overview", "customers", "plans", "support", "pilots"].map((t) => <TabsTrigger key={t} value={t} className="capitalize">{t}</TabsTrigger>)}
                </TabsList>
                <TabsContent value="overview" className="space-y-4"><Overview /></TabsContent>
                <TabsContent value="customers"><Customers /></TabsContent>
                <TabsContent value="plans"><Plans /></TabsContent>
                <TabsContent value="support"><Support /></TabsContent>
                <TabsContent value="pilots"><Pilots /></TabsContent>
            </Tabs>
        </div>
    );
}

// ---- overview ------------------------------------------------------------------------------
interface OverviewData {
    organizations: Record<string, number>; subscriptions: Record<string, number>; active_agents: number;
    calls_24h: { runs: number; failed: number }; calls_7d: { runs: number; failed: number };
    usage_30d: { call_minutes: number; estimated_cost_minor: number; provider_cost_minor: number; unpriced_events: number };
    failures: { webhooks: number; crm_sync: number; integrations: number };
}
interface Health { failure_rate_24h: number | null; managed_models_available: boolean; subscription_provider: string; organization_approval_required: boolean }
interface Failures { webhooks: { id: number; organization_id: number; webhook_name: string | null }[]; crm_sync: { id: number; organization_id: number; record_type: string; status: string; last_error: string | null }[]; integrations: { id: number; organization_id: number; provider: string; last_error: string | null }[] }

function Overview() {
    const o = useLoad<OverviewData>(`${P}/overview`); const h = useLoad<Health>(`${P}/health`); const f = useLoad<Failures>(`${P}/failures`);
    if (o.error) return <Problem error={o.error} />;
    if (!o.data) return <Loading />;
    const d = o.data;
    return (
        <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Stat label="Organizations" value={Object.values(d.organizations).reduce((a, b) => a + b, 0)} hint={Object.entries(d.organizations).map(([k, v]) => `${v} ${k}`).join(" · ")} />
                <Stat label="Subscriptions" value={Object.values(d.subscriptions).reduce((a, b) => a + b, 0)} hint={Object.entries(d.subscriptions).map(([k, v]) => `${v} ${label(k)}`).join(" · ") || "none yet"} />
                <Stat label="Active agents" value={d.active_agents} />
                <Stat label="Calls, 24 h" value={d.calls_24h.runs} hint={`${d.calls_24h.failed} failed · ${d.calls_7d.runs} in 7 days`} />
                <Stat label="Call minutes, 30 d" value={d.usage_30d.call_minutes} />
                <Stat label="Estimated cost, 30 d" value={rupees(d.usage_30d.estimated_cost_minor)} hint={d.usage_30d.unpriced_events ? `${d.usage_30d.unpriced_events} events with no rate` : "from Ringent's rates"} />
                <Stat label="Provider-reported, 30 d" value={rupees(d.usage_30d.provider_cost_minor)} hint="phone provider charges" />
                <Stat label="Failure rate, 24 h" value={h.data?.failure_rate_24h == null ? "—" : `${(h.data.failure_rate_24h * 100).toFixed(1)}%`} hint={h.data ? `voice ${h.data.managed_models_available ? "available" : "UNAVAILABLE"} · billing ${h.data.subscription_provider}` : undefined} />
            </div>
            <Card>
                <CardHeader><CardTitle>Failed work</CardTitle><CardDescription>Error text only; payloads and credentials are never shown.</CardDescription></CardHeader>
                <CardContent className="space-y-3 text-sm">
                    <Problem error={f.error} />
                    {f.data && f.data.webhooks.length + f.data.crm_sync.length + f.data.integrations.length === 0 && <p className="text-muted-foreground">Nothing has failed.</p>}
                    {f.data?.webhooks.map((w) => <p key={`w${w.id}`}>Webhook given up · org {w.organization_id} · {w.webhook_name ?? "unnamed"}</p>)}
                    {f.data?.crm_sync.map((j) => <p key={`j${j.id}`}>CRM sync {j.status} · org {j.organization_id} · {j.record_type} · {j.last_error ?? "no message"}</p>)}
                    {f.data?.integrations.map((c) => <p key={`c${c.id}`}>Integration in error · org {c.organization_id} · {c.provider} · {c.last_error ?? "no message"}</p>)}
                </CardContent>
            </Card>
        </>
    );
}

// ---- customers -----------------------------------------------------------------------------
interface OrgRow { id: number; name: string | null; provider_id: string; status: string; created_at: string; plan_code: string | null; subscription_status: string | null; pilot_stage: string | null }
function Customers() {
    const [search, setSearch] = useState(""); const [q, setQ] = useState(""); const [page, setPage] = useState(1);
    const { data, error, reload } = useLoad<{ items: OrgRow[]; total: number }>(`${P}/organizations`, { search: q || undefined, page });
    const plans = useLoad<{ code: string; name: string }[]>(`${P}/plans`);
    const [target, setTarget] = useState<OrgRow | null>(null); const [plan, setPlan] = useState("");
    async function assign() {
        if (!target || !plan) return;
        try { await api("POST", `${P}/organizations/${target.id}/subscription`, { body: { plan_code: plan } }); toast.success("Plan assigned"); setTarget(null); void reload(); }
        catch (e) { toast.error((e as Error).message); }
    }
    return (
        <Card>
            <CardHeader><CardTitle>Customers</CardTitle><CardDescription>To approve, suspend or restore an organization use <a className="underline" href="/superadmin/companies">Companies</a>.</CardDescription></CardHeader>
            <CardContent className="space-y-3">
                <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setPage(1); setQ(search.trim()); }}>
                    <Input aria-label="Search organizations" placeholder="Name or id" value={search} onChange={(e) => setSearch(e.target.value)} /><Button type="submit" variant="outline">Search</Button>
                </form>
                <Problem error={error} />
                {!data && !error && <Loading />}
                {data && data.items.length === 0 && <p className="text-sm text-muted-foreground">No organizations match.</p>}
                {data && data.items.length > 0 && (
                    <Table>
                        <TableHeader><TableRow><TableHead>Organization</TableHead><TableHead>Status</TableHead><TableHead>Plan</TableHead><TableHead>Pilot</TableHead><TableHead /></TableRow></TableHeader>
                        <TableBody>
                            {data.items.map((o) => (
                                <TableRow key={o.id}>
                                    <TableCell><span className="font-medium">{o.name ?? o.provider_id}</span><span className="block text-xs text-muted-foreground">#{o.id} · {formatDateTime(o.created_at, "UTC")}</span></TableCell>
                                    <TableCell><StatusChip tone={o.status === "approved" ? "success" : o.status === "suspended" || o.status === "rejected" ? "danger" : "warning"}>{o.status}</StatusChip></TableCell>
                                    <TableCell>{o.plan_code ? `${o.plan_code} · ${label(o.subscription_status)}` : "—"}</TableCell>
                                    <TableCell>{o.pilot_stage ?? "—"}</TableCell>
                                    <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => { setTarget(o); setPlan(""); }}>Set plan</Button></TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                )}
                {data && <div className="flex items-center justify-between text-sm text-muted-foreground"><span>{data.total} total</span><span className="flex gap-2"><Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button><Button size="sm" variant="outline" disabled={page * 25 >= data.total} onClick={() => setPage(page + 1)}>Next</Button></span></div>}
            </CardContent>
            <Dialog open={target !== null} onOpenChange={(v) => { if (!v) setTarget(null); }}>
                <DialogContent>
                    <DialogHeader><DialogTitle>Set plan for {target?.name ?? target?.provider_id}</DialogTitle><DialogDescription>Records an invoiced or complimentary plan. No payment is taken here.</DialogDescription></DialogHeader>
                    <Field label="Plan" htmlFor="assign-plan"><NativeSelect id="assign-plan" value={plan} onChange={(e) => setPlan(e.target.value)}><option value="">Choose</option>{plans.data?.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}</NativeSelect></Field>
                    <DialogFooter><Button variant="outline" onClick={() => setTarget(null)}>Cancel</Button><Button disabled={!plan} onClick={() => void assign()}>Assign</Button></DialogFooter>
                </DialogContent>
            </Dialog>
        </Card>
    );
}

// ---- plans ----------------------------------------------------------------------------------
interface PlanRow { code: string; name: string; description: string | null; price_minor: number | null; currency: string; interval: string; trial_days: number; limits: Record<string, unknown>; is_active: boolean }
function Plans() {
    const { data, error, reload } = useLoad<PlanRow[]>(`${P}/plans`);
    const [edit, setEdit] = useState<{ code: string; name: string; price: string; trial: string; agents: string; team: string; minutes: string; included: string; storage: string; integrations: string; active: boolean; isNew: boolean } | null>(null);
    const blank = { code: "", name: "", price: "", trial: "0", agents: "", team: "", minutes: "", included: "", storage: "", integrations: "", active: true, isNew: true };
    const num = (s: string) => (s.trim() === "" ? undefined : Number(s));
    function open(p?: PlanRow) {
        if (!p) return setEdit(blank);
        const l = p.limits as Record<string, number | string[] | undefined>;
        setEdit({ code: p.code, name: p.name, price: p.price_minor === null ? "" : String(p.price_minor / 100), trial: String(p.trial_days), agents: String(l.agents ?? ""), team: String(l.team_members ?? ""), minutes: String(l.call_minutes ?? ""), included: String(l.included_minutes ?? ""), storage: String(l.storage_mb ?? ""), integrations: Array.isArray(l.integrations) ? l.integrations.join(",") : "", active: p.is_active, isNew: false });
    }
    async function save() {
        if (!edit) return;
        const limits: Record<string, unknown> = {};
        for (const [k, v] of [["agents", edit.agents], ["team_members", edit.team], ["call_minutes", edit.minutes], ["included_minutes", edit.included], ["storage_mb", edit.storage]] as const) { const n = num(v); if (n !== undefined) limits[k] = n; }
        if (edit.integrations.trim()) limits.integrations = edit.integrations.split(",").map((s) => s.trim()).filter(Boolean);
        try {
            await api("PUT", `${P}/plans/${edit.code}`, { body: { name: edit.name, price_minor: edit.price.trim() === "" ? null : Math.round(Number(edit.price) * 100), trial_days: Number(edit.trial || 0), limits, is_active: edit.active } });
            toast.success("Plan saved"); setEdit(null); void reload();
        } catch (e) { toast.error((e as Error).message); }
    }
    const ok = edit && /^[A-Za-z0-9_-]{1,40}$/.test(edit.code) && edit.name.trim() !== "";
    return (
        <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-3"><div><CardTitle>Plans</CardTitle><CardDescription>Leave a limit empty for no limit. A plan with no price shows as &quot;price on request&quot;.</CardDescription></div><Button onClick={() => open()}>New plan</Button></CardHeader>
            <CardContent className="space-y-3">
                <Problem error={error} />
                {!data && !error && <Loading />}
                {data && data.length === 0 && <p className="text-sm text-muted-foreground">No plans yet. Organizations without a plan have no plan limits.</p>}
                {data?.map((p) => (
                    <div key={p.code} className="flex items-center justify-between gap-3 rounded-lg border p-3 text-sm">
                        <div><p className="font-medium">{p.name} <span className="text-muted-foreground">({p.code}){!p.is_active && " · inactive"}</span></p><p className="text-muted-foreground">{p.price_minor === null ? "Price on request" : `${rupees(p.price_minor, p.currency)} / ${p.interval}`} · trial {p.trial_days} d · {Object.entries(p.limits).map(([k, v]) => `${label(k)} ${Array.isArray(v) ? v.join("/") : String(v)}`).join(", ") || "no limits"}</p></div>
                        <Button size="sm" variant="outline" onClick={() => open(p)}>Edit</Button>
                    </div>
                ))}
            </CardContent>
            <Dialog open={edit !== null} onOpenChange={(v) => { if (!v) setEdit(null); }}>
                <DialogContent>
                    {edit && <>
                        <DialogHeader><DialogTitle>{edit.isNew ? "New plan" : `Edit ${edit.code}`}</DialogTitle><DialogDescription>Existing customers on this plan get the new limits at once.</DialogDescription></DialogHeader>
                        <div className="grid grid-cols-2 gap-3">
                            <Field label="Code" htmlFor="p-code"><Input id="p-code" disabled={!edit.isNew} value={edit.code} onChange={(e) => setEdit({ ...edit, code: e.target.value })} /></Field>
                            <Field label="Name" htmlFor="p-name"><Input id="p-name" value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
                            <Field label="Price per month (₹)" htmlFor="p-price"><Input id="p-price" inputMode="decimal" value={edit.price} onChange={(e) => setEdit({ ...edit, price: e.target.value })} /></Field>
                            <Field label="Trial days" htmlFor="p-trial"><Input id="p-trial" inputMode="numeric" value={edit.trial} onChange={(e) => setEdit({ ...edit, trial: e.target.value })} /></Field>
                            <Field label="Agents" htmlFor="p-agents"><Input id="p-agents" inputMode="numeric" value={edit.agents} onChange={(e) => setEdit({ ...edit, agents: e.target.value })} /></Field>
                            <Field label="Team members" htmlFor="p-team"><Input id="p-team" inputMode="numeric" value={edit.team} onChange={(e) => setEdit({ ...edit, team: e.target.value })} /></Field>
                            <Field label="Included minutes per period" htmlFor="p-inc" hint="Paid by the plan; more come from the wallet."><Input id="p-inc" inputMode="numeric" value={edit.included} onChange={(e) => setEdit({ ...edit, included: e.target.value })} /></Field>
                            <Field label="Hard cap on minutes (optional)" htmlFor="p-min"><Input id="p-min" inputMode="numeric" value={edit.minutes} onChange={(e) => setEdit({ ...edit, minutes: e.target.value })} /></Field>
                            <Field label="Storage (MB)" htmlFor="p-store"><Input id="p-store" inputMode="numeric" value={edit.storage} onChange={(e) => setEdit({ ...edit, storage: e.target.value })} /></Field>
                            <Field label="Integrations allowed" htmlFor="p-int" hint="Comma separated, e.g. zoho. Empty allows all." className="col-span-2"><Input id="p-int" value={edit.integrations} onChange={(e) => setEdit({ ...edit, integrations: e.target.value })} /></Field>
                        </div>
                        <DialogFooter><Button variant="outline" onClick={() => setEdit(null)}>Cancel</Button><Button disabled={!ok} onClick={() => void save()}>Save</Button></DialogFooter>
                    </>}
                </DialogContent>
            </Dialog>
        </Card>
    );
}

// ---- support ---------------------------------------------------------------------------------
interface TicketRow { id: number; organization_id: number; organization: string | null; subject: string; status: string; priority: string; category: string; created_at: string }
interface TicketDetail { id: number; subject: string; body: string; status: string; priority: string; context: Record<string, unknown>; notes: { id: number; author_kind: string; internal: boolean; body: string; created_at: string }[] }
const TONE: Record<string, StatusTone> = { open: "info", in_progress: "info", waiting_customer: "warning", resolved: "success", closed: "neutral" };
function Support() {
    const [status, setStatus] = useState(""); const [search, setSearch] = useState("");
    const { data, error, reload } = useLoad<{ items: TicketRow[]; total: number }>(`${P}/support/tickets`, { status: status || undefined, search: search || undefined });
    const [open, setOpen] = useState<TicketDetail | null>(null); const [note, setNote] = useState(""); const [internal, setInternal] = useState(true);
    async function show(id: number) { try { setOpen(await api<TicketDetail>("GET", `${P}/support/tickets/${id}`)); } catch (e) { toast.error((e as Error).message); } }
    async function patch(body: Record<string, string>) { if (!open) return; try { await api("PATCH", `${P}/support/tickets/${open.id}`, { body }); await show(open.id); void reload(); } catch (e) { toast.error((e as Error).message); } }
    async function addNote() { if (!open) return; try { await api("POST", `${P}/support/tickets/${open.id}/notes`, { body: { body: note, internal } }); setNote(""); await show(open.id); void reload(); } catch (e) { toast.error((e as Error).message); } }
    return (
        <Card>
            <CardHeader><CardTitle>Support requests</CardTitle><CardDescription>Customer text has secrets removed. Internal notes are never shown to the customer.</CardDescription></CardHeader>
            <CardContent className="space-y-3">
                <div className="flex gap-2"><Input aria-label="Search tickets" placeholder="Subject" value={search} onChange={(e) => setSearch(e.target.value)} /><NativeSelect aria-label="Status" className="w-48" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["open", "in_progress", "waiting_customer", "resolved", "closed"].map((s) => <option key={s} value={s}>{label(s)}</option>)}</NativeSelect></div>
                <Problem error={error} />
                {!data && !error && <Loading />}
                {data && data.items.length === 0 && <p className="text-sm text-muted-foreground">No requests.</p>}
                <ul className="divide-y">
                    {data?.items.map((t) => (
                        <li key={t.id}><button type="button" className="flex w-full items-center justify-between gap-3 py-3 text-left hover:bg-muted/50" onClick={() => void show(t.id)}>
                            <span className="min-w-0"><span className="block truncate font-medium">{t.subject}</span><span className="text-xs text-muted-foreground">{t.organization ?? `org ${t.organization_id}`} · {label(t.category)} · {t.priority} · {formatDateTime(t.created_at, "UTC")}</span></span>
                            <StatusChip tone={TONE[t.status] ?? "neutral"}>{label(t.status)}</StatusChip>
                        </button></li>
                    ))}
                </ul>
            </CardContent>
            <Dialog open={open !== null} onOpenChange={(v) => { if (!v) setOpen(null); }}>
                <DialogContent className="max-h-[85vh] overflow-y-auto">
                    {open && <>
                        <DialogHeader><DialogTitle>{open.subject}</DialogTitle><DialogDescription>Ticket #{open.id}</DialogDescription></DialogHeader>
                        <p className="whitespace-pre-wrap text-sm">{open.body}</p>
                        {Object.keys(open.context).length > 0 && <pre className="overflow-x-auto rounded bg-muted p-2 text-xs">{JSON.stringify(open.context, null, 2)}</pre>}
                        <div className="flex gap-2">
                            <NativeSelect aria-label="Ticket status" value={open.status} onChange={(e) => void patch({ status: e.target.value })}>{["open", "in_progress", "waiting_customer", "resolved", "closed"].map((s) => <option key={s} value={s}>{label(s)}</option>)}</NativeSelect>
                            <NativeSelect aria-label="Ticket priority" value={open.priority} onChange={(e) => void patch({ priority: e.target.value })}>{["low", "normal", "high", "urgent"].map((s) => <option key={s} value={s}>{s}</option>)}</NativeSelect>
                        </div>
                        <ol className="space-y-2">{open.notes.map((n) => <li key={n.id} className={`rounded-md p-2 text-sm ${n.internal ? "bg-amber-50 dark:bg-amber-950/30" : "border"}`}><p className="text-xs text-muted-foreground">{n.author_kind}{n.internal ? " · internal" : ""} · {formatDateTime(n.created_at, "UTC")}</p><p className="whitespace-pre-wrap">{n.body}</p></li>)}</ol>
                        <Textarea aria-label="Note" rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
                        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} /> Internal note (the customer will not see it)</label>
                        <Button disabled={note.trim() === ""} onClick={() => void addNote()}>{internal ? "Add internal note" : "Reply to customer"}</Button>
                    </>}
                </DialogContent>
            </Dialog>
        </Card>
    );
}

// ---- pilots -----------------------------------------------------------------------------------
interface PilotRow { organization_id: number; organization: string | null; template: string | null; stage: string; onboarding_percent: number; calls: number; answered: number; leads: number; appointments: number; call_minutes: number; open_issues: number; resolved_issues: number; feedback_items: number }
interface Item { id: number; organization_id: number; kind: string; title: string; body: string | null; severity: string; status: string }
function Pilots() {
    const { data, error, reload } = useLoad<PilotRow[]>(`${P}/pilots`); const items = useLoad<Item[]>(`${P}/pilot-items`);
    const [orgId, setOrgId] = useState(""); const [checklist, setChecklist] = useState<{ org: number; items: { key: string; title: string; done: boolean }[] } | null>(null);
    async function exportCsv() {
        try {
            const res = await client.get({ url: `/api/v1${P}/pilots/export.csv`, parseAs: "blob" });
            if (res.error !== undefined || !(res.data instanceof Blob)) throw new Error("Export failed");
            const url = URL.createObjectURL(res.data); const a = document.createElement("a");
            a.href = url; a.download = "pilot-summary.csv"; a.click(); URL.revokeObjectURL(url);
        } catch (e) { toast.error((e as Error).message); }
    }
    async function add() { try { await api("PUT", `${P}/pilots/${orgId}`, { body: { template: "gym", stage: "onboarding" } }); setOrgId(""); void reload(); toast.success("Pilot added"); } catch (e) { toast.error((e as Error).message); } }
    async function stage(id: number, s: string) { try { await api("PUT", `${P}/pilots/${id}`, { body: { stage: s } }); void reload(); } catch (e) { toast.error((e as Error).message); } }
    async function resolve(id: number) { try { await api("PATCH", `${P}/pilot-items/${id}`, { body: { status: "resolved" } }); void items.reload(); void reload(); } catch (e) { toast.error((e as Error).message); } }
    async function gym(id: number) { try { setChecklist({ org: id, ...(await api<{ items: { key: string; title: string; done: boolean }[] }>("GET", `${P}/pilots/${id}/gym-checklist`)) }); } catch (e) { toast.error((e as Error).message); } }
    return (
        <div className="space-y-4">
            <Card>
                <CardHeader className="flex flex-row items-start justify-between gap-3"><div><CardTitle>Pilot organizations</CardTitle><CardDescription>Numbers come from each organization&apos;s own calls and CRM, last 30 days. Nothing here is sample data.</CardDescription></div>
                    <Button variant="outline" onClick={() => void exportCsv()}>Export CSV</Button></CardHeader>
                <CardContent className="space-y-3">
                    <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void add(); }}><Input aria-label="Organization id" placeholder="Organization id" inputMode="numeric" value={orgId} onChange={(e) => setOrgId(e.target.value.trim())} /><Button type="submit" disabled={!/^\d+$/.test(orgId)}>Add as pilot</Button></form>
                    <Problem error={error} />
                    {!data && !error && <Loading />}
                    {data && data.length === 0 && <p className="text-sm text-muted-foreground">No pilot organizations yet.</p>}
                    {data && data.length > 0 && <Table><TableHeader><TableRow><TableHead>Organization</TableHead><TableHead>Stage</TableHead><TableHead className="text-right">Setup</TableHead><TableHead className="text-right">Calls</TableHead><TableHead className="text-right">Leads</TableHead><TableHead className="text-right">Issues open</TableHead><TableHead /></TableRow></TableHeader><TableBody>
                        {data.map((p) => <TableRow key={p.organization_id}>
                            <TableCell>{p.organization ?? `#${p.organization_id}`}</TableCell>
                            <TableCell><NativeSelect aria-label="Stage" className="w-32" value={p.stage} onChange={(e) => void stage(p.organization_id, e.target.value)}>{["invited", "onboarding", "live", "paused", "ended"].map((s) => <option key={s} value={s}>{s}</option>)}</NativeSelect></TableCell>
                            <TableCell className="text-right tabular-nums">{p.onboarding_percent}%</TableCell><TableCell className="text-right tabular-nums">{p.calls}</TableCell><TableCell className="text-right tabular-nums">{p.leads}</TableCell><TableCell className="text-right tabular-nums">{p.open_issues}</TableCell>
                            <TableCell className="text-right"><Button size="sm" variant="outline" onClick={() => void gym(p.organization_id)}>Gym checklist</Button></TableCell></TableRow>)}
                    </TableBody></Table>}
                </CardContent>
            </Card>
            {checklist && <Card><CardHeader><CardTitle>Gym pilot checklist · org {checklist.org}</CardTitle><CardDescription>Ticked only when the data for the step exists.</CardDescription></CardHeader><CardContent><ul className="space-y-1 text-sm">{checklist.items.map((i) => <li key={i.key} className={i.done ? "text-muted-foreground" : ""}>{i.done ? "✓" : "○"} {i.title}</li>)}</ul></CardContent></Card>}
            <Card>
                <CardHeader><CardTitle>Feedback and issues</CardTitle></CardHeader>
                <CardContent>
                    <Problem error={items.error} />
                    {items.data && items.data.length === 0 && <p className="text-sm text-muted-foreground">Nothing reported yet.</p>}
                    <ul className="divide-y text-sm">{items.data?.map((i) => <li key={i.id} className="flex items-center justify-between gap-3 py-2"><span className="min-w-0"><span className="font-medium">{i.title}</span><span className="block text-xs text-muted-foreground">org {i.organization_id} · {i.kind} · {i.severity} · {label(i.status)}</span></span>{i.status !== "resolved" && i.kind === "issue" && <Button size="sm" variant="outline" onClick={() => void resolve(i.id)}>Resolve</Button>}</li>)}</ul>
                </CardContent>
            </Card>
        </div>
    );
}
