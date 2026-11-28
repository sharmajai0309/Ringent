"use client";

import { Check, Wallet } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { UsageMeters } from "@/components/platform/UsageMeter";
import {
    AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip, type StatusTone } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePermissions } from "@/context/PermissionsContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { formatDateTime } from "@/lib/dateTime";
import { api, minutes, rupees, type Snapshot } from "@/lib/platform";

interface Plan { code: string; name: string; description: string | null; price_minor: number | null; currency: string; interval: string; trial_days: number; limits: Record<string, unknown>; features: string[] }
interface Event { id: number; kind: string; from_plan: string | null; to_plan: string | null; amount_minor: number | null; created_at: string }
interface Subscription { current: Snapshot; plans: Plan[]; history: Event[]; change_mode: "self_serve" | "through_ringent" }
interface WalletInfo { remaining_credits?: number; price_per_minute?: number; billing_enabled?: boolean }
type Pending = { kind: "change" | "trial" | "cancel"; plan?: Plan };
interface UsageRow { key: string; kind: string; quantity: number; events: number; provider_cost_minor: number; estimated_cost_minor: number; unpriced_events: number }

const STATUS: Record<string, { tone: StatusTone; label: string }> = {
    no_plan: { tone: "neutral", label: "No plan" }, trialing: { tone: "info", label: "Trial" }, active: { tone: "success", label: "Active" },
    past_due: { tone: "warning", label: "Payment due" }, cancelled: { tone: "danger", label: "Cancelled" }, expired: { tone: "danger", label: "Expired" },
};
const KIND: Record<string, string> = { call_seconds: "Call time", llm_tokens: "Language model", stt_seconds: "Speech to text", tts_chars: "Text to speech", telephony: "Phone provider" };
const EVENT: Record<string, string> = { trial_started: "Trial started", plan_changed: "Plan changed", renewed: "Renewed", payment_failed: "Payment failed", cancel_scheduled: "Cancellation scheduled", cancelled: "Cancelled", resumed: "Cancellation undone", expired: "Expired" };

function quantity(row: UsageRow) {
    if (row.kind === "call_seconds" || row.kind === "stt_seconds" || row.kind === "telephony") return minutes(row.quantity);
    return `${Math.round(row.quantity).toLocaleString("en-IN")}${row.kind === "tts_chars" ? " characters" : " tokens"}`;
}

