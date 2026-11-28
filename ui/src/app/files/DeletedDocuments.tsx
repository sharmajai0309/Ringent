'use client';

import { RotateCcw } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';

import {
  listDeletedDocumentsApiV1KnowledgeBaseDeletedGet,
  restoreDocumentApiV1KnowledgeBaseDocumentsDocumentUuidRestorePost,
} from '@/client/sdk.gen';
import type { DeletedDocumentResponse } from '@/client/types.gen';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { usePermissions } from '@/context/PermissionsContext';
import { useOrganizationTimezone } from '@/hooks/useOrganizationTimezone';
import { detailFromError } from '@/lib/apiError';
import { formatDate } from '@/lib/dateTime';

/** Deleted documents still in their restore window. Agents do not use them. */
export default function DeletedDocuments({
  refreshKey,
  onRestored,
}: {
  refreshKey: number;
  onRestored: () => void;
}) {
  const { can } = usePermissions();
  const canManage = can('tools.manage', 'knowledge.manage');
  const timezone = useOrganizationTimezone();
  const [documents, setDocuments] = useState<DeletedDocumentResponse[]>([]);
  const [restoring, setRestoring] = useState<string | null>(null);

  const load = useCallback(async () => {
    const response = await listDeletedDocumentsApiV1KnowledgeBaseDeletedGet();
    if (!response.error) setDocuments(response.data ?? []);
  }, []);

  useEffect(() => {
    if (canManage) void load();
  }, [canManage, load, refreshKey]);

  if (!canManage || documents.length === 0) return null;

  const restore = async (doc: DeletedDocumentResponse) => {
    setRestoring(doc.document_uuid);
    const response = await restoreDocumentApiV1KnowledgeBaseDocumentsDocumentUuidRestorePost({
      path: { document_uuid: doc.document_uuid },
    });
    setRestoring(null);
    if (response.error) {
      toast.error(detailFromError(response.error, `Could not restore "${doc.filename}"`));
      return;
    }
    toast.success(`Restored "${doc.filename}". Choose it again on any agent that should use it.`);
    await load();
    onRestored();
  };

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>Deleted documents</CardTitle>
        <CardDescription>
          Agents do not use these. Each is removed for good, with its file and passages, on the
          date shown.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        {documents.map((doc) => (
          <div
            key={doc.document_uuid}
            className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3"
          >
            <div className="min-w-0">
              <p className="truncate font-medium">{doc.filename}</p>
              <p className="text-sm text-muted-foreground">
                Removed on {formatDate(doc.purge_at, timezone)}
              </p>
              {doc.purge_error && (
                <p role="alert" className="text-sm text-destructive">
                  Cleanup could not remove its file and will try again.
                </p>
              )}
            </div>
            <Button
              variant="outline"
              size="sm"
              disabled={restoring !== null}
              onClick={() => restore(doc)}
            >
              <RotateCcw className="mr-2 h-4 w-4" />
              Restore
            </Button>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
