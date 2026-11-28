"use client";

import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { getHealthApiV1OnboardingHealthGet } from "@/client/sdk.gen";
import type { HealthProblem } from "@/client/types.gen";
import { useAuth } from "@/lib/auth";

/** What would stop callers from reaching the agent right now. Nothing is shown when all is well. */
export function AgentHealth({ refreshKey }: { refreshKey?: unknown }) {
    const { user, loading: authLoading } = useAuth();
    const [problems, setProblems] = useState<HealthProblem[]>([]);

    useEffect(() => {
        if (authLoading || !user) return;
        let current = true;
        void (async () => {
            const res = await getHealthApiV1OnboardingHealthGet();
            if (current && res.data) setProblems(res.data.problems);
        })();
        return () => {
            current = false;
        };
    }, [authLoading, user, refreshKey]);

    if (problems.length === 0) return null;

    return (
        <div role="alert" className="space-y-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-4">
            <p className="flex items-center gap-2 font-medium text-amber-700 dark:text-amber-400">
                <TriangleAlert className="size-5" aria-hidden /> Callers cannot reach your agent right now
            </p>
            <ul className="space-y-2 text-sm">
                {problems.map((p) => (
                    <li key={p.key}>
                        {p.message}{" "}
                        <Link href={p.href} className="underline underline-offset-4">
                            Fix this
                        </Link>
                    </li>
                ))}
            </ul>
        </div>
    );
}
