'use client';

import { FileText, Pencil, RefreshCw, Search, ShieldCheck, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';

import {
  approveDocumentApiV1KnowledgeBaseDocumentsDocumentUuidApprovePost,
  deleteDocumentApiV1KnowledgeBaseDocumentsDocumentUuidDelete,
  listDocumentsApiV1KnowledgeBaseDocumentsGet,
  reprocessDocumentApiV1KnowledgeBaseDocumentsDocumentUuidReprocessPost,
} from '@/client/sdk.gen';
import type { DocumentResponseSchema } from '@/client/types.gen';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { StatusChip } from '@/components/ui/status-chip';
import { usePermissions } from '@/context/PermissionsContext';
import { useOrganizationTimezone } from '@/hooks/useOrganizationTimezone';
import { detailFromError } from '@/lib/apiError';
import { formatDateTime } from '@/lib/dateTime';
import logger from '@/lib/logger';

import DocumentEditor, { isEditableDocument } from './DocumentEditor';

interface DocumentListProps {
  refreshTrigger: number;
  onDeleted?: () => void;
}

export default function DocumentList({ refreshTrigger, onDeleted }: DocumentListProps) {
  const organizationTimezone = useOrganizationTimezone();
  // The server decides; this only hides what would be refused.
  const { can } = usePermissions();
  const canManage = can('tools.manage', 'knowledge.manage');
  const [documents, setDocuments] = useState<DocumentResponseSchema[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [editingDoc, setEditingDoc] = useState<DocumentResponseSchema | null>(null);

  const fetchDocuments = useCallback(async () => {
    try {
      setIsLoading(true);
      setError(null);

      const response = await listDocumentsApiV1KnowledgeBaseDocumentsGet({
        query: {
          limit: 100,
          offset: 0,
        },
      });

      if (response.error || !response.data) {
        throw new Error('Failed to fetch documents');
      }

      setDocuments(response.data.documents);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch documents');
      logger.error('Error fetching documents:', err);
    } finally {
      setIsLoading(false);
    }
  }, []);

  // Fetch documents on mount and when refreshTrigger changes
  useEffect(() => {
    fetchDocuments();
  }, [fetchDocuments, refreshTrigger]);

  // Poll for documents that are processing
  useEffect(() => {
    const processingDocs = documents.filter(
      (doc) => doc.processing_status === 'processing' || doc.processing_status === 'pending'
    );

    if (processingDocs.length === 0) return;

    const pollInterval = setInterval(() => {
      logger.info(`Polling for ${processingDocs.length} processing documents...`);
      fetchDocuments();
    }, 5000); // Poll every 5 seconds

    return () => clearInterval(pollInterval);
  }, [documents, fetchDocuments]);

  const handleRetry = async (documentUuid: string, filename: string) => {
    const response = await reprocessDocumentApiV1KnowledgeBaseDocumentsDocumentUuidReprocessPost({
      path: { document_uuid: documentUuid },
    });
    if (response.error) {
      toast.error(detailFromError(response.error, `Could not retry "${filename}"`));
      return;
    }
    toast.success(`Processing "${filename}" again`);
    void fetchDocuments();
  };

  const handleDelete = async (documentUuid: string, filename: string) => {
    if (!confirm(`Are you sure you want to delete "${filename}"?`)) return;

    try {
      const response = await deleteDocumentApiV1KnowledgeBaseDocumentsDocumentUuidDelete({
        path: {
          document_uuid: documentUuid,
        },
      });

      if (response.error) {
        throw new Error('Failed to delete document');
      }

      toast.success(`Deleted "${filename}". You can restore it below.`);
      onDeleted?.();
      fetchDocuments();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to delete document');
      logger.error('Error deleting document:', err);
    }
  };

  // Text that looked like instructions to the agent: no agent uses the document until its owner has read it.
  const isHeld = (doc: DocumentResponseSchema) => doc.security_status === 'quarantined';

  const handleApprove = async (documentUuid: string, filename: string) => {
    if (
      !confirm(
        `"${filename}" contains text that looks like instructions to the voice agent. Read it first (open it with the pencil). Approve it only if you wrote it or trust it. Approve?`
      )
    )
      return;
    try {
      const response = await approveDocumentApiV1KnowledgeBaseDocumentsDocumentUuidApprovePost({
        path: { document_uuid: documentUuid },
      });
      if (response.error) {
        throw new Error(detailFromError(response.error, 'Failed to approve the document'));
      }
      toast.success(`Approved "${filename}". Agents can use it now.`);
      fetchDocuments();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to approve the document');
      logger.error('Error approving document:', err);
    }
  };

  const isBusy = (doc: DocumentResponseSchema) =>
    doc.processing_status === 'processing' || doc.processing_status === 'pending';

  const canOpen = (doc: DocumentResponseSchema) =>
    canManage && isEditableDocument(doc.filename) && !isBusy(doc);

  const getStatusBadge = (doc: DocumentResponseSchema) => {
    // A previously indexed document keeps serving agents while it is re-indexed
    // after an edit, and after that re-index fails.
    if (isHeld(doc)) {
      return <StatusChip tone="warning">Held for review</StatusChip>;
    }
    if (doc.has_live_content && isBusy(doc)) {
      return (
        <StatusChip tone="info" pulse>
          Updating
        </StatusChip>
      );
    }
    if (doc.has_live_content && doc.processing_status === 'failed') {
      return <StatusChip tone="danger">Update failed</StatusChip>;
    }
    switch (doc.processing_status) {
      case 'completed':
        return <StatusChip tone="success">Completed</StatusChip>;
      case 'processing':
        return (
          <StatusChip tone="info" pulse>
            Processing
          </StatusChip>
        );
      case 'pending':
        return <StatusChip tone="neutral">Pending</StatusChip>;
      case 'failed':
        return <StatusChip tone="danger">Failed</StatusChip>;
      default:
        return <Badge variant="outline">{doc.processing_status}</Badge>;
    }
  };

  const formatFileSize = (bytes: number): string => {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
  };

  const filteredDocuments = documents.filter((doc) =>
    doc.filename.toLowerCase().includes(searchQuery.toLowerCase())
  );

  if (isLoading && documents.length === 0) {
    return (
      <div className="space-y-4">
        {[1, 2, 3].map((i) => (
          <div key={i} className="flex items-center justify-between p-4 border rounded-lg">
            <div className="space-y-2 flex-1">
              <Skeleton className="h-4 w-48" />
              <Skeleton className="h-3 w-64" />
            </div>
            <Skeleton className="h-8 w-24" />
          </div>
        ))}
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-4 bg-destructive/10 border border-destructive/20 rounded-lg text-destructive">
        {error}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Search and Refresh */}
      <div className="flex items-center gap-4">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <Input
            placeholder="Search documents..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="pl-10"
          />
        </div>
        <Button aria-label="Refresh documents"
          variant="outline"
          size="icon"
          onClick={fetchDocuments}
          disabled={isLoading}
        >
          <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
        </Button>
      </div>

      {/* Document List */}
      {filteredDocuments.length === 0 ? (
        <EmptyState
          icon={FileText}
          title={searchQuery ? 'No documents match your search' : 'No documents uploaded yet'}
          description={searchQuery ? undefined : 'Upload a menu, price list or FAQ so your agent can answer from it.'}
        />
      ) : (
        <div className="space-y-3">
          {filteredDocuments.map((doc) => (
            <div
              key={doc.document_uuid}
              role={canOpen(doc) ? 'button' : undefined}
              tabIndex={canOpen(doc) ? 0 : undefined}
              aria-label={canOpen(doc) ? `Edit ${doc.filename}` : undefined}
              className={`flex items-center justify-between p-4 border rounded-lg hover:bg-muted/50 transition-colors ${
                canOpen(doc)
                  ? 'cursor-pointer focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring'
                  : ''
              }`}
              onClick={canOpen(doc) ? () => setEditingDoc(doc) : undefined}
              onKeyDown={(event) => {
                if (!canOpen(doc) || event.target !== event.currentTarget) return;
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  setEditingDoc(doc);
                }
              }}
            >
              <div className="flex items-center gap-4 flex-1">
                <div className="w-10 h-10 rounded-lg bg-primary/10 flex items-center justify-center">
                  <FileText className="w-5 h-5 text-primary" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="font-medium truncate">{doc.filename}</span>
                    {getStatusBadge(doc)}
                    {doc.retrieval_mode === 'full_document' ? (
                      <Badge variant="outline" className="text-xs">Full Document</Badge>
                    ) : (
                      <Badge variant="outline" className="text-xs">Chunked</Badge>
                    )}
                  </div>
                  <div className="flex items-center gap-4 text-sm text-muted-foreground">
                    <span>{formatFileSize(doc.file_size_bytes)}</span>
                    {doc.processing_status === 'completed' && doc.retrieval_mode !== 'full_document' && (
                      <span>{doc.total_chunks} chunks</span>
                    )}
                    <span>{formatDateTime(doc.created_at, organizationTimezone)}</span>
                  </div>
                  {isHeld(doc) && (
                    <p role="status" className="text-xs text-amber-800 dark:text-amber-300 mt-1">
                      Held for review: no agent uses this document yet. It contains text that looks like
                      instructions to the agent. Read it, then approve it or delete it.
                    </p>
                  )}
                  {doc.has_live_content && isBusy(doc) && (
                    <p className="text-xs text-muted-foreground mt-1">
                      Agents keep using the previous version until the update finishes.
                    </p>
                  )}
                  {doc.processing_error && (
                    <p className="text-xs text-destructive mt-1">
                      Error: {doc.processing_error}
                      {doc.has_live_content && ' Agents are still using the previous version.'}
                    </p>
                  )}
                  {doc.processing_status === 'failed' &&
                   doc.docling_metadata &&
                   typeof doc.docling_metadata === 'object' &&
                   'duplicate_of' in doc.docling_metadata && (
                    <p className="text-xs text-muted-foreground mt-1">
                      Duplicate of another document
                    </p>
                  )}
                </div>
              </div>
              <div
                className="flex items-center gap-1"
                onClick={(event) => event.stopPropagation()}
              >
                {canManage && isEditableDocument(doc.filename) && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setEditingDoc(doc)}
                    disabled={isBusy(doc)}
                    title={isBusy(doc) ? 'Available once processing finishes' : 'Edit'}
                  >
                    <Pencil className="w-4 h-4" />
                  </Button>
                )}
                {canManage && isHeld(doc) && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => handleApprove(doc.document_uuid, doc.filename)}
                    aria-label={`Approve ${doc.filename}`}
                    title="Approve this document for agents"
                  >
                    <ShieldCheck className="w-4 h-4" />
                  </Button>
                )}
                {canManage && doc.processing_status === 'failed' && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => handleRetry(doc.document_uuid, doc.filename)}
                    aria-label={`Retry ${doc.filename}`}
                    title="Process again"
                  >
                    <RefreshCw className="w-4 h-4" />
                  </Button>
                )}
                {canManage && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => handleDelete(doc.document_uuid, doc.filename)}
                    className="text-destructive hover:text-destructive/90"
                    aria-label={`Delete ${doc.filename}`}
                  >
                    <Trash2 className="w-4 h-4" />
                  </Button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      <DocumentEditor
        doc={editingDoc}
        onClose={() => setEditingDoc(null)}
        onSaved={() => {
          setEditingDoc(null);
          fetchDocuments();
        }}
      />
    </div>
  );
}
