"use client";

import { Archive, ArchiveRestore, Pencil, Plus, Store } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { listBusinessesApiV1BusinessesGet, reconciliationReportApiV1BusinessesReconciliationGet } from "@/client/sdk.gen";
import { NewBusinessDialog } from "@/components/business/NewBusinessDialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { StatusChip } from "@/components/ui/status-chip";
import { useBusiness } from "@/context/BusinessContext";
import { usePermissions } from "@/context/PermissionsContext";
import { type Business, businessHome, templateName } from "@/lib/business";

type Reconciliation = { table_name: string; rows_assigned: number; reason: string };

export default function BusinessesPage() {
    const router = useRouter();
    const { can } = usePermissions();
    const { current, select, update, reload } = useBusiness();
    const [all, setAll] = useState<Business[] | null>(null);
    const [adding, setAdding] = useState(false);
    const [renaming, setRenaming] = useState<Business | null>(null);
    const [newName, setNewName] = useState("");
    const [notes, setNotes] = useState<Reconciliation[]>([]);
    const canManage = can("settings.manage");

    const load = useCallback(async () => {
        const response = await listBusinessesApiV1BusinessesGet({ query: { include_archived: true } });
        setAll((response.data as Business[] | undefined) ?? []);
    }, []);

    useEffect(() => {
        void load();
        if (canManage) {
            void reconciliationReportApiV1BusinessesReconciliationGet().then((r) => setNotes((r.data as Reconciliation[] | undefined) ?? []));
        }
    }, [load, canManage]);

    const open = (b: Business) => {
        select(b.id);
        router.push(businessHome(b.template_key));
    };

    const archive = async (b: Business, status: "active" | "archived") => {
        try {
            await update(b.id, { status });
            await load();
            toast.success(status === "archived" ? `${b.name} archived` : `${b.name} restored`);
        } catch (error) {
            toast.error(error instanceof Error ? error.message : "Could not save the change");
        }
    };

    const rename = async () => {
        if (!renaming) return;
        try {
            await update(renaming.id, { name: newName.trim() });
            await load();
            setRenaming(null);
            toast.success("Business renamed");
        } catch (error) {
            toast.error(error instanceof Error ? error.message : "Could not rename");
        }
    };

    return (
        <div className="container mx-auto space-y-6 p-4 md:p-6">
            <PageHeader
                title="Businesses"
                description="Each business has its own customers, agents, phone numbers and knowledge. Switch between them from the menu."
                actions={
                    canManage ? (
                        <Button onClick={() => setAdding(true)}>
                            <Plus className="h-4 w-4" /> Add business
                        </Button>
                    ) : undefined
                }
            />

            {all === null ? (
                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" aria-busy>
                    {[0, 1, 2].map((i) => (
                        <div key={i} className="h-40 animate-pulse rounded-xl bg-muted" />
                    ))}
                </div>
            ) : all.length === 0 ? (
                <EmptyState
                    icon={Store}
                    title="No business yet"
                    description="Create your first business, such as a gym or a real-estate office, to start using the CRM and agents."
                    action={canManage ? <Button onClick={() => setAdding(true)}>Add business</Button> : undefined}
                />
            ) : (
                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                    {all.map((b) => (
                        <Card key={b.id} className={b.status === "archived" ? "opacity-70" : undefined}>
                            <CardHeader className="pb-2">
                                <CardTitle className="flex items-center justify-between gap-2 text-lg">
                                    <span className="truncate">{b.name}</span>
                                    {current?.id === b.id && <StatusChip tone="info">Selected</StatusChip>}
                                </CardTitle>
                            </CardHeader>
                            <CardContent className="space-y-1 text-sm text-muted-foreground">
                                <p>{templateName(b.template_key)}</p>
                                <p>Created {new Date(b.created_at).toLocaleDateString()}</p>
                                {b.status === "archived" && <StatusChip tone="neutral">Archived</StatusChip>}
                            </CardContent>
                            <CardFooter className="flex flex-wrap gap-2">
                                {b.status === "active" && (
                                    <Button size="sm" onClick={() => open(b)}>
                                        Open
                                    </Button>
                                )}
                                {b.status === "active" && (
                                    <Button asChild size="sm" variant="outline">
                                        <Link href={`/businesses/${b.id}`}>Connections</Link>
                                    </Button>
                                )}
                                {canManage && (
                                    <>
                                        <Button
                                            size="sm"
                                            variant="outline"
                                            onClick={() => {
                                                setRenaming(b);
                                                setNewName(b.name);
                                            }}
                                        >
                                            <Pencil className="h-3.5 w-3.5" /> Rename
                                        </Button>
                                        {b.status === "active" ? (
                                            <Button size="sm" variant="outline" onClick={() => void archive(b, "archived")}>
                                                <Archive className="h-3.5 w-3.5" /> Archive
                                            </Button>
                                        ) : (
                                            <Button size="sm" variant="outline" onClick={() => void archive(b, "active")}>
                                                <ArchiveRestore className="h-3.5 w-3.5" /> Restore
                                            </Button>
                                        )}
                                    </>
                                )}
                            </CardFooter>
                        </Card>
                    ))}
                </div>
            )}

            {notes.length > 0 && (
                <Card>
                    <CardHeader>
                        <CardTitle className="text-base">Records that need your review</CardTitle>
                    </CardHeader>
                    <CardContent>
                        <p className="mb-3 text-sm text-muted-foreground">
                            When businesses were introduced, these existing records could not be placed with certainty. Nothing was deleted.
                        </p>
                        <ul className="space-y-1 text-sm">
                            {notes.map((n, i) => (
                                <li key={i}>
                                    <span className="font-medium">{n.table_name}</span> ({n.rows_assigned}): {n.reason}
                                </li>
                            ))}
                        </ul>
                    </CardContent>
                </Card>
            )}

            <NewBusinessDialog
                open={adding}
                onOpenChange={(value) => {
                    setAdding(value);
                    if (!value) void load().then(() => reload());
                }}
            />
            <Dialog open={renaming !== null} onOpenChange={(value) => !value && setRenaming(null)}>
                <DialogContent>
                    <DialogHeader>
                        <DialogTitle>Rename business</DialogTitle>
                    </DialogHeader>
                    <Input value={newName} maxLength={120} onChange={(e) => setNewName(e.target.value)} aria-label="Business name" />
                    <DialogFooter>
                        <Button variant="outline" onClick={() => setRenaming(null)}>
                            Cancel
                        </Button>
                        <Button onClick={() => void rename()} disabled={newName.trim().length < 2}>
                            Save
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}
