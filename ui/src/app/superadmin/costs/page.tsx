"use client";

import { AlertTriangle, ArrowLeft, ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import Link from "next/link";
import { Fragment, useCallback, useEffect, useState } from "react";

import { getCostReportApiV1SuperuserCostsGet } from "@/client/sdk.gen";
import type { CostReportResponse, CostTotals } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { formatMoney } from "@/lib/billing/topup";

const LOW_DEEPSEEK_USD = 1;

const thisMonth = () => new Date().toISOString().slice(0, 7);

// Our provider cost, split by what it pays for. The phone line is shown apart: the number's owner pays it.
const COST_TYPES: { key: "our_tts" | "our_stt" | "our_llm"; label: string; hint: string }[] = [
  { key: "our_tts", label: "Voice (text to speech)", hint: "Sarvam, per character spoken" },
  { key: "our_stt", label: "Listening (speech to text)", hint: "Deepgram, per minute heard" },
  { key: "our_llm", label: "Thinking (language model)", hint: "Groq / DeepSeek, per token" },
];

function marginPercent(t: CostTotals) {
  const charged = t.charged ?? 0;
  return charged > 0 ? Math.round(((t.margin ?? 0) / charged) * 100) : null;
}

function Margin({ totals, currency }: { totals: CostTotals; currency: string }) {
  const margin = totals.margin ?? 0;
  const pct = marginPercent(totals);
  return (
    <span className={margin < 0 ? "font-semibold text-red-600 dark:text-red-400" : "font-semibold"}>
      {formatMoney(margin, currency)}
      {pct !== null && <span className="ml-1 text-xs font-normal text-muted-foreground">({pct}%)</span>}
    </span>
  );
}

function usage(t: CostTotals) {
  const calls = (t.runs ?? 0) - (t.text_chats ?? 0);
  const parts = [`${calls} ${calls === 1 ? "call" : "calls"}, ${(t.call_minutes ?? 0).toFixed(1)} min`];
  if (t.text_chats) parts.push(`${t.text_chats} text ${t.text_chats === 1 ? "chat" : "chats"}`);
  return parts.join(" · ");
}

export default function CostsPage() {
  const { user, loading: authLoading } = useAuth();
  const [month, setMonth] = useState(thisMonth);
  const [data, setData] = useState<CostReportResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<number>>(new Set());

  const load = useCallback(async () => {
    setLoading(true);
    const res = await getCostReportApiV1SuperuserCostsGet({ query: { month } });
    if (res.error) {
      setError(detailFromError(res.error, "Couldn't load costs"));
    } else if (res.data) {
      setError(null);
      setData(res.data);
    }
    setLoading(false);
  }, [month]);

  useEffect(() => {
    if (authLoading || !user) return;
    void load();
  }, [authLoading, user, load]);

  const toggle = (id: number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const currency = data?.currency ?? "INR";
  const p = data?.platform;

  return (
    <main className="container mx-auto space-y-6 p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link href="/superadmin" className="mb-2 inline-flex items-center text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="mr-1 h-4 w-4" />
            Super Admin
          </Link>
          <h1 className="text-2xl font-bold">Costs and margin</h1>
          <p className="text-sm text-muted-foreground">
            What each customer&apos;s calls cost Ringent on its own AI keys, and what their wallet was charged.
          </p>
        </div>
        <div className="flex items-end gap-2">
          <div className="space-y-1">
            <Label htmlFor="cost-month">Month (UTC)</Label>
            <Input id="cost-month" type="month" value={month} max={thisMonth()} onChange={(e) => e.target.value && setMonth(e.target.value)} className="w-40" />
          </div>
          <Button variant="outline" size="sm" className="h-10" onClick={() => void load()} disabled={loading}>
            <RefreshCw className={`mr-2 h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm">
          {error}
        </div>
      )}

      {data?.deepseek_balance_usd != null && data.deepseek_balance_usd < LOW_DEEPSEEK_USD && (
        <div role="alert" className="flex gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0 text-red-600" />
          <p>
            DeepSeek balance is low: ${data.deepseek_balance_usd.toFixed(2)} left. Top it up. When it is empty, calls move to
            the fallback model.
          </p>
        </div>
      )}

      {p && (p.uncosted_runs || p.unpriced_runs) ? (
        <div className="flex gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-600" />
          <p>
            {p.uncosted_runs ? `${p.uncosted_runs} runs are not costed yet (run scripts/backfill_run_costs.py). ` : ""}
            {p.unpriced_runs ? `${p.unpriced_runs} runs use a model with no rate yet; add it to BILLING_PROVIDER_PRICES.` : ""}
          </p>
        </div>
      ) : null}

      {p && (
        <div className="grid gap-4 md:grid-cols-4">
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Charged to customers</CardDescription>
              <CardTitle className="text-2xl tabular-nums">{formatMoney(p.charged ?? 0, currency)}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Our cost (managed AI)</CardDescription>
              <CardTitle className="text-2xl tabular-nums">{formatMoney(p.our_cost ?? 0, currency)}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Margin, before GST and fees</CardDescription>
              <CardTitle className="text-2xl tabular-nums"><Margin totals={p} currency={currency} /></CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Usage</CardDescription>
              <CardTitle className="text-base font-semibold">{usage(p)}</CardTitle>
            </CardHeader>
          </Card>
        </div>
      )}

      {p && (
        <Card>
          <CardHeader>
            <CardTitle>Our cost by type</CardTitle>
            <CardDescription>
              Rates are in api/services/billing/costs.py (override with BILLING_PROVIDER_PRICES); $1 = ₹{data?.usd_inr}.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {COST_TYPES.map((type) => {
              const value = p[type.key] ?? 0;
              const share = p.our_cost ? Math.round((value / p.our_cost) * 100) : 0;
              return (
                <div key={type.key} className="space-y-1">
                  <div className="flex items-baseline justify-between gap-4 text-sm">
                    <span>
                      <span className="font-medium">{type.label}</span>
                      <span className="ml-2 text-xs text-muted-foreground">{type.hint}</span>
                    </span>
                    <span className="tabular-nums">
                      {formatMoney(value, currency)} <span className="text-xs text-muted-foreground">{share}%</span>
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-muted" aria-hidden>
                    <div className="h-1.5 rounded-full bg-primary" style={{ width: `${share}%` }} />
                  </div>
                </div>
              );
            })}
            <div className="flex items-baseline justify-between gap-4 border-t pt-3 text-sm">
              <span>
                <span className="font-medium">Phone line</span>
                <span className="ml-2 text-xs text-muted-foreground">Paid by the number&apos;s owner, not in our cost</span>
              </span>
              <span className="tabular-nums">{formatMoney(p.telephony ?? 0, currency)}</span>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Customers</CardTitle>
          <CardDescription>Most expensive first. Open a company to see each agent owner.</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Company</TableHead>
                <TableHead>Usage</TableHead>
                <TableHead className="text-right">Our cost</TableHead>
                <TableHead className="text-right">Charged</TableHead>
                <TableHead className="text-right">Margin</TableHead>
                <TableHead className="text-right">Balance</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data?.organizations.length === 0 && (
                <TableRow>
                  <TableCell colSpan={6} className="py-8 text-center text-sm text-muted-foreground">
                    No runs in this month.
                  </TableCell>
                </TableRow>
              )}
              {data?.organizations.map((org) => {
                const expanded = open.has(org.organization_id);
                return (
                  <Fragment key={org.organization_id}>
                    <TableRow>
                      <TableCell>
                        <button
                          type="button"
                          onClick={() => toggle(org.organization_id)}
                          aria-expanded={expanded}
                          className="flex items-center gap-1 text-left font-medium hover:underline"
                        >
                          {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                          {org.name || `Company ${org.organization_id}`}
                        </button>
                      </TableCell>
                      <TableCell className="text-sm text-muted-foreground">{usage(org)}</TableCell>
                      <TableCell className="text-right tabular-nums" title={`Voice ${formatMoney(org.our_tts ?? 0, currency)} · Listening ${formatMoney(org.our_stt ?? 0, currency)} · Thinking ${formatMoney(org.our_llm ?? 0, currency)}`}>
                        {formatMoney(org.our_cost ?? 0, currency)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{formatMoney(org.charged ?? 0, currency)}</TableCell>
                      <TableCell className="text-right tabular-nums"><Margin totals={org} currency={currency} /></TableCell>
                      <TableCell className="text-right tabular-nums">{formatMoney(org.balance ?? 0, currency)}</TableCell>
                    </TableRow>
                    {expanded &&
                      org.users?.map((u) => (
                        <TableRow key={`${org.organization_id}-${u.user_id}`} className="bg-muted/40">
                          <TableCell className="pl-10 text-sm">{u.email || `User ${u.user_id}`}</TableCell>
                          <TableCell className="text-sm text-muted-foreground">{usage(u)}</TableCell>
                          <TableCell className="text-right text-sm tabular-nums">{formatMoney(u.our_cost ?? 0, currency)}</TableCell>
                          <TableCell className="text-right text-sm tabular-nums">{formatMoney(u.charged ?? 0, currency)}</TableCell>
                          <TableCell className="text-right text-sm tabular-nums"><Margin totals={u} currency={currency} /></TableCell>
                          <TableCell />
                        </TableRow>
                      ))}
                  </Fragment>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </main>
  );
}
