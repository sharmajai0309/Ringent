"use client";

import { Check, ChevronsUpDown, Plus, Store } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import { NewBusinessDialog } from "@/components/business/NewBusinessDialog";
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useBusiness } from "@/context/BusinessContext";
import { usePermissions } from "@/context/PermissionsContext";
import { businessHome, templateName } from "@/lib/business";
import { cn } from "@/lib/utils";

/** Which business the pages below it belong to. Switching moves a business page to the new
 * business's own home, so the screen never shows one business under another's name. */
export function SidebarBusinessSwitcher({ collapsed }: { collapsed?: boolean }) {
    const { businesses, current, ready, select } = useBusiness();
    const { can } = usePermissions();
    const router = useRouter();
    const pathname = usePathname();
    const [adding, setAdding] = useState(false);

    if (!ready) return <div className="h-10 animate-pulse rounded-lg bg-muted" aria-busy />;

    const choose = (id: number) => {
        const next = businesses.find((b) => b.id === id);
        if (!next || next.id === current?.id) return;
        select(id);
        if (pathname.startsWith("/crm")) router.push(businessHome(next.template_key));
        else router.refresh();
    };

    return (
        <>
            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <button
                        type="button"
                        aria-label="Switch business"
                        className={cn(
                            "flex w-full cursor-pointer items-center gap-2 rounded-lg border bg-background/60 px-2.5 py-2 text-left text-sm hover:bg-accent",
                            collapsed && "justify-center px-0",
                        )}
                    >
                        <Store className="h-4 w-4 shrink-0 text-cta" aria-hidden />
                        {!collapsed && (
                            <>
                                <span className="min-w-0 flex-1">
                                    <span className="block truncate font-medium">{current?.name ?? "No business yet"}</span>
                                    <span className="block truncate text-xs text-muted-foreground">
                                        {current ? templateName(current.template_key) : can("settings.manage") ? "Create your first business" : "Not added to a business"}
                                    </span>
                                </span>
                                <ChevronsUpDown className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
                            </>
                        )}
                    </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="w-64">
                    <DropdownMenuLabel className="text-xs uppercase tracking-wide text-muted-foreground">
                        Your businesses
                    </DropdownMenuLabel>
                    {businesses.map((b) => (
                        <DropdownMenuItem key={b.id} onClick={() => choose(b.id)} className="cursor-pointer">
                            <span className="min-w-0 flex-1">
                                <span className="block truncate">{b.name}</span>
                                <span className="block text-xs text-muted-foreground">{templateName(b.template_key)}</span>
                            </span>
                            {b.id === current?.id && <Check className="h-4 w-4" aria-label="Selected" />}
                        </DropdownMenuItem>
                    ))}
                    {businesses.length === 0 && (
                        <p className="px-2 py-1.5 text-sm text-muted-foreground">Nothing here yet.</p>
                    )}
                    <DropdownMenuSeparator />
                    <DropdownMenuItem onClick={() => setAdding(true)} className="cursor-pointer">
                        <Plus className="mr-2 h-4 w-4" />
                        Add new business
                    </DropdownMenuItem>
                    <DropdownMenuItem asChild className="cursor-pointer">
                        <Link href="/businesses">Manage businesses</Link>
                    </DropdownMenuItem>
                </DropdownMenuContent>
            </DropdownMenu>
            <NewBusinessDialog open={adding} onOpenChange={setAdding} />
        </>
    );
}
