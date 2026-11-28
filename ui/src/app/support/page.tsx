"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { Field, NativeSelect } from "@/components/crm/fields";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip, type StatusTone } from "@/components/ui/status-chip";
import { Textarea } from "@/components/ui/textarea";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { formatDateTime } from "@/lib/dateTime";
import { api } from "@/lib/platform";
import { FAQ_TOPICS, SUPPORT_FAQ } from "@/lib/supportFaq";

interface Note { id: number; author_kind: string; body: string; created_at: string }
interface Ticket { id: number; subject: string; body: string; status: string; priority: string; category: string; workflow_run_id: number | null; context: Record<string, unknown>; created_at: string; updated_at: string; notes: Note[] }

const TONE: Record<string, StatusTone> = { open: "info", in_progress: "info", waiting_customer: "warning", resolved: "success", closed: "neutral" };
const PRIORITY_TONE: Record<string, StatusTone> = { urgent: "danger", high: "warning", normal: "neutral", low: "neutral" };
const label = (s: string) => s.replace(/_/g, " ");
const FILTERS: { key: string; label: string; statuses: string[] }[] = [
    { key: "all", label: "All", statuses: [] },
    { key: "open", label: "Open", statuses: ["open", "in_progress"] },
    { key: "waiting", label: "Waiting for you", statuses: ["waiting_customer"] },
    { key: "done", label: "Resolved", statuses: ["resolved", "closed"] },
];

export default function SupportPage() {
    const timezone = useOrganizationTimezone();
    const [items, setItems] = useState<Ticket[] | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [creating, setCreating] = useState(false);
    const [open, setOpen] = useState<Ticket | null>(null);
    const [filter, setFilter] = useState("all");
    const [startCategory, setStartCategory] = useState("general");

    const load = useCallback(async () => {
        try { setItems((await api<{ items: Ticket[] }>("GET", "/support/tickets")).items); setError(null); }
        catch (e) { setError((e as Error).message); }
    }, []);
    useEffect(() => { void load(); }, [load]);

    async function show(id: number) {
        try { setOpen(await api<Ticket>("GET", `/support/tickets/${id}`)); } catch (e) { toast.error((e as Error).message); }
    }

    return (
        <div className="container mx-auto space-y-6 p-6">
            <PageHeader title="Support" description="Tell us what went wrong and follow it until it is fixed." actions={<Button onClick={() => { setStartCategory("general"); setCreating(true); }}>New request</Button>} />
            <Card>
                <CardHeader><CardTitle>Help centre</CardTitle><CardDescription>Quick answers. If yours is not here, raise a request.</CardDescription></CardHeader>
                <CardContent className="grid gap-6 md:grid-cols-2">
                    {(Object.keys(FAQ_TOPICS) as (keyof typeof FAQ_TOPICS)[]).map((topic) => (
                        <div key={topic}>
                            <h3 className="mb-2 text-sm font-semibold">{FAQ_TOPICS[topic]}</h3>
                            <div className="divide-y rounded-lg border">
                                {SUPPORT_FAQ.filter((f) => f.topic === topic).map((f) => (
                                    <details key={f.question} className="group p-3 text-sm">
                                        <summary className="cursor-pointer font-medium marker:text-muted-foreground">{f.question}</summary>
                                        <p className="mt-2 text-muted-foreground">{f.answer}</p>
                                        <Button variant="link" size="sm" className="mt-1 h-auto p-0" onClick={() => { setStartCategory(f.category); setCreating(true); }}>Still stuck? Raise a request</Button>
                                    </details>
                                ))}
                            </div>
                        </div>
                    ))}
                </CardContent>
            </Card>
            <Card>
                <CardHeader><CardTitle>Your requests</CardTitle><CardDescription>Passwords, keys and card numbers you type are removed before saving.</CardDescription></CardHeader>
                <CardContent>
                    {error && <p role="alert" className="text-sm text-red-700 dark:text-red-400">{error}</p>}
                    {!items && !error && <div className="space-y-2" aria-busy>{[0, 1, 2].map((i) => <div key={i} className="h-12 animate-pulse rounded bg-muted" />)}</div>}
                    {items && items.length > 0 && (
                        <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Filter requests">
                            {FILTERS.map((f) => {
                                const n = f.statuses.length === 0 ? items.length : items.filter((t) => f.statuses.includes(t.status)).length;
                                return (
                                    <Button key={f.key} size="sm" variant={filter === f.key ? "default" : "outline"} aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
                                        {f.label} <span className="ml-1.5 tabular-nums opacity-70">{n}</span>
                                    </Button>
                                );
                            })}
                        </div>
                    )}
                    {items && items.length === 0 && <p className="text-sm text-muted-foreground">No requests yet. If a call went wrong, press New request and pick the call.</p>}
                    {items && items.length > 0 && (
                        <ul className="divide-y">
                            {items.filter((t) => filter === "all" || FILTERS.find((f) => f.key === filter)?.statuses.includes(t.status)).map((t) => (
                                <li key={t.id}>
                                    <button type="button" className="flex w-full items-center justify-between gap-3 py-3 text-left hover:bg-muted/50" onClick={() => void show(t.id)}>
                                        <span className="min-w-0"><span className="block truncate font-medium">{t.subject}</span><span className="text-xs text-muted-foreground">{label(t.category)} · {formatDateTime(t.created_at, timezone)}</span></span>
                                        <span className="flex flex-shrink-0 items-center gap-2">
                                            {t.priority !== "normal" && <StatusChip tone={PRIORITY_TONE[t.priority] ?? "neutral"}>{t.priority}</StatusChip>}
                                            <StatusChip tone={TONE[t.status] ?? "neutral"}>{label(t.status)}</StatusChip>
                                        </span>
                                    </button>
                                </li>
                            ))}
                        </ul>
                    )}
                </CardContent>
            </Card>
            <NewTicket open={creating} initialCategory={startCategory} onOpenChange={setCreating} onDone={() => { setCreating(false); void load(); }} />
            <TicketDialog ticket={open} onClose={() => { setOpen(null); void load(); }} onChange={setOpen} timezone={timezone} />
        </div>
    );
}

