"use client";

import { Wallet } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { getBillingCreditsApiV1OrganizationsBillingCreditsGet } from "@/client/sdk.gen";
import type { BillingCreditsResponse, BillingLedgerEntryResponse } from "@/client/types.gen";
import { BuyCreditsControl } from "@/components/billing/BuyCreditsControl";
import { PaymentsUnavailableNotice } from "@/components/billing/PaymentsUnavailableNotice";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { formatMoney } from "@/lib/billing/topup";
import { formatDateTime } from "@/lib/dateTime";

const RECENT_ENTRIES = 5;
// Matches BILLING_LOW_BALANCE_MINUTES on the server, which sends the email.
const LOW_BALANCE_MINUTES = 10;

function entryLabel(entry: BillingLedgerEntryResponse): string {
    if (entry.entry_type === "grant") return entry.origin === "trial" ? "Trial credit" : entry.origin === "signup" ? "Welcome credit" : "Credit added";
    if (entry.entry_type === "purchase") return "Wallet top-up";
    if (entry.entry_type === "debit") return "Call usage";
    return entry.entry_type.replaceAll("_", " ");
}

/** The prepaid wallet: balance, what a minute costs, add money, and the last few movements. */
export function WalletCard() {
    const { user, loading: authLoading } = useAuth();
    const [credits, setCredits] = useState<BillingCreditsResponse | null>(null);
    const [failed, setFailed] = useState(false);
    const loaded = useRef(false);

    const load = useCallback(async () => {
        const res = await getBillingCreditsApiV1OrganizationsBillingCreditsGet({ query: { page: 1, limit: RECENT_ENTRIES } });
        if (res.error || !res.data) {
            setFailed(true);
            return;
        }
        setFailed(false);
        setCredits(res.data);
    }, []);

    useEffect(() => {
        if (authLoading || !user || loaded.current) return;
        loaded.current = true;
        void load();
    }, [authLoading, user, load]);

    const currency = credits?.account?.currency ?? "INR";
    const balance = credits?.remaining_credits ?? 0;
    const price = credits?.price_per_minute ?? 0;
    const minutesLeft = price > 0 ? Math.floor(balance / price) : null;
    const entries = credits?.ledger_entries ?? [];

    return (
        <Card>
            <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
                <div className="space-y-1">
                    <CardTitle className="flex items-center gap-2">
                        <Wallet className="size-5" aria-hidden /> Wallet
                    </CardTitle>
                    <CardDescription>We charge calls to this balance, by the second. Add money any time.</CardDescription>
                </div>
                {credits?.payments_enabled && (
                    <BuyCreditsControl minTopUp={credits.min_topup} bonusTiers={credits.topup_bonus_tiers} prefillEmail={(user as { email?: string } | null)?.email} onSuccess={() => void load()} />
                )}
            </CardHeader>
            <CardContent className="space-y-5">
                {failed ? (
                    <p className="text-sm text-muted-foreground">Couldn&apos;t load your balance. Please refresh.</p>
                ) : !credits ? (
                    <Skeleton className="h-16 w-48" />
                ) : (
                    <>
                        <div>
                            <p className="text-4xl font-semibold tabular-nums">{formatMoney(balance, currency)}</p>
                            <p className="mt-1 text-sm text-muted-foreground">
                                {price > 0
                                    ? `${formatMoney(price, currency)} per minute, all included${minutesLeft !== null ? `. About ${minutesLeft.toLocaleString("en-IN")} minutes left.` : "."}`
                                    : "Calls are not charged yet."}
                            </p>
                            {credits.billing_enabled && minutesLeft !== null && minutesLeft <= LOW_BALANCE_MINUTES && (
                                <p role="status" className="mt-2 text-sm font-medium text-amber-500">
                                    {minutesLeft === 0
                                        ? "Your balance is finished. New calls are not answered until you add money."
                                        : "Your balance is running low. Add money so your phone agent keeps answering."}
                                </p>
                            )}
                            {!credits.payments_enabled && <PaymentsUnavailableNotice compact className="mt-2" />}
                        </div>
                        <div>
                            <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Recent activity</p>
                            {entries.length === 0 ? (
                                <p className="text-sm text-muted-foreground">Nothing yet. Your calls and top-ups will show here.</p>
                            ) : (
                                <ul className="divide-y divide-border/60">
                                    {entries.map((entry) => (
                                        <li key={entry.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                                            <span>
                                                {entryLabel(entry)}
                                                <span className="block text-xs text-muted-foreground">{formatDateTime(entry.created_at)}</span>
                                            </span>
                                            <span className={entry.credits_delta < 0 ? "tabular-nums" : "tabular-nums text-emerald-500"}>
                                                {entry.credits_delta < 0 ? "-" : "+"}
                                                {formatMoney(Math.abs(entry.credits_delta), currency)}
                                            </span>
                                        </li>
                                    ))}
                                </ul>
                            )}
                            <Link href="/billing" className="mt-2 inline-flex min-h-11 items-center text-sm text-cta underline-offset-4 hover:underline">
                                See all billing activity
                            </Link>
                        </div>
                    </>
                )}
            </CardContent>
        </Card>
    );
}
