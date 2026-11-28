"use client";

import { Check, ChevronRight, Circle } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { getChecklistApiV1OnboardingChecklistGet } from "@/client/sdk.gen";
import type { ChecklistItem, ChecklistOut } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth";

export function ChecklistRow({ item, onTestAgent }: { item: ChecklistItem; onTestAgent?: () => void }) {
    const body = (
        <>
            {item.done ? (
                <Check className="mt-0.5 size-5 shrink-0 text-emerald-500" aria-label="Done" />
            ) : (
                <Circle className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-label="Not done yet" />
            )}
            <span className="min-w-0 flex-1 text-left">
                <span className={item.done ? "text-muted-foreground line-through" : "font-medium"}>{item.title}</span>
                {!item.done && <span className="block text-xs text-muted-foreground">{item.hint}</span>}
            </span>
            {!item.done && <ChevronRight className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />}
        </>
    );
    const className = "flex w-full items-start gap-3 rounded-md px-2 py-2";
    if (item.done) return <li className={className}>{body}</li>;
    // "Try your agent" opens the tester on this page instead of leaving it.
    if (item.key === "test" && onTestAgent) {
        return (
            <li>
                <button type="button" onClick={onTestAgent} className={`${className} hover:bg-muted/50`}>
                    {body}
                </button>
            </li>
        );
    }
    return (
        <li>
            <Link href={item.href} className={`${className} hover:bg-muted/50`}>
                {body}
            </Link>
        </li>
    );
}

/** The owner's setup steps, worked out from what exists. Null until loaded or if the call fails. */
export function useChecklist(refreshKey?: unknown) {
    const { user, loading: authLoading } = useAuth();
    const [checklist, setChecklist] = useState<ChecklistOut | null>(null);

    useEffect(() => {
        if (authLoading || !user) return;
        let current = true;
        void (async () => {
            const res = await getChecklistApiV1OnboardingChecklistGet();
            if (current && res.data) setChecklist(res.data);
        })();
        return () => {
            current = false;
        };
    }, [authLoading, user, refreshKey]);

    return checklist;
}

/** What a new owner still has to do, worked out from what exists. Gone once everything is done. */
export function SetupChecklist({ onTestAgent, refreshKey }: { onTestAgent?: () => void; refreshKey?: unknown }) {
    const checklist = useChecklist(refreshKey);
    const [showExtras, setShowExtras] = useState(false);

    if (!checklist || checklist.complete) return null;

    const required = checklist.items.filter((i) => i.required);
    const extras = checklist.items.filter((i) => !i.required);
    const percent = Math.round((checklist.required_done / Math.max(1, checklist.required_total)) * 100);

    return (
        <Card>
            <CardHeader>
                <CardTitle>{checklist.ready ? "Make your agent even better" : "Get ready for your first caller"}</CardTitle>
                <CardDescription>
                    {checklist.ready
                        ? "Your agent is ready for real calls. These extras help it serve your callers better."
                        : `${checklist.required_done} of ${checklist.required_total} steps done`}
                </CardDescription>
                {!checklist.ready && (
                    <div
                        className="h-1.5 w-full overflow-hidden rounded-full bg-border"
                        role="progressbar"
                        aria-valuenow={percent}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-label="Setup progress"
                    >
                        <div className="h-full rounded-full bg-cta" style={{ width: `${percent}%` }} />
                    </div>
                )}
            </CardHeader>
            <CardContent className="space-y-3">
                {!checklist.ready && (
                    <ul className="space-y-1">
                        {required.map((item) => (
                            <ChecklistRow key={item.key} item={item} onTestAgent={onTestAgent} />
                        ))}
                    </ul>
                )}
                {extras.length > 0 &&
                    (checklist.ready || showExtras ? (
                        <ul className="space-y-1">
                            {extras.map((item) => (
                                <ChecklistRow key={item.key} item={item} onTestAgent={onTestAgent} />
                            ))}
                        </ul>
                    ) : (
                        <Button variant="ghost" size="sm" onClick={() => setShowExtras(true)}>
                            Show {extras.filter((i) => !i.done).length} optional extras
                        </Button>
                    ))}
            </CardContent>
        </Card>
    );
}
