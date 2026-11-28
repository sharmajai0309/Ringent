"use client";

import {
    ChevronLeft,
    ChevronRight,
    RefreshCw,
    Wallet,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { getBillingCreditsApiV1OrganizationsBillingCreditsGet } from "@/client/sdk.gen";
import type { BillingCreditsResponse, BillingLedgerEntryResponse } from "@/client/types.gen";
import { BuyCreditsControl } from "@/components/billing/BuyCreditsControl";
import { PaymentsUnavailableNotice } from "@/components/billing/PaymentsUnavailableNotice";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table";
import { useOrgConfig } from "@/context/OrgConfigContext";
import { useOrganizationTimezone } from "@/hooks/useOrganizationTimezone";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { formatMoney } from "@/lib/billing/topup";
import { getBillingActivity, getBillingDateRange, getBillingPeriod } from "@/lib/billingFilters";
import { formatDateTime } from "@/lib/dateTime";

import { BillingLedgerFilters } from "./BillingLedgerFilters";

const LEDGER_PAGE_SIZE = 50;

const formatCredits = (value: number | null | undefined) => (
    (value ?? 0).toLocaleString(undefined, {
        maximumFractionDigits: 2,
        minimumFractionDigits: 0,
    })
);

const formatAmount = (amountMinor?: number | null, currency?: string | null) => {
    if (amountMinor == null) {
        return "-";
    }

    return new Intl.NumberFormat(undefined, {
        style: "currency",
        currency: currency || "INR",
    }).format(amountMinor / 100);
};

const originLabels: Record<string, string> = {
    razorpay: "Razorpay",
    call: "Call",
    signup: "Welcome credit",
    trial: "Trial credit",
    admin: "Adjustment",
};

const formatTitleCase = (value: string | null | undefined) => (
    value ? value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase()) : "-"
);

const getLedgerEntryLabel = (entry: BillingLedgerEntryResponse) => {
    if (entry.entry_type === "grant") {
        if (entry.origin === "trial") return "Trial credit";
        return entry.origin === "signup" ? "Welcome credit" : "Credit grant";
    }

    if (entry.entry_type === "purchase") {
        return "Wallet top-up";
    }

    if (entry.entry_type === "debit") {
        return "Call usage";
    }

    return formatTitleCase(entry.entry_type);
};

const formatBillableQuantity = (entry: BillingLedgerEntryResponse) => {
    if (entry.billable_quantity == null || !entry.quantity_unit) {
        return null;
    }

    const unit = entry.quantity_unit === "minute" ? "min" : entry.quantity_unit;
    return `${formatCredits(entry.billable_quantity)} ${unit}`;
};

const getRunHref = (entry: BillingLedgerEntryResponse) => {
    if (!entry.workflow_id || !entry.workflow_run_id) {
        return null;
    }

    return `/workflow/${entry.workflow_id}/run/${entry.workflow_run_id}`;
};

const getPageFromSearchParams = (
    searchParams: { get: (name: string) => string | null },
) => {
    const pageParam = searchParams.get("page");
    const page = pageParam ? Number.parseInt(pageParam, 10) : 1;
    return Number.isFinite(page) && page > 0 ? page : 1;
};

