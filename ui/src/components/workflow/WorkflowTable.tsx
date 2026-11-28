'use client';

import {
    Check,
    Folder as FolderIcon,
    FolderInput,
    Inbox,
    Pencil,
    RotateCcw,
    Trash2,
} from 'lucide-react';
import { useRouter } from 'next/navigation';
import { useState, useTransition } from 'react';
import { toast } from 'sonner';

import {
    bulkArchiveWorkflowsApiV1WorkflowBulkArchivePost,
    moveWorkflowToFolderApiV1WorkflowWorkflowIdFolderPut,
    updateWorkflowStatusApiV1WorkflowWorkflowIdStatusPut,
} from '@/client/sdk.gen';
import type { FolderResponse } from '@/client/types.gen';
import {
    AlertDialog,
    AlertDialogAction,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogFooter,
    AlertDialogHeader,
    AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Input } from '@/components/ui/input';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table";
import { DELETED_AGENT_RETENTION_DAYS } from '@/constants/agents';
import { usePermissions } from '@/context/PermissionsContext';
import { useOrganizationTimezone } from '@/hooks/useOrganizationTimezone';
import { detailFromError } from '@/lib/apiError';
import { formatDate } from '@/lib/dateTime';

interface Workflow {
    id: number;
    name: string;
    status: string;
    created_at: string;
    total_runs?: number | null;
    folder_id?: number | null;
    business_name?: string | null;
}

interface WorkflowTableProps {
    workflows: Workflow[];
    showArchived: boolean;
    /**
     * When provided, each row gets a "Move to folder" action listing these
     * folders. Omit it (e.g. for the archived list) to hide the control.
     */
    folders?: FolderResponse[];
    /** The folder this table is rendered under; null means "Uncategorized". */
    currentFolderId?: number | null;
}

