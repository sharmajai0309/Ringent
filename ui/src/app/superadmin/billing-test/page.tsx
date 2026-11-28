"use client";

import { AlertTriangle, ArrowLeft, FlaskConical, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
  bonusPreviewApiV1SuperuserBillingTestBonusPreviewGet,
  changePlanApiV1SuperuserBillingTestPlanPost,
  getOrganizationWalletApiV1SuperuserBillingTestOrganizationsOrganizationIdGet,
  getStatusApiV1SuperuserBillingTestStatusGet,
  grantApiV1SuperuserBillingTestGrantPost,
  listOrganizationsApiV1SuperuserBillingTestOrganizationsGet,
  simulateCallApiV1SuperuserBillingTestCallsPost,
  simulatePaymentApiV1SuperuserBillingTestPaymentsPost,
  simulateRefundApiV1SuperuserBillingTestRefundsPost,
} from "@/client/sdk.gen";
import type { TestModeStatus, TestOrganization, TestOrganizationWallet } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { StatusChip } from "@/components/ui/status-chip";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { formatMoney } from "@/lib/billing/topup";

const rupees = (minor: number, currency = "INR") => formatMoney(minor / 100, currency);
const toMinor = (value: string) => Math.round(Number(value) * 100);

type Outcome = "success" | "failed" | "amount_mismatch";
const OUTCOMES: { value: Outcome; label: string }[] = [
  { value: "success", label: "Payment succeeds" },
  { value: "failed", label: "Payment fails" },
  { value: "amount_mismatch", label: "Wrong amount paid" },
];

