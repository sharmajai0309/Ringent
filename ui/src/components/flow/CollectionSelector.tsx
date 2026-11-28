"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { listCollectionsApiV1KnowledgeBaseCollectionsGet } from "@/client/sdk.gen";
import type { CollectionResponse } from "@/client/types.gen";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";

/** Whole knowledge collections for a step. Documents added to a collection later reach the
 * agent on its next call, without editing the agent. */
export function CollectionSelector({ value, onChange }: { value: string[]; onChange: (next: string[]) => void }) {
    const [collections, setCollections] = useState<CollectionResponse[] | null>(null);

    useEffect(() => {
        void listCollectionsApiV1KnowledgeBaseCollectionsGet().then((r) => setCollections(r.data ?? []));
    }, []);

    if (collections === null) return null;
    return (
        <div className="space-y-2">
            <Label>Knowledge collections</Label>
            <p className="text-xs text-muted-foreground">The agent also reads every document in the collections you tick.</p>
            {collections.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                    No collections yet. <Link className="underline" href="/files">Create one in the knowledge base</Link>.
                </p>
            ) : (
                <ul className="space-y-1">
                    {collections.map((c) => (
                        <li key={c.collection_uuid} className="flex items-center gap-2">
                            <Checkbox
                                id={`col-${c.collection_uuid}`}
                                checked={value.includes(c.collection_uuid)}
                                onCheckedChange={(checked) =>
                                    onChange(checked ? [...value, c.collection_uuid] : value.filter((v) => v !== c.collection_uuid))
                                }
                            />
                            <label htmlFor={`col-${c.collection_uuid}`} className="cursor-pointer text-sm">
                                {c.name} <span className="text-muted-foreground">({c.document_uuids.length} documents)</span>
                            </label>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