function NewTicket({ open, initialCategory, onOpenChange, onDone }: { open: boolean; initialCategory: string; onOpenChange: (v: boolean) => void; onDone: () => void }) {
    const [subject, setSubject] = useState(""); const [body, setBody] = useState("");
    const [category, setCategory] = useState(initialCategory);
    useEffect(() => { if (open) setCategory(initialCategory); }, [open, initialCategory]); const [priority, setPriority] = useState("normal"); const [run, setRun] = useState("");
    const [busy, setBusy] = useState(false);
    const valid = subject.trim().length >= 3 && body.trim().length >= 3 && (run === "" || /^\d+$/.test(run));
    async function submit() {
        setBusy(true);
        try {
            await api("POST", "/support/tickets", { body: { subject, body, category, priority, workflow_run_id: run ? Number(run) : null } });
            toast.success("Request sent"); setSubject(""); setBody(""); setRun(""); onDone();
        } catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
    }
    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent>
                <DialogHeader><DialogTitle>New support request</DialogTitle><DialogDescription>For a bad call, add its number (shown on Agent Runs) and we attach what happened.</DialogDescription></DialogHeader>
                <div className="grid gap-3">
                    <Field label="Subject" htmlFor="t-subject"><Input id="t-subject" value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} /></Field>
                    <Field label="What happened" htmlFor="t-body"><Textarea id="t-body" rows={5} value={body} onChange={(e) => setBody(e.target.value)} /></Field>
                    <div className="grid grid-cols-2 gap-3">
                        <Field label="About" htmlFor="t-cat"><NativeSelect id="t-cat" value={category} onChange={(e) => setCategory(e.target.value)}>{["general", "call_quality", "billing", "integration", "agent", "other"].map((c) => <option key={c} value={c}>{label(c)}</option>)}</NativeSelect></Field>
                        <Field label="How urgent" htmlFor="t-pri"><NativeSelect id="t-pri" value={priority} onChange={(e) => setPriority(e.target.value)}>{["low", "normal", "high", "urgent"].map((c) => <option key={c} value={c}>{c}</option>)}</NativeSelect></Field>
                    </div>
                    <Field label="Call number (optional)" htmlFor="t-run" hint={run && !/^\d+$/.test(run) ? "Numbers only." : undefined}><Input id="t-run" inputMode="numeric" value={run} onChange={(e) => setRun(e.target.value.trim())} /></Field>
                </div>
                <DialogFooter><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button disabled={!valid || busy} onClick={() => void submit()}>Send</Button></DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

function TicketDialog({ ticket, onClose, onChange, timezone }: { ticket: Ticket | null; onClose: () => void; onChange: (t: Ticket) => void; timezone: string }) {
    const [reply, setReply] = useState(""); const [busy, setBusy] = useState(false);
    async function send() {
        if (!ticket) return;
        setBusy(true);
        try { onChange(await api<Ticket>("POST", `/support/tickets/${ticket.id}/replies`, { body: { body: reply } })); setReply(""); }
        catch (e) { toast.error((e as Error).message); } finally { setBusy(false); }
    }
    return (
        <Dialog open={ticket !== null} onOpenChange={(v) => { if (!v) onClose(); }}>
            <DialogContent className="max-h-[85vh] overflow-y-auto">
                {ticket && (
                    <>
                        <DialogHeader><DialogTitle>{ticket.subject}</DialogTitle><DialogDescription>{label(ticket.status)} · {label(ticket.category)} · {ticket.priority}</DialogDescription></DialogHeader>
                        <p className="whitespace-pre-wrap text-sm">{ticket.body}</p>
                        {ticket.workflow_run_id && <p className="text-xs text-muted-foreground">Call #{ticket.workflow_run_id} attached.</p>}
                        <ol className="space-y-2">
                            {ticket.notes.map((n) => (
                                <li key={n.id} className={`rounded-md p-2 text-sm ${n.author_kind === "staff" ? "bg-muted" : "border"}`}>
                                    <p className="text-xs text-muted-foreground">{n.author_kind === "staff" ? "Ringent" : "You"} · {formatDateTime(n.created_at, timezone)}</p>
                                    <p className="whitespace-pre-wrap">{n.body}</p>
                                </li>
                            ))}
                        </ol>
                        {ticket.status !== "closed" && (
                            <div className="grid gap-2">
                                <Textarea aria-label="Your reply" rows={3} value={reply} onChange={(e) => setReply(e.target.value)} />
                                <Button disabled={busy || reply.trim() === ""} onClick={() => void send()}>Reply</Button>
                            </div>
                        )}
                    </>
                )}
            </DialogContent>
        </Dialog>
    );
}