export default function BillingPage() {
    const router = useRouter();
    const searchParams = useSearchParams();
    const auth = useAuth();
    const { orgContext, loading: orgLoading } = useOrgConfig();
    const organizationTimezone = useOrganizationTimezone();
    const [credits, setCredits] = useState<BillingCreditsResponse | null>(null);
    const [loading, setLoading] = useState(true);
    const [refreshKey, setRefreshKey] = useState(0);
    const [fetchError, setFetchError] = useState<string | null>(null);
    const currentPage = getPageFromSearchParams(searchParams);
    const activity = getBillingActivity(searchParams.get("activity"));
    const period = getBillingPeriod(searchParams.get("period"));
    const customStartDate = searchParams.get("start_date");
    const customEndDate = searchParams.get("end_date");
    const { start_date: startDate, end_date: endDate } = getBillingDateRange(
        period, organizationTimezone, customStartDate, customEndDate,
    );

    const remainingCredits = credits?.remaining_credits ?? 0;
    const usedCredits = credits?.total_credits_used ?? 0;
    const currency = credits?.account?.currency ?? "INR";
    const monthSpend = credits?.month_spend ?? [];
    const paymentsEnabled = credits?.payments_enabled ?? false;
    const billingEnabled = credits?.billing_enabled ?? false;
    const pricePerMinute = credits?.price_per_minute ?? 0;
    const managedModels = credits?.managed_models ?? false;

    const ledgerEntries = useMemo(() => credits?.ledger_entries ?? [], [credits?.ledger_entries]);
    const ledgerPage = credits?.page ?? currentPage;
    const ledgerTotalCount = credits?.total_count ?? ledgerEntries.length;
    const ledgerTotalPages = credits?.total_pages ?? 0;

    useEffect(() => {
        if (auth.loading || orgLoading) {
            return;
        }

        if (!auth.isAuthenticated) {
            setLoading(false);
            return;
        }

        const controller = new AbortController();
        const fetchCredits = async () => {
            setLoading(true);
            setFetchError(null);
            try {
                const response = await getBillingCreditsApiV1OrganizationsBillingCreditsGet({
                    query: {
                        page: currentPage, limit: LEDGER_PAGE_SIZE,
                        entry_type: activity === "all" ? undefined : activity,
                        start_date: startDate,
                        end_date: endDate,
                        timezone: organizationTimezone,
                    },
                    signal: controller.signal,
                });

                if (response.error) {
                    throw new Error(detailFromError(response.error, "Failed to fetch billing credits"));
                }

                if (!controller.signal.aborted) setCredits(response.data ?? null);
            } catch (error) {
                if (controller.signal.aborted) return;
                console.error("Failed to fetch billing credits:", error);
                const message = error instanceof Error ? error.message : "Failed to fetch billing credits";
                setFetchError(message);
                toast.error(message);
            } finally {
                if (!controller.signal.aborted) setLoading(false);
            }
        };
        void fetchCredits();
        return () => controller.abort();
    }, [auth.isAuthenticated, auth.loading, orgLoading,
        orgContext?.organization_id, currentPage, activity,
        startDate, endDate, organizationTimezone, refreshKey]);

    const handleRefresh = () => {
        setRefreshKey(value => value + 1);
    };

    const updateUrlParams = useCallback((updates: Record<string, string | null>, resetPage = true) => {
        const newParams = new URLSearchParams(searchParams.toString());
        if (resetPage) newParams.delete("page");
        for (const [key, value] of Object.entries(updates)) {
            if (value === null) newParams.delete(key);
            else newParams.set(key, value);
        }

        const queryString = newParams.toString();
        router.push(queryString ? `/billing?${queryString}` : "/billing", { scroll: false });
    }, [router, searchParams]);

    const handlePageChange = (page: number) => {
        const nextPage = Math.max(1, page);
        updateUrlParams({ page: nextPage > 1 ? String(nextPage) : null }, false);
    };

    if ((loading && !credits && !fetchError) || orgLoading) {
        return (
            <div className="container mx-auto p-6 space-y-6">
                <div className="space-y-2">
                    <Skeleton className="h-9 w-40" />
                    <Skeleton className="h-5 w-96 max-w-full" />
                </div>
                <div className="grid gap-4 md:grid-cols-2">
                    <Skeleton className="h-36 rounded-lg" />
                    <Skeleton className="h-36 rounded-lg" />
                </div>
                <Skeleton className="h-80 rounded-lg" />
            </div>
        );
    }

    return (
        <div className="container mx-auto p-6 space-y-6">
            <PageHeader
                title="Billing"
                description="Credits, balance, and account usage for your organization."
                actions={
                    <>
                        <Button variant="outline" onClick={handleRefresh} disabled={loading}>
                            <RefreshCw className={`h-4 w-4 mr-2 ${loading ? "animate-spin" : ""}`} />
                            Refresh
                        </Button>
                        {paymentsEnabled && (
                            <BuyCreditsControl
                                minTopUp={credits?.min_topup}
                                prefillEmail={(auth.user as { email?: string } | null)?.email}
                                onSuccess={handleRefresh}
                            />
                        )}
                    </>
                }
            />


            {!paymentsEnabled && credits && <PaymentsUnavailableNotice />}

            <div className="grid gap-4 md:grid-cols-2">
                <Card>
                    <CardHeader className="pb-2">
                        <CardDescription>Wallet balance</CardDescription>
                        <CardTitle className="flex items-center gap-2 text-3xl">
                            <Wallet className="h-6 w-6 text-muted-foreground" />
                            {formatMoney(remainingCredits, currency)}
                        </CardTitle>
                    </CardHeader>
                    <CardContent>
                        <p className="text-sm text-muted-foreground">
                            {billingEnabled && pricePerMinute > 0
                                ? managedModels
                                    ? `Calls are charged at ${formatMoney(pricePerMinute, currency)} per minute, billed per second. This includes the AI model, transcription and voice.`
                                    : `Calls are charged at ${formatMoney(pricePerMinute, currency)} per minute, billed per second.`
                                : "Call usage charges are not active on this workspace."}
                        </p>
                    </CardContent>
                </Card>

                <Card>
                    <CardHeader className="pb-2">
                        <CardDescription>Used in this period</CardDescription>
                        <CardTitle className="text-3xl">{formatMoney(usedCredits, currency)}</CardTitle>
                    </CardHeader>
                    <CardContent>
                        <p className="text-sm text-muted-foreground">Total call charges for the selected filters</p>
                    </CardContent>
                </Card>
            </div>

            <Card>
                <CardHeader className="pb-2">
                    <CardTitle>This month</CardTitle>
                    <CardDescription>What you were charged since the 1st, by kind of usage.</CardDescription>
                </CardHeader>
                <CardContent>
                    {monthSpend.length === 0 ? (
                        <p className="text-sm text-muted-foreground">No charges this month yet.</p>
                    ) : (
                        <dl className="divide-y">
                            {monthSpend.map((line) => (
                                <div key={line.kind} className="flex items-baseline justify-between gap-4 py-2">
                                    <dt>
                                        <span className="text-sm font-medium">{line.label}</span>
                                        <span className="block text-xs text-muted-foreground">
                                            {line.count} {line.count === 1 ? "call" : "calls"}
                                            {line.minutes > 0 ? `, ${line.minutes.toFixed(1)} min` : ""}
                                        </span>
                                    </dt>
                                    <dd className="text-sm font-semibold tabular-nums">{formatMoney(line.amount, currency)}</dd>
                                </div>
                            ))}
                            <div className="flex items-baseline justify-between gap-4 pt-2">
                                <dt className="text-sm font-medium">Total</dt>
                                <dd className="text-sm font-semibold tabular-nums">
                                    {formatMoney(monthSpend.reduce((sum, line) => sum + line.amount, 0), currency)}
                                </dd>
                            </div>
                        </dl>
                    )}
                </CardContent>
            </Card>

            {(
                <Card>
                    <CardHeader>
                        <CardTitle>Wallet Activity</CardTitle>
                        <CardDescription>Filter credits and usage by date, or view all activity.</CardDescription>
                    </CardHeader>
                    <CardContent>
                        <BillingLedgerFilters
                            key={`${period}:${customStartDate}:${customEndDate}`}
                            activity={activity} period={period}
                            startDate={customStartDate} endDate={customEndDate}
                            timezone={organizationTimezone} onChange={updateUrlParams}
                        />
                        {loading ? (
                            <Skeleton className="h-64 w-full" />
                        ) : fetchError ? (
                            <p role="alert" className="py-8 text-center text-destructive">{fetchError}</p>
                        ) : ledgerEntries.length > 0 ? (
                            <div className="bg-card border rounded-lg overflow-x-auto shadow-sm">
                                <Table>
                                    <TableHeader>
                                        <TableRow className="bg-muted/50">
                                            <TableHead>Date</TableHead>
                                            <TableHead>Activity</TableHead>
                                            <TableHead>Origin</TableHead>
                                            <TableHead>Run</TableHead>
                                            <TableHead className="text-right">Added / used</TableHead>
                                            <TableHead className="text-right">Balance</TableHead>
                                            <TableHead className="text-right">Amount paid</TableHead>
                                        </TableRow>
                                    </TableHeader>
                                    <TableBody>
                                        {ledgerEntries.map((entry) => {
                                            const delta = entry.credits_delta ?? 0;
                                            const runHref = getRunHref(entry);
                                            const billableQuantity = formatBillableQuantity(entry);
                                            return (
                                                <TableRow key={entry.id}>
                                                    <TableCell>
                                                        {formatDateTime(entry.created_at, organizationTimezone)}
                                                    </TableCell>
                                                    <TableCell>
                                                        <div className="flex flex-col gap-1">
                                                            <span className="font-medium">{getLedgerEntryLabel(entry)}</span>
                                                            {billableQuantity && (
                                                                <span className="text-xs text-muted-foreground">{billableQuantity}</span>
                                                            )}
                                                        </div>
                                                    </TableCell>
                                                    <TableCell>
                                                        {entry.origin ? (
                                                            <Badge variant="secondary">{originLabels[entry.origin] ?? formatTitleCase(entry.origin)}</Badge>
                                                        ) : (
                                                            "-"
                                                        )}
                                                    </TableCell>
                                                    <TableCell>
                                                        {entry.workflow_run_id ? (
                                                            runHref ? (
                                                                <Link className="font-medium text-primary hover:underline" href={runHref}>
                                                                    #{entry.workflow_run_id}
                                                                </Link>
                                                            ) : (
                                                                <span>#{entry.workflow_run_id}</span>
                                                            )
                                                        ) : (
                                                            "-"
                                                        )}
                                                    </TableCell>
                                                    <TableCell className={`text-right font-medium ${delta >= 0 ? "text-green-600" : "text-destructive"}`}>
                                                        {delta >= 0 ? "+" : "-"}
                                                        {formatMoney(Math.abs(delta), currency)}
                                                    </TableCell>
                                                    <TableCell className="text-right">{formatMoney(entry.balance_after, currency)}</TableCell>
                                                    <TableCell className="text-right">
                                                        {formatAmount(entry.amount_minor, entry.amount_currency)}
                                                    </TableCell>
                                                </TableRow>
                                            );
                                        })}
                                    </TableBody>
                                </Table>
                            </div>
                        ) : (
                            <div className="rounded-lg border border-dashed p-8 text-center text-muted-foreground">
                                No entries match these filters.
                            </div>
                        )}
                        {!loading && !fetchError && ledgerTotalPages > 1 && (
                            <div className="flex items-center justify-between mt-6">
                                <p className="text-sm text-muted-foreground">
                                    Page {ledgerPage} of {ledgerTotalPages} ({ledgerTotalCount} matching entries)
                                </p>
                                <div className="flex gap-2">
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        onClick={() => handlePageChange(ledgerPage - 1)}
                                        disabled={ledgerPage <= 1 || loading}
                                    >
                                        <ChevronLeft className="h-4 w-4" />
                                        Previous
                                    </Button>
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        onClick={() => handlePageChange(ledgerPage + 1)}
                                        disabled={ledgerPage >= ledgerTotalPages || loading}
                                    >
                                        Next
                                        <ChevronRight className="h-4 w-4" />
                                    </Button>
                                </div>
                            </div>
                        )}
                    </CardContent>
                </Card>
            )}
        </div>
    );
}
