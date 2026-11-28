"use client";

import { Store } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useState } from "react";

import { NewBusinessDialog } from "@/components/business/NewBusinessDialog";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { useBusiness } from "@/context/BusinessContext";
import { usePermissions } from "@/context/PermissionsContext";
import { templateName } from "@/lib/business";
import { crmLabel, useCrmMeta } from "@/lib/crm";
import { cn } from "@/lib/utils";

type Tab = { href: string; label: string };

function TabRow({ label, tabs, exact }: { label: string; tabs: Tab[]; exact?: string }) {
    const pathname = usePathname();
    const active = (href: string) => (href === exact ? pathname === href : pathname === href || pathname.startsWith(`${href}/`));
    // The longest matching tab wins, so "Members" is not also lit by "/crm/gym".
    const best = tabs.filter((t) => active(t.href)).sort((a, b) => b.href.length - a.href.length)[0]?.href;
    return (
        <nav aria-label={label} className="-mx-1 overflow-x-auto">
            <ul className="flex min-w-max gap-1 border-b">
                {tabs.map((tab) => (
                    <li key={tab.href}>
                        <Link
                            href={tab.href}
                            aria-current={best === tab.href ? "page" : undefined}
                            className={cn(
                                "inline-flex h-10 items-center border-b-2 px-3 text-sm transition-colors",
                                best === tab.href
                                    ? "border-cta font-semibold text-foreground"
                                    : "border-transparent text-muted-foreground hover:text-foreground",
                            )}
                        >
                            {tab.label}
                        </Link>
                    </li>
                ))}
            </ul>
        </nav>
    );
}

function CrmShell({ children }: { children: ReactNode }) {
    const { can } = usePermissions();
    const { current } = useBusiness();
    const { meta } = useCrmMeta();
    const shared: Tab[] = [
        { href: "/crm", label: "Overview", show: true },
        { href: "/crm/contacts", label: crmLabel(meta, "contacts"), show: can("crm.contacts.view", "crm.leads.view") },
        { href: "/crm/pipeline", label: "Pipeline", show: can("crm.leads.view") },
        { href: "/crm/tasks", label: "Tasks", show: true },
        { href: "/crm/appointments", label: "Appointments", show: can("crm.appointments.view") },
        { href: "/crm/activities", label: "Activity", show: true },
        { href: "/crm/settings", label: "Setup", show: can("crm.settings.manage") },
    ]
        .filter((t) => t.show)
        .map(({ href, label }) => ({ href, label }));
    // The pages of the business's own template (gym or real estate), as the template defines them.
    const own: Tab[] = (meta?.templates ?? [])
        .filter((t) => t.installed_version !== null && t.installed_version !== undefined)
        .flatMap((t) => (t.views as { label: string; path: string }[]).map((v) => ({ href: v.path, label: v.label })))
        // Money pages only for roles that may see payments (the server refuses the data anyway).
        .filter((v) => !v.href.endsWith("/payments") || can("crm.payments.view"));
    const ownLabel = templateName(current?.template_key);
    return (
        <div className="container mx-auto space-y-6 p-4 md:p-6">
            <div className="space-y-1">
                <p className="text-sm text-muted-foreground">
                    {current?.name} · {ownLabel}
                </p>
                {own.length > 0 && <TabRow label={`${ownLabel} pages`} tabs={own} exact={own[0].href} />}
                <TabRow label="Shared CRM pages" tabs={shared} exact="/crm" />
            </div>
            {children}
        </div>
    );
}

export default function CrmLayout({ children }: { children: ReactNode }) {
    const { ready, current } = useBusiness();
    const { can } = usePermissions();
    const [adding, setAdding] = useState(false);
    if (!ready) {
        return (
            <div className="container mx-auto space-y-4 p-6" aria-busy>
                <div className="h-8 w-48 animate-pulse rounded bg-muted" />
                <div className="h-40 animate-pulse rounded-xl bg-muted" />
            </div>
        );
    }
    if (!current) {
        return (
            <div className="container mx-auto p-6">
                {can("settings.manage") ? (
                    <EmptyState
                        icon={Store}
                        title="Create your first business"
                        description="Customers, agents, phone numbers and knowledge are kept per business. Start with a gym, a real-estate office, or any other business."
                        action={<Button onClick={() => setAdding(true)}>Add business</Button>}
                    />
                ) : (
                    // A team member who was not given a business cannot create one; say what to do instead.
                    <EmptyState
                        icon={Store}
                        title="No business shared with you yet"
                        description="Ask the account owner or an admin to add you to a business. Its customers and calls appear here once they do."
                    />
                )}
                <NewBusinessDialog open={adding} onOpenChange={setAdding} />
            </div>
        );
    }
    // Keyed by business: switching rebuilds every CRM page so nothing from the last business lingers.
    return <CrmShell key={current.id}>{children}</CrmShell>;
}
