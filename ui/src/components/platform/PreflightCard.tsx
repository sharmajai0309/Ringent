"use client";

import { CheckCircle2, Circle,CircleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { StatusChip } from "@/components/ui/status-chip";
import { api } from "@/lib/platform";

interface Check { key: string; ok: boolean; required: boolean; message: string; href: string }
interface Preflight { ready: boolean; checks: Check[] }

/** Is this agent ready for real callers? Lists what is missing and where to fix it. */
export function PreflightCard({ workflowId, refreshKey }: { workflowId: number; refreshKey?: unknown }) {
    const [result, setResult] = useState<Preflight | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let cancelled = false;
        api<Preflight>("GET", `/onboarding/preflight/${workflowId}`)
            .then((r) => { if (!cancelled) { setResult(r); setError(null); } })
            .catch((e: Error) => { if (!cancelled) setError(e.message); });
        return () => { cancelled = true; };
    }, [workflowId, refreshKey]);

    const missing = result?.checks.filter((c) => !c.ok) ?? [];
    return (
        <Card>
            <CardHeader>
                <div className="flex items-center justify-between gap-3">
                    <CardTitle>Ready for callers?</CardTitle>
                    {result && <StatusChip tone={result.ready ? "success" : "warning"}>{result.ready ? "Ready" : "Not ready"}</StatusChip>}
                </div>
                <CardDescription>
                    {error ? "Could not check this agent." : result === null ? "Checking..." : result.ready ? "Everything required is in place." : "Fix the red items before you share your number."}
                </CardDescription>
            </CardHeader>
            <CardContent>
                {error && <p role="alert" className="text-sm text-red-700 dark:text-red-400">{error}</p>}
                {result && (
                    <ul className="space-y-2 text-sm">
                        {result.checks.map((c) => (
                            <li key={c.key} className="flex items-start gap-2">
                                {c.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 text-green-600" aria-hidden /> : c.required ? <CircleAlert className="mt-0.5 h-4 w-4 text-red-600" aria-hidden /> : <Circle className="mt-0.5 h-4 w-4 text-amber-500" aria-hidden />}
                                <span className={c.ok ? "text-muted-foreground" : ""}>
                                    {c.ok ? checkLabel(c.key) : <>{c.message} <Link className="underline" href={c.href}>Fix</Link>{!c.required && <span className="text-muted-foreground"> (recommended)</span>}</>}
                                </span>
                            </li>
                        ))}
                        {missing.length === 0 && <li className="sr-only">All checks passed</li>}
                    </ul>
                )}
            </CardContent>
        </Card>
    );
}

const LABELS: Record<string, string> = {
    published: "Published", greeting: "First step has instructions", status: "Agent is active", number: "Phone number connected",
    provider: "Phone account is on", models: "Voice service available", wallet: "Wallet has money", plan: "Plan allows calls",
    tested: "Tried in the browser", hours: "Opening hours set", knowledge: "Knowledge base has documents", crm: "CRM set up",
};
function checkLabel(key: string) { return LABELS[key] ?? key; }