export default function SubscriptionPage() {
    const { can } = usePermissions();
    const manage = can("billing.manage");
    const timezone = useOrganizationTimezone();
    const [data, setData] = useState<Subscription | null>(null);
    const [usage, setUsage] = useState<UsageRow[] | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [wallet, setWallet] = useState<WalletInfo | null>(null);
    const [pending, setPending] = useState<Pending | null>(null);

    const load = useCallback(async () => {
        try {
            const [sub, rows] = await Promise.all([
                api<Subscription>("GET", "/organizations/subscription"),
                api<{ rows: UsageRow[] }>("GET", "/organizations/usage/events", { query: { group_by: "kind" } }),
            ]);
            setData(sub); setUsage(rows.rows); setError(null);
        } catch (e) { setError((e as Error).message); return; }
        // The wallet is a nice-to-have here: a member who may not see billing still gets the plan.
        try { setWallet(await api<WalletInfo>("GET", "/organizations/billing/credits", { query: { limit: 1 } })); } catch { setWallet(null); }
    }, []);
    useEffect(() => { void load(); }, [load]);

    async function act(url: string, body?: unknown, done?: string) {
        setBusy(true);
        try {
            const result = await api<{ requested?: boolean } | null>("POST", url, { body: body ?? {} });
            if (result && result.requested) toast.success("Request sent to Ringent. We will switch your plan and let you know.");
            else if (done) toast.success(done);
            await load();
        }
        catch (e) { toast.error((e as Error).message); await load(); }
        finally { setBusy(false); }
    }

    if (error && !data) return <div className="container mx-auto p-6"><p role="alert" className="text-red-700 dark:text-red-400">{error}</p></div>;
    if (!data) return <div className="container mx-auto space-y-4 p-6" aria-busy>{[0, 1, 2].map((i) => <div key={i} className="h-32 animate-pulse rounded-lg bg-muted" />)}</div>;

    const { current } = data;
    const status = STATUS[current.status] ?? STATUS.no_plan;
    const canTrial = current.status === "no_plan" && data.plans.some((p) => p.trial_days > 0);
    const included = current.limits.included_minutes;
    const includedLeft = included !== undefined ? Math.max(0, included - current.used.included_minutes) : null;
    const currentPrice = current.plan?.price_minor ?? 0;
    const walletOk = wallet?.billing_enabled && typeof wallet.remaining_credits === "number";
    const viaRingent = data.change_mode === "through_ringent";

    async function confirm() {
        const p = pending;
        setPending(null);
        if (!p) return;
        if (p.kind === "cancel") await act("/organizations/subscription/cancel", { immediately: false }, "Cancellation scheduled");
        else if (p.kind === "trial" && p.plan) await act("/organizations/subscription/trial", { plan_code: p.plan.code }, "Trial started");
        else if (p.plan) await act("/organizations/subscription/change", { plan_code: p.plan.code }, viaRingent ? undefined : "Plan changed");
    }
    const actionFor = (p: Plan): { label: string; kind: Pending["kind"] } =>
        canTrial && p.trial_days > 0 ? { label: `Start ${p.trial_days}-day trial`, kind: "trial" }
            : viaRingent ? { label: "Ask Ringent to switch", kind: "change" }
                : (p.price_minor ?? 0) >= currentPrice ? { label: current.plan ? "Upgrade" : "Choose plan", kind: "change" } : { label: "Downgrade", kind: "change" };

    return (
        <div className="container mx-auto space-y-6 p-6">
            <PageHeader title="Subscription" description="Your plan, what you have used, and what it costs." />
            <Card>
                <CardHeader>
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <CardTitle>{current.plan ? current.plan.name : "No plan"}</CardTitle>
                        <StatusChip tone={status.tone}>{status.label}</StatusChip>
                    </div>
                    <CardDescription>
                        {current.plan === null ? "You are not on a plan, so no plan limits apply. Calls are paid from your wallet." : <>
                            {current.plan.price_minor === null ? "Price set by Ringent" : `${rupees(current.plan.price_minor, current.plan.currency)} per ${current.plan.interval}`}
                            {current.status === "trialing" && current.trial_ends_at ? ` · trial ends ${formatDateTime(current.trial_ends_at, timezone)}` : ""}
                            {current.current_period_end ? ` · period ends ${formatDateTime(current.current_period_end, timezone)}` : ""}
                            {current.cancel_at_period_end ? " · cancels at the end of the period" : ""}
                        </>}
                    </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                    {!current.in_force && <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-300">Your subscription is not active, so new calls, agents and team members are blocked. Choose a plan below or contact Ringent.</p>}
                    {current.status === "past_due" && <p role="status" className="text-sm text-amber-800 dark:text-amber-300">Your payment is due. Everything keeps working for a few days.</p>}
                    {(includedLeft !== null || walletOk) && (
                        <div className="grid gap-3 sm:grid-cols-2">
                            {includedLeft !== null && (
                                <div className="rounded-lg border p-3">
                                    <p className="text-xs text-muted-foreground">Included minutes left this period</p>
                                    <p className="text-2xl font-semibold tabular-nums">{Math.round(includedLeft * 10) / 10} min</p>
                                    <p className="text-xs text-muted-foreground">After these, calls are paid from your wallet.</p>
                                </div>
                            )}
                            {walletOk && (
                                <div className="rounded-lg border p-3">
                                    <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><Wallet className="h-3.5 w-3.5" aria-hidden />Wallet balance</p>
                                    <p className="text-2xl font-semibold tabular-nums">{new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(wallet?.remaining_credits ?? 0)}</p>
                                    <p className="text-xs text-muted-foreground"><Link href="/billing" className="underline underline-offset-2">Add money</Link> · bonus credit on bigger packs</p>
                                </div>
                            )}
                        </div>
                    )}
                    <UsageMeters snapshot={current} />
                    {manage && current.plan && (
                        <div className="flex flex-wrap gap-2">
                            {current.cancel_at_period_end
                                ? <Button variant="outline" disabled={busy} onClick={() => act("/organizations/subscription/resume", {}, "Cancellation undone")}>Keep my plan</Button>
                                : current.status !== "cancelled" && current.status !== "expired" && <Button variant="outline" disabled={busy} onClick={() => setPending({ kind: "cancel" })}>Cancel at period end</Button>}
                        </div>
                    )}
                </CardContent>
            </Card>

            <Card>
                <CardHeader>
                    <CardTitle>Wallet and plan: how you pay</CardTitle>
                </CardHeader>
                <CardContent className="grid gap-4 text-sm md:grid-cols-2">
                    <div>
                        <p className="font-medium">Plan (monthly)</p>
                        <p className="text-muted-foreground">A fixed amount that gives you limits (agents, team, storage), integrations and a set of included call minutes.</p>
                    </div>
                    <div>
                        <p className="font-medium">Wallet (prepaid)</p>
                        <p className="text-muted-foreground">
                            Pays for any call minute beyond the plan{wallet?.billing_enabled && wallet.price_per_minute ? ` at ${rupees(Math.round(wallet.price_per_minute * 100))} a minute` : ""}, billed per second. Top up when you like; bigger packs add bonus credit.
                        </p>
                    </div>
                </CardContent>
            </Card>

            {(data.plans.length > 0) && (
                <Card>
                    <CardHeader>
                        <CardTitle>Plans</CardTitle>
                        <CardDescription>{viaRingent ? "Ringent switches your plan for now. Pick one and we get a request; nothing is charged here." : "Change your plan now."}</CardDescription>
                    </CardHeader>
                    <CardContent>
                        <ul className="grid gap-3 md:grid-cols-3">
                            {data.plans.map((p) => {
                                const isCurrent = p.code === current.plan?.code;
                                const act1 = actionFor(p);
                                return (
                                    <li key={p.code} className={`flex flex-col rounded-lg border p-4 ${isCurrent ? "border-cta ring-1 ring-cta/40" : ""}`}>
                                        <div className="flex items-center justify-between gap-2">
                                            <p className="font-semibold">{p.name}</p>
                                            {isCurrent && <StatusChip tone="success">Current</StatusChip>}
                                        </div>
                                        <p className="mt-1 text-xl font-semibold tabular-nums">{p.price_minor === null ? "Price on request" : <>{rupees(p.price_minor, p.currency)}<span className="text-sm font-normal text-muted-foreground"> / {p.interval}</span></>}</p>
                                        {p.description && <p className="mt-1 text-sm text-muted-foreground">{p.description}</p>}
                                        <ul className="mt-3 flex-1 space-y-1.5 text-sm">
                                            {(p.features.length > 0 ? p.features : Object.entries(p.limits).map(([k, v]) => `${k.replace(/_/g, " ")}: ${Array.isArray(v) ? v.join(", ") : String(v)}`)).map((f) => (
                                                <li key={f} className="flex gap-2"><Check className="mt-0.5 h-4 w-4 flex-shrink-0 text-green-600" aria-hidden />{f}</li>
                                            ))}
                                        </ul>
                                        {manage && !isCurrent && (
                                            <Button className="mt-4" variant={act1.label === "Downgrade" ? "outline" : "default"} disabled={busy} onClick={() => setPending({ kind: act1.kind, plan: p })}>{act1.label}</Button>
                                        )}
                                    </li>
                                );
                            })}
                        </ul>
                    </CardContent>
                </Card>
            )}

            <AlertDialog open={pending !== null} onOpenChange={(open) => !open && setPending(null)}>
                <AlertDialogContent>
                    <AlertDialogHeader>
                        <AlertDialogTitle>
                            {pending?.kind === "cancel" ? "Cancel at the end of this period?" : pending?.kind === "trial" ? `Start the ${pending.plan?.name} trial?` : viaRingent ? `Ask Ringent to switch you to ${pending?.plan?.name}?` : `Switch to ${pending?.plan?.name}?`}
                        </AlertDialogTitle>
                        <AlertDialogDescription>
                            {pending?.kind === "cancel" ? "Everything keeps working until the period ends. You can undo this before then."
                                : pending?.kind === "trial" ? "You get this plan's limits for the trial. Nothing is charged for the trial."
                                    : viaRingent ? "We receive your request and switch the plan. Nothing is charged here."
                                        : (pending?.plan?.price_minor ?? 0) < currentPrice ? "A smaller plan may not fit what you already have (agents, team members, storage). We check before switching."
                                            : "Your new limits apply straight away."}
                        </AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                        <AlertDialogCancel>Not now</AlertDialogCancel>
                        <AlertDialogAction onClick={() => void confirm()}>Confirm</AlertDialogAction>
                    </AlertDialogFooter>
                </AlertDialogContent>
            </AlertDialog>

            <Card>
                <CardHeader>
                    <CardTitle>Usage, last 30 days</CardTitle>
                    <CardDescription>Measured from your calls. Estimated costs use Ringent&apos;s rates; a dash means no rate is known, not that it was free.</CardDescription>
                </CardHeader>
                <CardContent>
                    {usage && usage.length === 0 ? <p className="text-sm text-muted-foreground">No usage yet.</p> : (
                        <Table>
                            <TableHeader><TableRow><TableHead>What</TableHead><TableHead className="text-right">Amount</TableHead><TableHead className="text-right">Reported by provider</TableHead><TableHead className="text-right">Estimated</TableHead></TableRow></TableHeader>
                            <TableBody>
                                {(usage ?? []).map((r) => (
                                    <TableRow key={r.kind}>
                                        <TableCell>{KIND[r.kind] ?? r.kind}</TableCell>
                                        <TableCell className="text-right tabular-nums">{quantity(r)}</TableCell>
                                        <TableCell className="text-right tabular-nums">{r.kind === "telephony" ? rupees(r.provider_cost_minor) : "—"}</TableCell>
                                        <TableCell className="text-right tabular-nums">{r.estimated_cost_minor > 0 ? rupees(r.estimated_cost_minor) : "—"}{r.unpriced_events > 0 ? " *" : ""}</TableCell>
                                    </TableRow>
                                ))}
                            </TableBody>
                        </Table>
                    )}
                    {usage?.some((r) => r.unpriced_events > 0) && <p className="mt-2 text-xs text-muted-foreground">* Some usage has no known rate, so this total is incomplete.</p>}
                </CardContent>
            </Card>

            <Card>
                <CardHeader><CardTitle>Plan history</CardTitle></CardHeader>
                <CardContent>
                    {data.history.length === 0 ? <p className="text-sm text-muted-foreground">No plan changes yet.</p> : (
                        <ul className="divide-y text-sm">
                            {data.history.map((e) => (
                                <li key={e.id} className="flex justify-between gap-3 py-2">
                                    <span>{EVENT[e.kind] ?? e.kind}{e.to_plan ? ` · ${e.to_plan}` : ""}{e.amount_minor ? ` · ${rupees(e.amount_minor)}` : ""}</span>
                                    <span className="text-muted-foreground">{formatDateTime(e.created_at, timezone)}</span>
                                </li>
                            ))}
                        </ul>
                    )}
                </CardContent>
            </Card>
        </div>
    );
}
