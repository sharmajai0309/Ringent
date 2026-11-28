'use client';

import Link from 'next/link';
import { useState } from 'react';

import type { FolderResponse, WorkflowListResponse } from '@/client/types.gen';
import { useBusiness } from '@/context/BusinessContext';
import { cn } from '@/lib/utils';

import { AgentFolderView } from './folders/AgentFolderView';

type Scope = 'business' | 'all' | 'unassigned';

/** Agents belong to a business. By default the list shows the business chosen in the menu;
 * "All" and "Not assigned" are one click away so nothing is hidden for good. */
export function AgentBusinessScope({ workflows, folders }: { workflows: WorkflowListResponse[]; folders: FolderResponse[] }) {
    const { current, businesses } = useBusiness();
    const [scope, setScope] = useState<Scope>('business');
    const effective: Scope = scope === 'business' && !current ? 'all' : scope;
    const unassigned = workflows.filter((w) => w.business_id == null).length;
    const shown = workflows.filter((w) =>
        effective === 'all' ? true : effective === 'unassigned' ? w.business_id == null : w.business_id === current?.id,
    );
    const options: { key: Scope; label: string; count: number }[] = [
        ...(current ? [{ key: 'business' as const, label: current.name, count: workflows.filter((w) => w.business_id === current.id).length }] : []),
        { key: 'all', label: businesses.length > 1 ? 'All businesses' : 'All agents', count: workflows.length },
        ...(unassigned > 0 ? [{ key: 'unassigned' as const, label: 'Not assigned', count: unassigned }] : []),
    ];
    return (
        <div className="space-y-4">
            <div role="group" aria-label="Show agents of" className="flex flex-wrap gap-2">
                {options.map((o) => (
                    <button
                        key={o.key}
                        type="button"
                        aria-pressed={effective === o.key}
                        onClick={() => setScope(o.key)}
                        className={cn(
                            'cursor-pointer rounded-full border px-3 py-1 text-sm transition-colors',
                            effective === o.key ? 'border-cta bg-cta/10 font-semibold' : 'hover:bg-accent',
                        )}
                    >
                        {o.label} <span className="text-muted-foreground">({o.count})</span>
                    </button>
                ))}
            </div>
            {unassigned > 0 && effective !== 'unassigned' && (
                <p className="text-xs text-muted-foreground">
                    {unassigned} agent(s) are not assigned to a business yet. Open <Link className="underline" href="/businesses">Businesses</Link> to move them in.
                </p>
            )}
            <AgentFolderView workflows={shown} folders={folders} />
        </div>
    );
}