export default function BillingTestPage() {
  const { user, loading: authLoading } = useAuth();
  const [status, setStatus] = useState<TestModeStatus | null>(null);
  const [orgs, setOrgs] = useState<TestOrganization[]>([]);
  const [orgId, setOrgId] = useState<number | null>(null);
  const [wallet, setWallet] = useState<TestOrganizationWallet | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [grant, setGrant] = useState("500");
  const [payment, setPayment] = useState("1000");
  const [outcome, setOutcome] = useState<Outcome>("success");
  const [deliveries, setDeliveries] = useState("1");
  const [bonusText, setBonusText] = useState<string | null>(null);
  const [seconds, setSeconds] = useState("90");
  const [managed, setManaged] = useState(true);
  const [planCode, setPlanCode] = useState("");
  const [result, setResult] = useState<string | null>(null);

  const refreshWallet = useCallback(async (id: number) => {
    const res = await getOrganizationWalletApiV1SuperuserBillingTestOrganizationsOrganizationIdGet({
      path: { organization_id: id },
    });
    if (res.data) setWallet(res.data);
  }, []);

  useEffect(() => {
    if (authLoading || !user) return;
    void (async () => {
      const s = await getStatusApiV1SuperuserBillingTestStatusGet();
      if (s.error || !s.data) {
        setError(detailFromError(s.error, "Couldn't load test mode"));
        return;
      }
      setStatus(s.data);
      if (!s.data.enabled) return;
      const o = await listOrganizationsApiV1SuperuserBillingTestOrganizationsGet();
      if (o.data) setOrgs(o.data);
    })();
  }, [authLoading, user]);

  useEffect(() => {
    if (orgId !== null) void refreshWallet(orgId);
  }, [orgId, refreshWallet]);

  useEffect(() => {
    const minor = toMinor(payment);
    if (!status?.enabled || !minor || minor <= 0) return setBonusText(null);
    const t = setTimeout(async () => {
      const res = await bonusPreviewApiV1SuperuserBillingTestBonusPreviewGet({ query: { amount_minor: minor } });
      if (res.data) {
        const d = res.data as { bonus_minor: number; credit_minor: number };
        setBonusText(`Bonus ${rupees(d.bonus_minor)}, wallet gets ${rupees(d.credit_minor)}`);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [payment, status?.enabled]);

  // One runner for every action: busy state, the server's own error text, a refresh of the wallet.
  const run = async (label: string, call: () => Promise<{ data?: unknown; error?: unknown }>) => {
    if (orgId === null) return;
    setBusy(true);
    const res = await call();
    setBusy(false);
    if (res.error) {
      toast.error(detailFromError(res.error, `${label} failed`));
      return;
    }
    setResult(JSON.stringify(res.data));
    toast.success(`${label} done`);
    await refreshWallet(orgId);
  };

  const currency = status?.currency ?? "INR";
  const off = status !== null && !status.enabled;

  return (
    <main className="container mx-auto max-w-5xl space-y-6 p-6">
      <div>
        <Link href="/superadmin" className="mb-2 inline-flex items-center text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="mr-1 h-4 w-4" />
          Super Admin
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold">Billing test mode</h1>
          {status && <StatusChip tone={status.enabled ? "warning" : "neutral"}>{status.enabled ? "Test mode ON" : "Off"}</StatusChip>}
        </div>
        <p className="text-sm text-muted-foreground">
          Add test credit and simulate payments, refunds and calls without a real payment. Everything here is marked as a test in the
          ledger and recorded in the audit log.
        </p>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm">
          {error}
        </div>
      )}

      {off && (
        <div className="flex gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-600" />
          <div>
            <p className="font-medium">Test mode is switched off on this server.</p>
            <p className="text-muted-foreground">
              Set <code>BILLING_TEST_MODE_ENABLED=true</code> in the API environment and restart. It can never be turned on when{" "}
              <code>ENVIRONMENT=production</code> (this server: {status?.environment ?? "unknown"}).
            </p>
          </div>
        </div>
      )}

      {status?.enabled && (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <FlaskConical className="h-4 w-4" /> Organization
              </CardTitle>
              <CardDescription>
                Largest test credit at once {rupees(status.max_grant_minor, currency)}, daily limit {rupees(status.daily_cap_minor, currency)} per
                organization. {status.gateway_configured ? "Razorpay keys are set, but no real payment is made here." : "Razorpay keys are not set."}
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap items-end gap-3">
              <div className="space-y-1">
                <Label htmlFor="bt-org">Organization</Label>
                <select
                  id="bt-org"
                  className="h-10 w-72 rounded-md border bg-background px-3 text-sm"
                  value={orgId ?? ""}
                  onChange={(e) => setOrgId(e.target.value ? Number(e.target.value) : null)}
                >
                  <option value="">Choose an organization</option>
                  {orgs.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name} (#{o.id})
                    </option>
                  ))}
                </select>
              </div>
              {wallet && (
                <>
                  <div>
                    <p className="text-xs text-muted-foreground">Wallet</p>
                    <p className="text-xl font-semibold">{rupees(wallet.balance_minor, wallet.currency)}</p>
                  </div>
                  <div>
                    <p className="text-xs text-muted-foreground">Plan</p>
                    <p className="text-xl font-semibold">{wallet.plan_code ?? "none"}</p>
                  </div>
                  <Button variant="outline" size="sm" onClick={() => orgId !== null && void refreshWallet(orgId)}>
                    <RefreshCw className="mr-2 h-4 w-4" /> Refresh
                  </Button>
                </>
              )}
            </CardContent>
          </Card>

          {orgId !== null && (
            <div className="grid gap-4 md:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle>Add test credit</CardTitle>
                  <CardDescription>A grant marked &quot;test&quot;. No payment, no bonus.</CardDescription>
                </CardHeader>
                <CardContent className="flex items-end gap-2">
                  <div className="space-y-1">
                    <Label htmlFor="bt-grant">Amount (Rs)</Label>
                    <Input id="bt-grant" inputMode="decimal" value={grant} onChange={(e) => setGrant(e.target.value)} className="w-32" />
                  </div>
                  <Button
                    disabled={busy || !(toMinor(grant) > 0)}
                    onClick={() =>
                      run("Test credit", () =>
                        grantApiV1SuperuserBillingTestGrantPost({ body: { organization_id: orgId, amount_minor: toMinor(grant) } }),
                      )
                    }
                  >
                    Add credit
                  </Button>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Simulate a payment</CardTitle>
                  <CardDescription>Goes through the real webhook path, bonus included. Send it more than once to prove it credits once.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex flex-wrap items-end gap-2">
                    <div className="space-y-1">
                      <Label htmlFor="bt-pay">Amount (Rs)</Label>
                      <Input id="bt-pay" inputMode="decimal" value={payment} onChange={(e) => setPayment(e.target.value)} className="w-28" />
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="bt-outcome">Outcome</Label>
                      <select id="bt-outcome" className="h-10 rounded-md border bg-background px-3 text-sm" value={outcome} onChange={(e) => setOutcome(e.target.value as Outcome)}>
                        {OUTCOMES.map((o) => (
                          <option key={o.value} value={o.value}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="bt-deliveries">Webhook sent</Label>
                      <Input id="bt-deliveries" type="number" min={1} max={5} value={deliveries} onChange={(e) => setDeliveries(e.target.value)} className="w-20" />
                    </div>
                  </div>
                  {bonusText && <p className="text-xs text-muted-foreground">{bonusText}</p>}
                  <Button
                    disabled={busy || !(toMinor(payment) > 0)}
                    onClick={() =>
                      run("Payment", () =>
                        simulatePaymentApiV1SuperuserBillingTestPaymentsPost({
                          body: { organization_id: orgId, amount_minor: toMinor(payment), outcome, deliveries: Math.max(1, Number(deliveries) || 1) },
                        }),
                      )
                    }
                  >
                    Simulate payment
                  </Button>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Simulate a call</CardTitle>
                  <CardDescription>Uses the plan&apos;s included minutes first, then the wallet, exactly like a finished call.</CardDescription>
                </CardHeader>
                <CardContent className="flex flex-wrap items-end gap-2">
                  <div className="space-y-1">
                    <Label htmlFor="bt-seconds">Call length (seconds)</Label>
                    <Input id="bt-seconds" type="number" min={1} value={seconds} onChange={(e) => setSeconds(e.target.value)} className="w-32" />
                  </div>
                  <label className="flex h-10 items-center gap-2 text-sm">
                    <input type="checkbox" checked={managed} onChange={(e) => setManaged(e.target.checked)} />
                    Ringent&apos;s models
                  </label>
                  <Button
                    disabled={busy || !(Number(seconds) > 0)}
                    onClick={() =>
                      run("Call", () =>
                        simulateCallApiV1SuperuserBillingTestCallsPost({ body: { organization_id: orgId, seconds: Number(seconds), managed } }),
                      )
                    }
                  >
                    Simulate call
                  </Button>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Change plan</CardTitle>
                  <CardDescription>Platform-side change, no charge. Enter a plan code from Platform → Plans.</CardDescription>
                </CardHeader>
                <CardContent className="flex items-end gap-2">
                  <div className="space-y-1">
                    <Label htmlFor="bt-plan">Plan code</Label>
                    <Input id="bt-plan" value={planCode} onChange={(e) => setPlanCode(e.target.value)} className="w-40" />
                  </div>
                  <Button
                    disabled={busy || !planCode.trim()}
                    onClick={() =>
                      run("Plan change", () =>
                        changePlanApiV1SuperuserBillingTestPlanPost({ body: { organization_id: orgId, plan_code: planCode.trim() } }),
                      )
                    }
                  >
                    Change plan
                  </Button>
                </CardContent>
              </Card>
            </div>
          )}

          {result && (
            <p className="break-all rounded-md bg-muted px-3 py-2 font-mono text-xs" aria-live="polite">
              {result}
            </p>
          )}

          {wallet && (
            <Card>
              <CardHeader>
                <CardTitle>Recent ledger</CardTitle>
                <CardDescription>Test entries carry a TEST tag. Refund works on test payments only.</CardDescription>
              </CardHeader>
              <CardContent className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>When</TableHead>
                      <TableHead>Type</TableHead>
                      <TableHead>Description</TableHead>
                      <TableHead className="text-right">Amount</TableHead>
                      <TableHead className="text-right">Balance</TableHead>
                      <TableHead />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {wallet.ledger.length === 0 && (
                      <TableRow>
                        <TableCell colSpan={6} className="text-center text-muted-foreground">
                          No entries yet.
                        </TableCell>
                      </TableRow>
                    )}
                    {wallet.ledger.map((e) => (
                      <TableRow key={e.id}>
                        <TableCell className="whitespace-nowrap text-xs">{new Date(e.created_at).toLocaleString("en-IN")}</TableCell>
                        <TableCell>
                          {e.entry_type} {e.is_test && <StatusChip tone="warning">TEST</StatusChip>}
                        </TableCell>
                        <TableCell className="text-sm">{e.description}</TableCell>
                        <TableCell className={`text-right ${e.amount_minor < 0 ? "text-red-600" : ""}`}>{rupees(e.amount_minor, wallet.currency)}</TableCell>
                        <TableCell className="text-right">{rupees(e.balance_after_minor, wallet.currency)}</TableCell>
                        <TableCell>
                          {e.entry_type === "purchase" && e.razorpay_payment_id?.startsWith("test_pay_") && (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busy}
                              onClick={() =>
                                run("Refund", () =>
                                  simulateRefundApiV1SuperuserBillingTestRefundsPost({
                                    body: { organization_id: wallet.organization_id, payment_id: e.razorpay_payment_id as string },
                                  }),
                                )
                              }
                            >
                              Refund
                            </Button>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </main>
  );
}
