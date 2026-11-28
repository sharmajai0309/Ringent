"use client";

import { useEffect, useState } from "react";

import { listContactsApiV1CrmContactsGet } from "@/client/sdk.gen";
import type { ContactOut } from "@/client/types.gen";
import { Input } from "@/components/ui/input";
import { crmLabel, humanize, useCrmMeta } from "@/lib/crm";

/** Search contacts by name, phone or email and pick one. */
export function ContactPicker({
    value,
    onChange,
    id = "contact-picker",
}: {
    value: ContactOut | null;
    onChange: (contact: ContactOut | null) => void;
    id?: string;
}) {
    const { meta } = useCrmMeta();
    const [query, setQuery] = useState("");
    const [results, setResults] = useState<ContactOut[]>([]);

    useEffect(() => {
        if (value || query.trim().length < 2) {
            setResults([]);
            return;
        }
        const timer = setTimeout(async () => {
            const response = await listContactsApiV1CrmContactsGet({ query: { q: query.trim(), page_size: 8 } });
            setResults(response.data?.items ?? []);
        }, 250);
        return () => clearTimeout(timer);
    }, [query, value]);

    if (value) {
        return (
            <div className="flex items-center justify-between rounded-md border px-3 py-2 text-sm">
                <span>
                    <span className="font-medium">{value.name || value.phone || value.email}</span>
                    <span className="text-muted-foreground"> · {humanize(value.lifecycle)}</span>
                </span>
                <button type="button" className="cursor-pointer text-sm text-muted-foreground underline" onClick={() => onChange(null)}>
                    Change
                </button>
            </div>
        );
    }
    return (
        <div className="relative">
            <Input
                id={id}
                role="combobox"
                aria-expanded={results.length > 0}
                aria-controls={`${id}-list`}
                placeholder={`Search ${crmLabel(meta, "contacts").toLowerCase()} by name or phone`}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
            />
            {results.length > 0 && (
                <ul id={`${id}-list`} role="listbox" className="absolute z-50 mt-1 max-h-60 w-full overflow-auto rounded-md border bg-popover shadow-md">
                    {results.map((c) => (
                        <li key={c.id} role="option" aria-selected={false}>
                            <button type="button" className="w-full cursor-pointer px-3 py-2 text-left text-sm hover:bg-accent"
                                onClick={() => { onChange(c); setQuery(""); }}>
                                <span className="font-medium">{c.name || c.email || "Unnamed"}</span>
                                <span className="text-muted-foreground"> {c.phone ?? ""}</span>
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