export function WorkflowTable({
    workflows,
    showArchived,
    folders,
    currentFolderId = null,
}: WorkflowTableProps) {
    const router = useRouter();
    const organizationTimezone = useOrganizationTimezone();
    const [isPending, startTransition] = useTransition();
    const [loadingWorkflowId, setLoadingWorkflowId] = useState<number | null>(null);
    const [movingWorkflowId, setMovingWorkflowId] = useState<number | null>(null);
    const { can } = usePermissions();
    // The server decides; this only hides a control the user cannot use.
    const canEdit = can('agents.edit');
    const [archiveTarget, setArchiveTarget] = useState<{ id: number; name: string } | null>(null);
    // Deleting asks for the account password again; the server checks it. An account that
    // signs in with Google or GitHub has no password and is let through.
    const [password, setPassword] = useState('');
    const [passwordError, setPasswordError] = useState<string | null>(null);
    // ponytail: selection is per table, so one bulk delete stays inside one folder.
    const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
    const [bulkConfirm, setBulkConfirm] = useState(false);
    const [bulkDeleting, setBulkDeleting] = useState(false);
    const selectable = canEdit && !showArchived;
    // Read from the list, so an agent that has gone away is never sent.
    const selected = workflows.filter((w) => selectedIds.has(w.id));
    const allSelected = workflows.length > 0 && selected.length === workflows.length;
    const busy = loadingWorkflowId !== null || bulkDeleting;

    const handleEdit = (id: number) => {
        router.push(`/workflow/${id}`);
    };

    // Resolves true when the status changed, so a dialog can stay open on a wrong password.
    const handleArchiveToggle = async (id: number, currentStatus: string, confirmPassword?: string): Promise<boolean> => {
        const newStatus = currentStatus === 'active' ? 'archived' : 'active';
        const action = currentStatus === 'active' ? 'Delete' : 'Restore';

        setLoadingWorkflowId(id);

        try {
            const response = await updateWorkflowStatusApiV1WorkflowWorkflowIdStatusPut({
                path: {
                    workflow_id: id,
                },
                body: {
                    status: newStatus,
                    ...(confirmPassword !== undefined ? { password: confirmPassword } : {}),
                },
            });

            if (response.error || !response.data) {
                // The generated client returns { error } instead of throwing.
                const message = detailFromError(response.error, `Failed to ${action.toLowerCase()} agent`);
                if (confirmPassword !== undefined) setPasswordError(message);
                else toast.error(message);
                return false;
            }
            if (action === 'Delete') {
                toast.success('Agent deleted. You can restore it from Settings > Deleted agents.', {
                    duration: 10000,
                    // Undo is the same restore the Deleted agents list uses.
                    action: { label: 'Undo', onClick: () => void handleArchiveToggle(id, 'archived') },
                });
            } else {
                toast.success('Agent restored');
            }
            startTransition(() => {
                router.refresh();
            });
            return true;
        } catch (error) {
            console.error(`Error ${action.toLowerCase()}ing workflow:`, error);
            toast.error(`Failed to ${action.toLowerCase()} agent`);
            return false;
        } finally {
            setLoadingWorkflowId(null);
        }
    };

    const restoreMany = async (ids: number[]) => {
        const results = await Promise.allSettled(
            ids.map((id) =>
                updateWorkflowStatusApiV1WorkflowWorkflowIdStatusPut({
                    path: { workflow_id: id },
                    body: { status: 'active' },
                }),
            ),
        );
        const failed = results.filter((r) => r.status === 'rejected' || r.value.error).length;
        if (failed > 0) toast.error(`${failed} of ${ids.length} agents could not be restored`);
        else toast.success(ids.length === 1 ? 'Agent restored' : `${ids.length} agents restored`);
        startTransition(() => {
            router.refresh();
        });
    };

    const handleBulkDelete = async () => {
        setBulkDeleting(true);
        try {
            const response = await bulkArchiveWorkflowsApiV1WorkflowBulkArchivePost({
                body: { workflow_ids: selected.map((w) => w.id), password },
            });
            if (response.error || !response.data) {
                setPasswordError(detailFromError(response.error, 'Failed to delete agents'));
                return;
            }
            const { archived, skipped } = response.data;
            if (archived.length > 0) {
                const what = archived.length === 1 ? '1 agent' : `${archived.length} agents`;
                toast.success(`${what} deleted. You can restore from Settings > Deleted agents.`, {
                    duration: 10000,
                    action: { label: 'Undo', onClick: () => void restoreMany(archived) },
                });
            }
            for (const item of skipped) {
                const name = workflows.find((w) => w.id === item.id)?.name ?? `Agent ${item.id}`;
                toast.error(`"${name}" was not deleted. ${item.reason}`);
            }
            setBulkConfirm(false);
            setSelectedIds(new Set());
            startTransition(() => {
                router.refresh();
            });
        } catch (error) {
            console.error('Error deleting workflows:', error);
            setPasswordError('Failed to delete agents');
        } finally {
            setBulkDeleting(false);
        }
    };

    const toggleSelected = (id: number, on: boolean) => {
        setSelectedIds((current) => {
            const next = new Set(current);
            if (on) next.add(id);
            else next.delete(id);
            return next;
        });
    };

    const handleMove = async (id: number, folderId: number | null) => {
        setMovingWorkflowId(id);
        try {
            const response = await moveWorkflowToFolderApiV1WorkflowWorkflowIdFolderPut({
                path: { workflow_id: id },
                body: { folder_id: folderId },
            });
            if (response.error) {
                throw new Error('Failed to move agent');
            }
            toast.success(
                folderId === null ? 'Moved to Uncategorized' : 'Agent moved',
            );
            startTransition(() => {
                router.refresh();
            });
        } catch (error) {
            console.error('Error moving workflow:', error);
            toast.error('Failed to move agent');
        } finally {
            setMovingWorkflowId(null);
        }
    };

    return (
        <>
        {selected.length > 0 && (
            <div className="mb-2 flex flex-wrap items-center gap-2 rounded-md border bg-muted/40 px-3 py-2">
                <span className="text-sm font-medium" aria-live="polite">{selected.length} selected</span>
                <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                        setPassword('');
                        setPasswordError(null);
                        setBulkConfirm(true);
                    }}
                    disabled={isPending}
                    className="flex items-center gap-2"
                >
                    <Trash2 size={16} />
                    Delete selected
                </Button>
                <Button variant="ghost" size="sm" onClick={() => setSelectedIds(new Set())}>
                    Clear selection
                </Button>
            </div>
        )}
        <Card className="overflow-hidden">
            <CardContent className="p-0">
                <Table>
                    <TableHeader>
                        <TableRow>
                            {selectable && (
                                <TableHead className="w-10">
                                    <Checkbox
                                        aria-label="Select all agents"
                                        checked={allSelected ? true : selected.length > 0 ? 'indeterminate' : false}
                                        onCheckedChange={(on) =>
                                            setSelectedIds(new Set(on === true ? workflows.map((w) => w.id) : []))
                                        }
                                    />
                                </TableHead>
                            )}
                            <TableHead className="font-semibold">ID</TableHead>
                            <TableHead className="font-semibold">Agent Name</TableHead>
                            <TableHead className="font-semibold">Business</TableHead>
                            <TableHead className="font-semibold">Created At</TableHead>
                            <TableHead className="font-semibold text-center">Total Runs</TableHead>
                            <TableHead className="font-semibold text-right">Actions</TableHead>
                        </TableRow>
                    </TableHeader>
                    <TableBody>
                        {workflows.map((workflow) => (
                            <TableRow
                                key={workflow.id}
                                role="link"
                                tabIndex={0}
                                aria-label={`Edit ${workflow.name}`}
                                className={`cursor-pointer hover:bg-muted/50 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring transition-colors ${showArchived ? 'opacity-60' : ''}`}
                                onClick={() => handleEdit(workflow.id)}
                                onKeyDown={(event) => {
                                    if (event.target !== event.currentTarget) return;
                                    if (event.key === 'Enter' || event.key === ' ') {
                                        event.preventDefault();
                                        handleEdit(workflow.id);
                                    }
                                }}
                            >
                                {selectable && (
                                    <TableCell onClick={(event) => event.stopPropagation()}>
                                        <Checkbox
                                            aria-label={`Select ${workflow.name}`}
                                            checked={selectedIds.has(workflow.id)}
                                            onCheckedChange={(on) => toggleSelected(workflow.id, on === true)}
                                        />
                                    </TableCell>
                                )}
                                <TableCell className="text-muted-foreground">
                                    {workflow.id}
                                </TableCell>
                                <TableCell className="font-medium">
                                    {workflow.name}
                                </TableCell>
                                <TableCell>
                                    {workflow.business_name ? (
                                        workflow.business_name
                                    ) : (
                                        <span className="text-muted-foreground">Not assigned</span>
                                    )}
                                </TableCell>
                                <TableCell>
                                    {formatDate(workflow.created_at, organizationTimezone)}
                                </TableCell>
                                <TableCell className="text-center">
                                    <span className="inline-flex items-center justify-center min-w-[2rem] px-2 py-1 text-sm font-semibold bg-muted rounded-full">
                                        {workflow.total_runs || 0}
                                    </span>
                                </TableCell>
                                <TableCell
                                    className="text-right"
                                    onClick={(event) => event.stopPropagation()}
                                >
                                    <div className="flex justify-end gap-2">
                                        <Button
                                            variant="outline"
                                            size="sm"
                                            onClick={() => handleEdit(workflow.id)}
                                            className="flex items-center gap-2"
                                        >
                                            <Pencil size={16} />
                                            Edit
                                        </Button>
                                        {folders && (
                                            <DropdownMenu>
                                                <DropdownMenuTrigger asChild>
                                                    <Button
                                                        variant="outline"
                                                        size="sm"
                                                        disabled={movingWorkflowId === workflow.id || isPending}
                                                        className="flex items-center gap-2"
                                                    >
                                                        {movingWorkflowId === workflow.id ? (
                                                            <div className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
                                                        ) : (
                                                            <FolderInput size={16} />
                                                        )}
                                                        Move
                                                    </Button>
                                                </DropdownMenuTrigger>
                                                <DropdownMenuContent align="end" className="w-52">
                                                    <DropdownMenuLabel>Move to folder</DropdownMenuLabel>
                                                    <DropdownMenuSeparator />
                                                    <DropdownMenuItem
                                                        disabled={currentFolderId === null}
                                                        onClick={() => handleMove(workflow.id, null)}
                                                    >
                                                        <Inbox size={14} className="mr-2" />
                                                        Uncategorized
                                                        {currentFolderId === null && (
                                                            <Check size={14} className="ml-auto" />
                                                        )}
                                                    </DropdownMenuItem>
                                                    {folders.map((folder) => (
                                                        <DropdownMenuItem
                                                            key={folder.id}
                                                            disabled={folder.id === currentFolderId}
                                                            onClick={() => handleMove(workflow.id, folder.id)}
                                                        >
                                                            <FolderIcon size={14} className="mr-2" />
                                                            <span className="truncate">{folder.name}</span>
                                                            {folder.id === currentFolderId && (
                                                                <Check size={14} className="ml-auto shrink-0" />
                                                            )}
                                                        </DropdownMenuItem>
                                                    ))}
                                                </DropdownMenuContent>
                                            </DropdownMenu>
                                        )}
                                        {canEdit && (
                                        <Button
                                            variant={showArchived ? "default" : "outline"}
                                            size="sm"
                                            onClick={() =>
                                                showArchived
                                                    ? handleArchiveToggle(workflow.id, workflow.status)
                                                    : (setPassword(''), setPasswordError(null), setArchiveTarget({ id: workflow.id, name: workflow.name }))
                                            }
                                            disabled={loadingWorkflowId === workflow.id || isPending}
                                            className="flex items-center gap-2"
                                        >
                                            {loadingWorkflowId === workflow.id ? (
                                                <>
                                                    <div className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
                                                    {showArchived ? 'Restoring...' : 'Deleting...'}
                                                </>
                                            ) : (
                                                <>
                                                    {showArchived ? (
                                                        <>
                                                            <RotateCcw size={16} />
                                                            Restore
                                                        </>
                                                    ) : (
                                                        <>
                                                            <Trash2 size={16} />
                                                            Delete
                                                        </>
                                                    )}
                                                </>
                                            )}
                                        </Button>
                                        )}
                                    </div>
                                </TableCell>
                            </TableRow>
                        ))}
                    </TableBody>
                </Table>
            </CardContent>
        </Card>
        <AlertDialog
            open={archiveTarget !== null || bulkConfirm}
            onOpenChange={(open) => {
                if (!open && !busy) {
                    setArchiveTarget(null);
                    setBulkConfirm(false);
                }
            }}
        >
            <AlertDialogContent>
                <AlertDialogHeader>
                    <AlertDialogTitle>
                        {bulkConfirm
                            ? `Delete ${selected.length} ${selected.length === 1 ? 'agent' : 'agents'}?`
                            : 'Delete this agent?'}
                    </AlertDialogTitle>
                    {bulkConfirm ? (
                        <AlertDialogDescription>
                            These move to Deleted agents in Settings. You can restore them there
                            for {DELETED_AGENT_RETENTION_DAYS} days. After that they are removed for good, together
                            with their call history and recordings.
                        </AlertDialogDescription>
                    ) : (
                        <AlertDialogDescription>
                            {archiveTarget ? `"${archiveTarget.name}"` : 'This agent'} moves to Deleted agents in
                            Settings. You can restore it there for {DELETED_AGENT_RETENTION_DAYS} days. After that it is
                            removed for good, together with its call history and recordings.
                        </AlertDialogDescription>
                    )}
                </AlertDialogHeader>
                {bulkConfirm && (
                    <ul className="max-h-40 list-disc space-y-1 overflow-y-auto pl-5 text-sm">
                        {selected.map((w) => (
                            <li key={w.id}>{w.name}</li>
                        ))}
                    </ul>
                )}
                <div className="space-y-2">
                    <label htmlFor="confirm-agent-password" className="text-sm">
                        Enter your password to confirm.
                    </label>
                    <Input
                        id="confirm-agent-password"
                        type="password"
                        value={password}
                        onChange={(event) => {
                            setPassword(event.target.value);
                            setPasswordError(null);
                        }}
                        autoComplete="current-password"
                        autoFocus
                        aria-invalid={passwordError !== null}
                        aria-describedby={passwordError ? 'confirm-agent-password-error' : undefined}
                        disabled={busy}
                    />
                    {passwordError && (
                        <p id="confirm-agent-password-error" role="alert" className="text-sm text-destructive">
                            {passwordError}
                        </p>
                    )}
                </div>
                <AlertDialogFooter>
                    <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
                    <AlertDialogAction
                        disabled={busy}
                        onClick={async (event) => {
                            event.preventDefault();
                            if (bulkConfirm) {
                                await handleBulkDelete();
                                return;
                            }
                            if (!archiveTarget) return;
                            if (await handleArchiveToggle(archiveTarget.id, 'active', password)) {
                                setArchiveTarget(null);
                            }
                        }}
                    >
                        {busy ? 'Deleting...' : 'Delete'}
                    </AlertDialogAction>
                </AlertDialogFooter>
            </AlertDialogContent>
        </AlertDialog>
        </>
    );
}
